"""``POST /v1/chat/completions`` with ``stream: true``: a backend that fails
mid-stream, and a client that disconnects.

The llama-server call is faked at ``call_openai_chat_stream``. The disconnect
test serves the app over uvicorn, because only a real socket can be closed
under a running response.
"""

from __future__ import annotations

import json
import threading
import time
from typing import Any, Dict, Iterator, List

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient

from src import on_demand
from src import server as server_mod
from src.hub_observability import OBS
from src.openai_upstream import UpstreamError

_MODEL = "qwen3.5-4b"
_REQUEST = {
    "model": _MODEL,
    "stream": True,
    "messages": [{"role": "user", "content": "hi"}],
}


def _chunk(content: str = "", finish: str | None = None) -> List[str]:
    delta = {"content": content} if content else {}
    body = {"choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
    return ["data: " + json.dumps(body), ""]


def _errors_for(key: str) -> int:
    return next((r["errors"] for r in OBS.counters_snapshot() if r["key"] == key), 0)


def _stream(monkeypatch, lines: List[str], error: str = "") -> str:
    """POST a streaming request against a backend that sends ``lines``, then
    raises ``error`` if given; return the SSE body."""

    def fake(base_url, model, messages, **kwargs) -> Iterator[str]:
        yield from lines
        if error:
            raise UpstreamError(error)

    monkeypatch.setattr(server_mod, "call_openai_chat_stream", fake)
    r = TestClient(server_mod.app).post("/v1/chat/completions", json=_REQUEST)
    assert r.status_code == 200, r.text
    return r.text


# ---- a backend that fails mid-stream ----

@pytest.mark.parametrize(
    "tail,raised,expected",
    [
        ([], "upstream unreachable: connection reset", "connection reset"),
        (['data: {"error": {"message": "slot crashed"}}', ""], "", "slot crashed"),
        # The connection closes cleanly, but no finish_reason ever arrived.
        ([], "", "ended before the reply was complete"),
    ],
    ids=["connection-lost", "in-band-error", "truncated"],
)
def test_backend_failure_mid_stream_is_recorded_as_a_failure(
    monkeypatch, tail, raised, expected,
):
    errors_before = _errors_for(_MODEL)

    body = _stream(monkeypatch, [*_chunk("partial answer"), *tail], error=raised)

    assert "partial answer" in body
    row = OBS.recent_requests(limit=1)[0]
    assert row["status"] == 200
    assert expected in row["error_detail"]
    assert OBS.recent_errors(limit=1)[0]["ts"] == row["ts"]
    assert _errors_for(_MODEL) == errors_before + 1


def test_complete_stream_is_recorded_as_a_success(monkeypatch):
    errors_before = _errors_for(_MODEL)

    body = _stream(
        monkeypatch, [*_chunk("pong"), *_chunk(finish="length"), "data: [DONE]", ""],
    )

    assert '"error"' not in body
    row = OBS.recent_requests(limit=1)[0]
    assert row["error_detail"] == ""
    assert _errors_for(_MODEL) == errors_before


# ---- a client that disconnects ----

def _wait_for(predicate, timeout: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return False


@pytest.fixture
def served_app():
    """The hub app on a free loopback port. ``lifespan="off"`` keeps the
    startup handlers from launching any backend."""
    server = uvicorn.Server(uvicorn.Config(
        server_mod.app, host="127.0.0.1", port=0, lifespan="off", log_config=None,
    ))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    assert _wait_for(lambda: server.started)
    port = server.servers[0].sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=10)


def test_client_leaving_after_the_whole_reply_is_not_a_failure(monkeypatch, served_app):
    """Some clients close on ``[DONE]``, before the backend has closed its end."""
    upstream_closed = threading.Event()

    def lingering(base_url, model, messages, **kwargs) -> Iterator[str]:
        try:
            yield from [*_chunk("pong"), *_chunk(finish="stop"), "data: [DONE]"]
            while True:
                time.sleep(0.01)
                yield ""
        finally:
            upstream_closed.set()

    monkeypatch.setattr(server_mod, "call_openai_chat_stream", lingering)
    before = time.time()

    with httpx.stream("POST", f"{served_app}/v1/chat/completions", json=_REQUEST, timeout=10) as r:
        for line in r.iter_lines():
            if line == "data: [DONE]":
                break

    assert upstream_closed.wait(timeout=10), "the llama-server stream was left open"

    def recorded() -> List[Dict[str, Any]]:
        return [r for r in OBS.recent_requests(limit=5)
                if r["path"] == "/v1/chat/completions" and r["ts"] >= before]

    assert _wait_for(lambda: bool(recorded())), "the request never reached the ring"
    assert recorded()[0]["error_detail"] == ""


@pytest.mark.parametrize("token", ["word ", "<think>"], ids=["mid-answer", "while-thinking"])
def test_client_disconnect_closes_the_backend_stream(
    monkeypatch, write_config, served_app, token,
):
    write_config({
        "hub": {"port": 8000},
        "hosts": {"pc": {"platform": "win32", "default": True, "enabled": ["lazy"]}},
        "models": {"lazy": {
            "display_name": "lazy-model", "backend": "openai",
            "port": 8088, "startup": "on_demand",
        }},
    })
    monkeypatch.setattr(on_demand, "ensure_ready", lambda model: None)
    upstream_closed = threading.Event()

    def endless(base_url, model, messages, **kwargs) -> Iterator[str]:
        try:
            while True:
                yield from _chunk(token)
                time.sleep(0.01)
        finally:
            upstream_closed.set()

    monkeypatch.setattr(server_mod, "call_openai_chat_stream", endless)
    before = time.time()

    body = {**_REQUEST, "model": "lazy-model"}
    with httpx.stream("POST", f"{served_app}/v1/chat/completions", json=body, timeout=10) as r:
        for line in r.iter_lines():
            if line.startswith("data:"):
                break
        assert on_demand._IN_FLIGHT["lazy"] == 1

    assert upstream_closed.wait(timeout=10), "the llama-server stream was left open"
    assert _wait_for(lambda: on_demand._IN_FLIGHT["lazy"] == 0)

    def recorded() -> List[Dict[str, Any]]:
        return [r for r in OBS.recent_errors(limit=5)
                if r["model"] == "lazy-model" and r["ts"] >= before]

    assert _wait_for(lambda: bool(recorded())), "the disconnect never reached the ring"
    assert recorded()[0]["error_detail"] == "client disconnected mid-stream"
