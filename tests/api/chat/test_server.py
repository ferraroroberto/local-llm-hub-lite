"""Unit tests for the server — no real backend calls.

We monkeypatch ``call_openai_chat`` (the llama-server seam) so the tests
are fast and deterministic.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from src import server as server_mod
from src.translation import chat_translation as chat_translation_mod


def _fake_openai_response(text: str = "Hello from fake backend"):
    return {
        "id": "chatcmpl-x",
        "object": "chat.completion",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": text},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 5, "completion_tokens": 7},
    }


def test_health():
    client = TestClient(server_mod.app)
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_messages_single_turn(monkeypatch):
    seen = {}

    def fake_call(base_url, model, messages, *, max_tokens=None,
                  temperature=None, timeout=600.0, extra=None, headers=None):
        seen["messages"] = messages
        seen["model"] = model
        return _fake_openai_response("Paris")

    monkeypatch.setattr(chat_translation_mod, "call_openai_chat", fake_call)

    client = TestClient(server_mod.app)
    r = client.post(
        "/v1/messages",
        json={
            "model": "qwen3.5-4b",
            "max_tokens": 64,
            "system": "Answer in one word.",
            "messages": [{"role": "user", "content": "Capital of France?"}],
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert body["type"] == "message"
    assert body["role"] == "assistant"
    assert body["content"] == [{"type": "text", "text": "Paris"}]
    assert body["model"] == "qwen3.5-4b"
    assert body["stop_reason"] == "end_turn"
    assert body["usage"]["input_tokens"] == 5
    assert body["usage"]["output_tokens"] == 7
    # System prompt becomes the first OpenAI-shape message; the user turn
    # follows verbatim.
    assert seen["messages"][0] == {"role": "system", "content": "Answer in one word."}
    assert seen["messages"][1] == {"role": "user", "content": "Capital of France?"}
    # The upstream is addressed by the row's display_name.
    assert seen["model"] == "qwen3.5-4b"


def test_messages_length_finish_maps_to_max_tokens_with_zeroed_cache(monkeypatch):
    """``finish_reason: length`` becomes ``max_tokens``; llama-server has no
    prompt cache, so both cache usage fields stay on the wire as zero."""
    raw = _fake_openai_response("cut off")
    raw["choices"][0]["finish_reason"] = "length"

    monkeypatch.setattr(
        chat_translation_mod, "call_openai_chat", lambda *a, **k: raw
    )

    r = TestClient(server_mod.app).post(
        "/v1/messages",
        json={
            "model": "qwen3.5-4b",
            "max_tokens": 4,
            "messages": [{"role": "user", "content": "hi"}],
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert body["stop_reason"] == "max_tokens"
    assert body["usage"]["cache_creation_input_tokens"] == 0
    assert body["usage"]["cache_read_input_tokens"] == 0


def test_messages_multi_turn_preserves_roles(monkeypatch):
    captured = {}

    def fake_call(base_url, model, messages, **kwargs):
        captured["messages"] = messages
        return _fake_openai_response("ok")

    monkeypatch.setattr(chat_translation_mod, "call_openai_chat", fake_call)

    client = TestClient(server_mod.app)
    r = client.post(
        "/v1/messages",
        json={
            "model": "qwen3.5-4b",
            "max_tokens": 64,
            "messages": [
                {"role": "user", "content": "hi"},
                {"role": "assistant", "content": "hello"},
                {"role": "user", "content": "how are you"},
            ],
        },
    )
    assert r.status_code == 200
    assert [(m["role"], m["content"]) for m in captured["messages"]] == [
        ("user", "hi"),
        ("assistant", "hello"),
        ("user", "how are you"),
    ]


def test_messages_content_blocks_flatten_to_text(monkeypatch):
    captured = {}

    def fake_call(base_url, model, messages, **kwargs):
        captured["messages"] = messages
        return _fake_openai_response("ok")

    monkeypatch.setattr(chat_translation_mod, "call_openai_chat", fake_call)

    client = TestClient(server_mod.app)
    r = client.post(
        "/v1/messages",
        json={
            "model": "qwen3.5-4b",
            "max_tokens": 64,
            "messages": [
                {"role": "user", "content": [
                    {"type": "text", "text": "line one"},
                    {"type": "text", "text": "line two"},
                ]},
            ],
        },
    )
    assert r.status_code == 200
    assert captured["messages"][0]["content"] == "line one\nline two"


def test_messages_image_block_returns_400(monkeypatch):
    def fake_call(base_url, model, messages, **kwargs):
        raise AssertionError("upstream must not be reached for image input")

    monkeypatch.setattr(chat_translation_mod, "call_openai_chat", fake_call)

    client = TestClient(server_mod.app)
    r = client.post(
        "/v1/messages",
        json={
            "model": "qwen3.5-4b",
            "max_tokens": 64,
            "messages": [
                {"role": "user", "content": [
                    {"type": "image",
                     "source": {"type": "base64", "media_type": "image/png", "data": "AAAA"}},
                ]},
            ],
        },
    )
    assert r.status_code == 400
    body = r.json()
    # Anthropic error envelope, not FastAPI's {"detail": ...} (#460).
    assert body["type"] == "error"
    assert body["error"]["type"] == "invalid_request_error"
    assert "text-only" in body["error"]["message"]


def test_messages_upstream_error_returns_502(monkeypatch):
    from src.translation.openai_upstream import UpstreamError

    def fake_call(base_url, model, messages, **kwargs):
        raise UpstreamError("boom")

    monkeypatch.setattr(chat_translation_mod, "call_openai_chat", fake_call)

    client = TestClient(server_mod.app)
    r = client.post(
        "/v1/messages",
        json={
            "model": "qwen3.5-4b",
            "max_tokens": 64,
            "messages": [{"role": "user", "content": "hi"}],
        },
    )
    assert r.status_code == 502
    body = r.json()
    assert body["type"] == "error"
    assert body["error"]["type"] == "api_error"
    assert "boom" in body["error"]["message"]


def test_unknown_model_request_lands_in_the_live_ring():
    """A /v1/messages call naming no registered model answers 400 and the
    request still shows up in the ring behind /admin/api/hub/requests/recent."""
    client = TestClient(server_mod.app)
    marker = "unit-live-ring-marker"
    r = client.post(
        "/v1/messages",
        json={"model": marker, "messages": [{"role": "user", "content": "hi"}]},
    )
    assert r.status_code == 400, r.text
    rows = client.get("/admin/api/hub/requests/recent").json()["requests"]
    row = next((q for q in rows if q["model"] == marker), None)
    assert row is not None, rows
    assert row["status"] == 400
    assert row["latency_ms"] >= 0


def test_hub_status_carries_the_counters_the_page_polls_for():
    """The page makes one 4 s read for the pill and the counters table, so the
    counter rows ride in /admin/api/hub/status."""
    client = TestClient(server_mod.app)
    marker = "unit-status-counters-marker"
    client.post("/v1/messages", json={"model": marker, "messages": [{"role": "user", "content": "hi"}]})
    body = client.get("/admin/api/hub/status").json()
    assert isinstance(body["counters"], list)
    assert body["counters"], body


def test_hub_status_summary_totals_the_counters_for_the_glance():
    """The Hub glance's figures are the counters' totals plus one median over
    every request since start, with the window it covers."""
    client = TestClient(server_mod.app)
    client.post("/v1/messages", json={"model": "unit-glance-marker", "messages": [{"role": "user", "content": "hi"}]})
    body = client.get("/admin/api/hub/status").json()
    summary = body["summary"]
    assert summary["requests"] == sum(c["requests"] for c in body["counters"])
    assert summary["errors"] == sum(c["errors"] for c in body["counters"])
    assert summary["errors"] >= 1  # the marker model is unknown, so it answered 400
    assert isinstance(summary["p50_ms"], float)
    assert summary["since_uptime_s"] >= 0


def test_overall_p50_is_none_before_any_request():
    """A hub that has served nothing reports no median, never a made-up zero."""
    from src.observability.hub_observability import Observatory

    assert Observatory().overall_p50_ms() is None
