"""``POST /v1/messages`` with ``stream: true``: a normal stream, a backend that
fails mid-stream, and a client that disconnects.

The llama-server call is faked at ``call_openai_chat_stream``; everything from
there to the client is real. The disconnect test serves the app over uvicorn,
because only a real socket can be closed under a running response.
"""

from __future__ import annotations

import json
import threading
import time
from typing import Any, Dict, Iterator, List

import anthropic
import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient

from src import on_demand
from src import server as server_mod
from src.hub_observability import OBS
from src.openai_upstream import UpstreamError
from src.routes import anthropic_messages
from src.translation import anthropic_sse

_MODEL = "qwen3.5-4b"
_REQUEST = {
    "model": _MODEL,
    "max_tokens": 64,
    "messages": [{"role": "user", "content": "hi"}],
}


def _chunk(content: str = "", finish: str | None = None) -> List[str]:
    delta = {"content": content} if content else {}
    body = {"choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
    return ["data: " + json.dumps(body), ""]


def _usage_and_done() -> List[str]:
    usage = {"choices": [], "usage": {"prompt_tokens": 12, "completion_tokens": 7}}
    return ["data: " + json.dumps(usage), "", "data: [DONE]", ""]


def _fake_upstream(monkeypatch, lines: List[str], error: str = "") -> Dict[str, Any]:
    """Replace the llama-server stream with ``lines``, then ``error`` if given."""
    captured: Dict[str, Any] = {}

    def fake(base_url, model, messages, **kwargs) -> Iterator[str]:
        captured.update(kwargs, messages=messages)
        yield from lines
        if error:
            raise UpstreamError(error)

    monkeypatch.setattr(anthropic_messages, "call_openai_chat_stream", fake)
    return captured


def _events(**overrides: Any) -> List[Dict[str, Any]]:
    """POST a streaming request and return the decoded SSE events."""
    r = TestClient(server_mod.app).post(
        "/v1/messages", json={**_REQUEST, "stream": True, **overrides}
    )
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/event-stream")
    events = []
    for record in r.text.strip().split("\n\n"):
        name, data = record.split("\n", 1)
        event = json.loads(data[len("data: "):])
        assert name == f"event: {event['type']}"
        events.append(event)
    return events


def _text(events: List[Dict[str, Any]]) -> str:
    return "".join(e["delta"]["text"] for e in events if e["type"] == "content_block_delta")


def _newest_request() -> Dict[str, Any]:
    return OBS.recent_requests(limit=1)[0]


def _errors_for(key: str) -> int:
    return next((r["errors"] for r in OBS.counters_snapshot() if r["key"] == key), 0)


# ---- a normal stream ----

def test_stream_emits_the_anthropic_event_sequence(monkeypatch):
    captured = _fake_upstream(monkeypatch, [
        *_chunk("<think>plan</think>Hel"), *_chunk("lo"), *_chunk(finish="length"),
        *_usage_and_done(),
    ])

    events = _events(system="Be brief.")

    assert [e["type"] for e in events] == [
        "message_start", "content_block_start", "content_block_delta",
        "content_block_delta", "content_block_stop", "message_delta", "message_stop",
    ]
    assert _text(events) == "Hello"
    assert events[0]["message"]["model"] == _MODEL
    assert events[-2]["delta"]["stop_reason"] == "max_tokens"
    assert events[-2]["usage"] == {"input_tokens": 12, "output_tokens": 7}
    assert captured["extra"] == {"stream_options": {"include_usage": True}}
    assert captured["max_tokens"] == 64
    assert captured["messages"][0] == {"role": "system", "content": "Be brief."}

    # The ring is written once the stream ends, so it carries the final numbers.
    row = _newest_request()
    assert (row["in_tok"], row["out_tok"], row["stop_reason"]) == (12, 7, "max_tokens")
    assert row["error_detail"] == ""


def test_anthropic_sdk_assembles_the_streamed_message(monkeypatch):
    _fake_upstream(monkeypatch, [*_chunk("pong"), *_chunk(finish="stop"), *_usage_and_done()])
    sdk = anthropic.Anthropic(
        api_key="local-dummy", base_url="http://testserver",
        http_client=TestClient(server_mod.app), max_retries=0,
    )

    with sdk.messages.stream(**_REQUEST) as stream:
        message = stream.get_final_message()

    assert message.content[0].text == "pong"
    assert message.stop_reason == "end_turn"
    assert (message.usage.input_tokens, message.usage.output_tokens) == (12, 7)


def test_empty_reply_still_carries_one_content_block(monkeypatch):
    _fake_upstream(monkeypatch, [*_chunk(finish="stop"), *_usage_and_done()])

    assert [e["type"] for e in _events()] == [
        "message_start", "content_block_start", "content_block_stop",
        "message_delta", "message_stop",
    ]


def test_silent_thinking_sends_pings_the_sdk_ignores(monkeypatch):
    monkeypatch.setattr(anthropic_sse, "PING_INTERVAL_S", 0.0)
    lines = [
        *_chunk("<think>"), *_chunk("still thinking"), *_chunk("</think>pong"),
        *_chunk(finish="stop"), *_usage_and_done(),
    ]
    _fake_upstream(monkeypatch, lines)

    types = [e["type"] for e in _events()]
    assert "ping" in types[:types.index("content_block_start")]

    sdk = anthropic.Anthropic(
        api_key="local-dummy", base_url="http://testserver",
        http_client=TestClient(server_mod.app), max_retries=0,
    )
    with sdk.messages.stream(**_REQUEST) as stream:
        assert stream.get_final_message().content[0].text == "pong"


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
def test_backend_failure_mid_stream_ends_in_an_error_event(monkeypatch, tail, raised, expected):
    _fake_upstream(monkeypatch, [*_chunk("partial answer"), *tail], error=raised)
    errors_before = _errors_for(_MODEL)

    events = _events()

    assert events[-1]["type"] == "error"
    assert events[-1]["error"]["type"] == "api_error"
    assert expected in events[-1]["error"]["message"]
    assert "partial answer".startswith(_text(events))
    assert "message_stop" not in {e["type"] for e in events}
    row = _newest_request()
    assert row["status"] == 200
    assert expected in row["error_detail"]
    assert row["stop_reason"] == ""
    assert OBS.recent_errors(limit=1)[0]["ts"] == row["ts"]
    assert _errors_for(_MODEL) == errors_before + 1


def test_request_rejected_before_the_stream_keeps_its_status(monkeypatch):
    _fake_upstream(monkeypatch, [])
    client = TestClient(server_mod.app)

    image = client.post("/v1/messages", json={
        **_REQUEST, "stream": True,
        "messages": [{"role": "user", "content": [{"type": "image"}]}],
    })
    empty = client.post("/v1/messages", json={**_REQUEST, "stream": True, "messages": []})
    asr = client.post("/v1/messages", json={**_REQUEST, "stream": True, "model": "whisper"})

    for response, text in ((image, "text-only"), (empty, "must not be empty"), (asr, "ASR backend")):
        assert response.status_code == 400
        assert text in response.json()["error"]["message"]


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


@pytest.mark.parametrize(
    "token,seen",
    [("word ", "content_block_delta"), ("<think>", "ping")],
    ids=["mid-answer", "while-thinking"],
)
def test_client_disconnect_closes_the_backend_stream(
    monkeypatch, write_config, served_app, token, seen,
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
    monkeypatch.setattr(anthropic_sse, "PING_INTERVAL_S", 0.05)
    upstream_closed = threading.Event()

    def endless(base_url, model, messages, **kwargs) -> Iterator[str]:
        try:
            while True:
                yield from _chunk(token)
                time.sleep(0.01)
        finally:
            upstream_closed.set()

    monkeypatch.setattr(anthropic_messages, "call_openai_chat_stream", endless)
    before = time.time()

    body = {**_REQUEST, "model": "lazy-model", "stream": True}
    with httpx.stream("POST", f"{served_app}/v1/messages", json=body, timeout=10) as r:
        for line in r.iter_lines():
            if seen in line:
                break
        assert on_demand._IN_FLIGHT["lazy"] == 1

    assert upstream_closed.wait(timeout=10), "the llama-server stream was left open"
    assert _wait_for(lambda: on_demand._IN_FLIGHT["lazy"] == 0)

    def recorded() -> List[Dict[str, Any]]:
        return [r for r in OBS.recent_errors(limit=5)
                if r["model"] == "lazy-model" and r["ts"] >= before]

    assert _wait_for(lambda: bool(recorded())), "the disconnect never reached the ring"
    assert recorded()[0]["error_detail"] == "client disconnected mid-stream"
