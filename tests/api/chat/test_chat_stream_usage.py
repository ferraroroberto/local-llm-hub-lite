"""``stream_options`` on ``POST /v1/chat/completions``: a streaming client that
asks for token usage gets it, and the ring records the counts.

llama-server is faked at ``get_sync_client``, so the asserted payloads are the
ones that would go on the wire. Like llama-server, the fake sends the usage-only
chunk (``choices: []``) only when ``include_usage`` was asked for.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List

import httpx
import pytest
from fastapi.testclient import TestClient

from src import server as server_mod
from src.observability.hub_observability import OBS
from src.translation import openai_upstream

_MESSAGES = [{"role": "user", "content": "hi"}]
_REQUEST = {"model": "qwen3.5-4b", "messages": _MESSAGES}
_USAGE = {"prompt_tokens": 12, "completion_tokens": 7, "total_tokens": 19}
_ASK = {"include_usage": True}


def _sse(*chunks: Dict[str, Any]) -> str:
    return "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"


@pytest.fixture
def sent(monkeypatch) -> List[Dict[str, Any]]:
    """The JSON payloads the hub posted to llama-server."""
    payloads: List[Dict[str, Any]] = []

    def llama(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        payloads.append(payload)
        if not payload.get("stream"):
            return httpx.Response(200, json={
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}}],
                "usage": _USAGE,
            })
        chunks = [{"choices": [{"index": 0, "delta": {"content": "ok"}, "finish_reason": "stop"}]}]
        if (payload.get("stream_options") or {}).get("include_usage"):
            chunks.append({"choices": [], "usage": _USAGE})
        return httpx.Response(
            200, text=_sse(*chunks), headers={"content-type": "text/event-stream"},
        )

    client = httpx.Client(transport=httpx.MockTransport(llama))
    monkeypatch.setattr(openai_upstream, "get_sync_client", lambda: client)
    return payloads


def _post(**overrides: Any) -> httpx.Response:
    r = TestClient(server_mod.app).post("/v1/chat/completions", json={**_REQUEST, **overrides})
    assert r.status_code == 200, r.text
    return r


def _usage_chunks(response: httpx.Response) -> List[Dict[str, Any]]:
    chunks = [
        json.loads(line[len("data: "):])
        for line in response.text.splitlines()
        if line.startswith("data: {")
    ]
    return [c for c in chunks if c.get("usage")]


def test_streamed_request_with_include_usage_returns_the_usage_chunk(sent):
    response = _post(stream=True, stream_options=_ASK)

    assert sent[0]["stream_options"] == _ASK
    assert _usage_chunks(response) == [{"choices": [], "usage": _USAGE}]
    row = OBS.recent_requests(limit=1)[0]
    assert (row["in_tok"], row["out_tok"]) == (12, 7)


def test_streamed_request_without_stream_options_sends_the_same_payload(sent):
    response = _post(stream=True)

    assert sent == [{"model": "qwen3.5-4b", "messages": _MESSAGES, "stream": True}]
    assert _usage_chunks(response) == []


def test_non_streamed_request_never_forwards_stream_options(sent):
    _post(stream_options=_ASK)

    assert sent == [{"model": "qwen3.5-4b", "messages": _MESSAGES}]
