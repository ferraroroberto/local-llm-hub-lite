"""Response compression across the hub (vendored ``StreamSafeGZipMiddleware``).

The entry document and the scripts are the bulk of a cold phone load, so the
hub gzips them. Streams must stay out: a compressor buffers a live event
stream. The middleware is registered once, outermost on the parent app, so it
covers the mounted /admin sub-app and the /v1 routes alike.
"""

from __future__ import annotations

import asyncio
import json
import threading
from typing import Any, Dict, Iterator, List, Optional, Tuple

from fastapi.testclient import TestClient
from starlette.middleware.gzip import GZipMiddleware

from app_web import server as admin_server
from src import server as server_mod
from src.compression import StreamSafeGZipMiddleware

_GZIP = {"Accept-Encoding": "gzip"}


def _middleware_classes(app) -> list:
    return [m.cls for m in app.user_middleware]


def test_compression_is_outermost_and_the_only_gzip_layer() -> None:
    # user_middleware[0] wraps every later entry, so index 0 is outermost.
    assert _middleware_classes(server_mod.app)[0] is StreamSafeGZipMiddleware
    assert GZipMiddleware not in _middleware_classes(server_mod.app)
    assert GZipMiddleware not in _middleware_classes(admin_server.create_app())


def test_large_hub_json_is_gzipped() -> None:
    # The OpenAPI document is the largest text body the parent app serves without a backend.
    r = TestClient(server_mod.app).get("/openapi.json", headers=_GZIP)
    assert r.status_code == 200
    assert r.headers["content-encoding"] == "gzip"
    assert r.json()["info"]["title"]


def test_identity_client_gets_the_plain_body() -> None:
    r = TestClient(server_mod.app).get("/openapi.json", headers={"Accept-Encoding": "identity"})
    assert r.status_code == 200
    assert "content-encoding" not in r.headers


def test_large_static_script_is_gzipped() -> None:
    r = TestClient(server_mod.app).get("/admin/static/models/models.js", headers=_GZIP)
    assert r.status_code == 200
    assert r.headers["content-encoding"] == "gzip"


def test_revalidation_stays_bodyless_and_unencoded() -> None:
    # A 304 carries no body, so it must not gain a gzip trailer or a Content-Encoding header.
    client = TestClient(server_mod.app)
    etag = client.get("/admin/", headers=_GZIP).headers["etag"]
    r = client.get("/admin/", headers={**_GZIP, "If-None-Match": etag})
    assert r.status_code == 304
    assert r.content == b""
    assert "content-encoding" not in r.headers


async def _first_body_arrives(
    app, method: str, path: str, *, body: bytes = b"", content_type: str = "", on_first=None,
) -> Tuple[Dict[str, str], Optional[bytes]]:
    """Send one request and return ``(response_headers, first_body)`` as soon as the first
    non-empty body message reaches the client, or ``first_body=None`` if none does within
    the window. A layer that holds chunks back shows up as a missing first chunk."""
    headers = [(b"accept-encoding", b"gzip"), (b"host", b"localhost")]
    if content_type:
        headers.append((b"content-type", content_type.encode()))
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": method, "path": path, "raw_path": path.encode(),
        "query_string": b"", "root_path": "", "scheme": "http",
        "headers": headers, "client": ("127.0.0.1", 1), "server": ("127.0.0.1", 80),
    }
    sent_request = False
    arrived: asyncio.Future = asyncio.get_running_loop().create_future()
    response_headers: Dict[str, str] = {}

    async def receive() -> Dict[str, Any]:
        nonlocal sent_request
        if not sent_request:
            sent_request = True
            return {"type": "http.request", "body": body, "more_body": False}
        await asyncio.sleep(3600)
        return {"type": "http.disconnect"}

    async def send(message: Dict[str, Any]) -> None:
        if message["type"] == "http.response.start":
            response_headers.update({k.decode().lower(): v.decode() for k, v in message["headers"]})
        elif message["type"] == "http.response.body" and message.get("body"):
            if not arrived.done():
                arrived.set_result(message["body"])
                if on_first:
                    on_first()

    task = asyncio.create_task(app(scope, receive, send))
    try:
        first = await asyncio.wait_for(asyncio.shield(arrived), timeout=3)
    except asyncio.TimeoutError:
        first = None
    finally:
        task.cancel()
    return response_headers, first


def test_admin_event_stream_delivers_its_first_frame_at_once() -> None:
    headers, first = asyncio.run(_first_body_arrives(server_mod.app, "GET", "/admin/api/hub/log/tail"))
    assert first is not None, "SSE head or first frame was held back"
    assert headers["content-type"].startswith("text/event-stream")
    assert "content-encoding" not in headers
    assert first.startswith(b":open")


def _sse_chunk(content: str) -> List[str]:
    body = {"choices": [{"index": 0, "delta": {"content": content}, "finish_reason": None}]}
    return ["data: " + json.dumps(body), ""]


def test_completion_event_stream_delivers_each_frame_as_produced(monkeypatch) -> None:
    # The backend releases its second frame only after the client has seen the first,
    # so a layer that holds chunks back leaves ``first`` empty.
    first_seen = threading.Event()

    def fake_stream(base_url, model, messages, **kwargs) -> Iterator[str]:
        lines = _sse_chunk("Hello ") + _sse_chunk("world!")
        yield from lines[:2]
        first_seen.wait(timeout=5)
        yield from lines[2:]

    monkeypatch.setattr(server_mod, "call_openai_chat_stream", fake_stream)
    headers, first = asyncio.run(_first_body_arrives(
        server_mod.app, "POST", "/v1/chat/completions",
        body=b'{"model": "qwen3.5-4b", "stream": true, "messages": [{"role": "user", "content": "hi"}]}',
        content_type="application/json", on_first=first_seen.set,
    ))
    assert first is not None, "first SSE chunk was held back"
    assert headers["content-type"].startswith("text/event-stream")
    assert "content-encoding" not in headers
