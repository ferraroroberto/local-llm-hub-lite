"""Tests for SSE streaming and ``<think>`` stripping in the OpenAI shape.

Covers:

- ``ThinkStripper`` over chunked input (tag straddles boundary).
- ``strip_think_blocks`` on a complete string.
- ``clean_openai_response`` (non-stream): strips think tags and folds
  ``reasoning_content`` into empty ``content``.
- ``iter_cleaned_sse``: full SSE filter pipeline yields cleaned
  ``data:`` frames and passes through ``[DONE]`` / blank lines.
- ``/v1/chat/completions`` with ``stream=true``: returns SSE
  (``text/event-stream``) and proxies cleaned chunks.
- ``/v1/chat/completions`` non-stream: response has think blocks
  removed.
"""

from __future__ import annotations

import json
from typing import Iterator, List

import pytest
from fastapi.testclient import TestClient

from src import server as server_mod
from src.translation import chat_translation as chat_translation_mod
from src.translation import openai_upstream as upstream_mod
from src.translation.openai_upstream import (
    ThinkStripper,
    clean_openai_chunk,
    clean_openai_response,
    iter_cleaned_sse,
    strip_think_blocks,
)

# ---- ThinkStripper unit tests ----

def test_strip_think_blocks_complete_string():
    src = "Before <think>secret</think>after"
    assert strip_think_blocks(src) == "Before after"


def test_strip_think_blocks_multiline():
    src = "x<think>\nlots\nof\nthink\n</think>y"
    assert strip_think_blocks(src) == "xy"


def test_strip_think_blocks_drops_unterminated_block():
    # A reply cut off mid-thinking never gets its closing tag.
    assert strip_think_blocks("<think>\nstill thinking") == ""
    assert strip_think_blocks("a<think>x</think>b<think>cut </thi") == "ab"


def test_think_stripper_split_open_tag():
    s = ThinkStripper()
    out1 = s.feed("hello <thi")
    out2 = s.feed("nk>secret</think>world")
    out3 = s.flush()
    assert out1 + out2 + out3 == "hello world"


def test_think_stripper_split_close_tag():
    s = ThinkStripper()
    out1 = s.feed("a<think>thinking ab")
    out2 = s.feed("out it</thi")
    out3 = s.feed("nk>b")
    out4 = s.flush()
    assert out1 + out2 + out3 + out4 == "ab"


def test_think_stripper_no_tags_pass_through():
    s = ThinkStripper()
    parts = ["he", "ll", "o ", "wor", "ld"]
    out = "".join(s.feed(p) for p in parts) + s.flush()
    assert out == "hello world"


def test_think_stripper_unterminated_drops_tail():
    # Stream cut off mid-thinking: nothing to recover.
    s = ThinkStripper()
    out = s.feed("answer is...<think>still thinking when stream died")
    assert out == "answer is..."
    assert s.flush() == ""


# ---- clean_openai_response (non-stream) ----

def _resp(content: str = "", reasoning_content: str = "") -> dict:
    msg = {"role": "assistant", "content": content}
    if reasoning_content:
        msg["reasoning_content"] = reasoning_content
    return {
        "id": "x", "object": "chat.completion", "model": "qwen3.5-4b",
        "choices": [{"index": 0, "message": msg, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }


def test_clean_openai_response_strips_think():
    r = _resp(content="<think>plan</think>The answer is 4.")
    clean_openai_response(r)
    assert r["choices"][0]["message"]["content"] == "The answer is 4."


def test_clean_openai_response_folds_reasoning_when_content_empty():
    r = _resp(content="", reasoning_content="The answer is 4.")
    clean_openai_response(r)
    assert r["choices"][0]["message"]["content"] == "The answer is 4."


def test_clean_openai_response_prefers_content_when_present():
    r = _resp(content="Direct answer", reasoning_content="Long reasoning")
    clean_openai_response(r)
    # Don't clobber a real content field with reasoning.
    assert r["choices"][0]["message"]["content"] == "Direct answer"


# ---- iter_cleaned_sse pipeline ----

def _sse_lines(*chunks: dict) -> List[str]:
    lines: List[str] = []
    for c in chunks:
        lines.append("data: " + json.dumps(c))
        lines.append("")  # SSE record terminator
    lines.append("data: [DONE]")
    return lines


def _delta(content: str = "", reasoning_content: str = "") -> dict:
    delta = {}
    if content:
        delta["content"] = content
    if reasoning_content:
        delta["reasoning_content"] = reasoning_content
    return {
        "id": "x", "object": "chat.completion.chunk", "model": "qwen3.5-4b",
        "choices": [{"index": 0, "delta": delta, "finish_reason": None}],
    }


def _finish_chunk(idx: int = 0, finish_reason: str = "stop") -> dict:
    return {
        "id": "x", "object": "chat.completion.chunk", "model": "qwen3.5-4b",
        "choices": [{"index": idx, "delta": {}, "finish_reason": finish_reason}],
    }


def _reassemble(cleaned_lines: List[str]) -> str:
    out = ""
    for line in cleaned_lines:
        if not line.startswith("data:"):
            continue
        payload = line[len("data:"):].strip()
        if payload == "[DONE]" or payload == "":
            continue
        obj = json.loads(payload)
        delta = (obj.get("choices") or [{}])[0].get("delta", {})
        out += delta.get("content") or ""
    return out


def test_iter_cleaned_sse_strips_think_across_chunks():
    raw = _sse_lines(
        _delta("Hello <thi"),
        _delta("nk>secret</think>world"),
        _delta(" friend"),
    )
    cleaned: List[str] = list(iter_cleaned_sse(iter(raw)))
    # Reassemble the content deltas the client would see.
    seen_content = ""
    for line in cleaned:
        if not line.startswith("data:"):
            continue
        payload = line[len("data:"):].strip()
        if payload == "[DONE]":
            continue
        obj = json.loads(payload)
        delta = obj["choices"][0].get("delta", {})
        seen_content += delta.get("content") or ""
    assert seen_content == "Hello world friend"


def test_iter_cleaned_sse_passes_done_unchanged():
    raw = ["data: [DONE]"]
    out = list(iter_cleaned_sse(iter(raw)))
    assert out == ["data: [DONE]"]


def test_iter_cleaned_sse_passes_blank_lines():
    raw = ["", "data: [DONE]"]
    out = list(iter_cleaned_sse(iter(raw)))
    assert out == ["", "data: [DONE]"]


def test_iter_cleaned_sse_flushes_trailing_tag_at_finish_chunk():
    """#51: a tail that looks like it might start a ``<think`` tag (any
    ``<...`` within the last 6 chars) is held back by ThinkStripper and
    must be flushed once the upstream's finish chunk arrives — otherwise
    it is silently dropped. Repro from the issue: deltas ``<p>``, ``Hello``,
    ``</p>`` then a finish chunk."""
    raw = _sse_lines(_delta("<p>"), _delta("Hello"), _delta("</p>"), _finish_chunk())
    cleaned = list(iter_cleaned_sse(iter(raw)))
    assert _reassemble(cleaned) == "<p>Hello</p>"
    assert cleaned[-1] == "data: [DONE]"


def test_iter_cleaned_sse_flushes_on_stream_end_without_finish_or_done():
    """Defensive fallback: upstream connection closes without ever sending
    a finish chunk or ``[DONE]`` — the held-back tail must still reach the
    client instead of vanishing with the dropped connection."""
    raw = _sse_lines(_delta("<p>"), _delta("Hello"), _delta("</p>"))[:-1]  # drop [DONE]
    cleaned = list(iter_cleaned_sse(iter(raw)))
    assert _reassemble(cleaned) == "<p>Hello</p>"


# ---- end-to-end against /v1/chat/completions ----

def test_chat_completions_strips_think_non_stream(monkeypatch):
    def fake_call(base_url, model, messages, *, max_tokens=None, temperature=None,
                  timeout=600.0, extra=None, headers=None):
        return {
            "id": "x", "object": "chat.completion", "model": model,
            "choices": [{
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": "<think>step 1\nstep 2</think>final answer",
                },
                "finish_reason": "stop",
            }],
            "usage": {"prompt_tokens": 5, "completion_tokens": 4, "total_tokens": 9},
        }

    monkeypatch.setattr(server_mod, "call_openai_chat", fake_call)

    client = TestClient(server_mod.app)
    r = client.post(
        "/v1/chat/completions",
        json={
            "model": "qwen3.5-4b",
            "messages": [{"role": "user", "content": "hi"}],
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["choices"][0]["message"]["content"] == "final answer"


@pytest.mark.parametrize(
    ("path", "module", "read_text"),
    [
        ("/v1/chat/completions", server_mod,
         lambda body: body["choices"][0]["message"]["content"]),
        ("/v1/messages", chat_translation_mod,
         lambda body: body["content"][0]["text"]),
    ],
)
def test_reply_cut_off_mid_thinking_is_empty_non_stream(monkeypatch, path, module, read_text):
    def fake_call(base_url, model, messages, **kwargs):
        return {
            "id": "x", "object": "chat.completion", "model": model,
            "choices": [{
                "index": 0,
                "message": {"role": "assistant", "content": "<think>\nThinking Process:"},
                "finish_reason": "length",
            }],
            "usage": {"prompt_tokens": 5, "completion_tokens": 4, "total_tokens": 9},
        }

    monkeypatch.setattr(module, "call_openai_chat", fake_call)

    r = TestClient(server_mod.app).post(
        path,
        json={
            "model": "qwen3.5-4b",
            "max_tokens": 4,
            "messages": [{"role": "user", "content": "hi"}],
        },
    )
    assert r.status_code == 200, r.text
    assert read_text(r.json()) == ""


def test_chat_completions_streaming_proxies_sse(monkeypatch):
    """End-to-end: stream=true returns SSE with cleaned content deltas."""

    def fake_stream(base_url, model, messages, *, max_tokens=None, temperature=None,
                    timeout=600.0, extra=None, headers=None) -> Iterator[str]:
        for line in _sse_lines(
            _delta("<think>plan"),
            _delta(" some</think>"),
            _delta("Hello "),
            _delta("world!"),
        ):
            yield line

    monkeypatch.setattr(server_mod, "call_openai_chat_stream", fake_stream)

    client = TestClient(server_mod.app)
    with client.stream(
        "POST",
        "/v1/chat/completions",
        json={
            "model": "qwen3.5-4b",
            "stream": True,
            "messages": [{"role": "user", "content": "hi"}],
        },
    ) as r:
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        body = "".join(r.iter_text())

    # Parse out the data frames.
    reassembled = ""
    saw_done = False
    for line in body.splitlines():
        if not line.startswith("data:"):
            continue
        payload = line[len("data:"):].strip()
        if payload == "[DONE]":
            saw_done = True
            continue
        obj = json.loads(payload)
        delta = obj["choices"][0].get("delta", {})
        reassembled += delta.get("content") or ""
    assert reassembled == "Hello world!"
    assert saw_done


def test_chat_completions_streaming_passes_trailing_usage_frame(monkeypatch):
    """llama-server (--jinja mode) emits the usage object on a final chunk
    that arrives *after* all content deltas. The cleaned SSE passthrough
    must forward that trailing frame intact so clients can read usage."""

    def fake_stream(base_url, model, messages, *, max_tokens=None, temperature=None,
                    timeout=600.0, extra=None, headers=None) -> Iterator[str]:
        content_chunks = [_delta("Hello "), _delta("world!")]
        usage_chunk = {
            "id": "x", "object": "chat.completion.chunk", "model": model,
            "choices": [],
            "usage": {"prompt_tokens": 12, "completion_tokens": 7, "total_tokens": 19},
        }
        for line in _sse_lines(*content_chunks, usage_chunk):
            yield line

    monkeypatch.setattr(server_mod, "call_openai_chat_stream", fake_stream)

    client = TestClient(server_mod.app)
    with client.stream(
        "POST",
        "/v1/chat/completions",
        json={
            "model": "qwen3.5-4b",
            "stream": True,
            "messages": [{"role": "user", "content": "hi"}],
        },
    ) as r:
        assert r.status_code == 200
        body = "".join(r.iter_text())

    usages = []
    for line in body.splitlines():
        if not line.startswith("data:"):
            continue
        payload = line[len("data:"):].strip()
        if payload == "[DONE]":
            continue
        obj = json.loads(payload)
        if obj.get("usage"):
            usages.append(obj["usage"])
    assert usages == [{"prompt_tokens": 12, "completion_tokens": 7, "total_tokens": 19}]


def test_chat_completions_stream_upstream_error(monkeypatch):
    def fake_stream(*args, **kwargs):
        raise upstream_mod.UpstreamError("boom")
        yield  # pragma: no cover

    monkeypatch.setattr(server_mod, "call_openai_chat_stream", fake_stream)

    client = TestClient(server_mod.app)
    with client.stream(
        "POST",
        "/v1/chat/completions",
        json={
            "model": "qwen3.5-4b",
            "stream": True,
            "messages": [{"role": "user", "content": "hi"}],
        },
    ) as r:
        assert r.status_code == 200  # SSE always opens 200
        body = "".join(r.iter_text())
    assert "boom" in body
    assert "[DONE]" in body


# ---- response_format / chat_template_kwargs passthrough (issue #159) ----

_RESPONSE_FORMAT = {"type": "json_schema", "json_schema": {"name": "ok", "schema": {"type": "object"}}}
_TEMPLATE_KWARGS = {"enable_thinking": False}


def test_chat_completions_forwards_structured_params_non_stream(monkeypatch):
    """response_format + chat_template_kwargs reach the upstream `extra` (non-stream)."""
    captured: dict = {}

    def fake_call(base_url, model, messages, *, max_tokens=None, temperature=None,
                  timeout=600.0, extra=None, headers=None):
        captured["extra"] = extra
        return {
            "id": "x", "object": "chat.completion", "model": model,
            "choices": [{
                "index": 0,
                "message": {"role": "assistant", "content": "{}"},
                "finish_reason": "stop",
            }],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        }

    monkeypatch.setattr(server_mod, "call_openai_chat", fake_call)

    client = TestClient(server_mod.app)
    r = client.post(
        "/v1/chat/completions",
        json={
            "model": "qwen3.5-4b",
            "messages": [{"role": "user", "content": "hi"}],
            "response_format": _RESPONSE_FORMAT,
            "chat_template_kwargs": _TEMPLATE_KWARGS,
        },
    )
    assert r.status_code == 200, r.text
    extra = captured["extra"]
    assert extra is not None
    assert extra["response_format"] == _RESPONSE_FORMAT
    assert extra["chat_template_kwargs"] == _TEMPLATE_KWARGS


def test_chat_completions_forwards_structured_params_stream(monkeypatch):
    """response_format + chat_template_kwargs reach the upstream `extra` (stream)."""
    captured: dict = {}

    def fake_stream(base_url, model, messages, *, max_tokens=None, temperature=None,
                    timeout=600.0, extra=None, headers=None) -> Iterator[str]:
        captured["extra"] = extra
        for line in _sse_lines(_delta("ok")):
            yield line

    monkeypatch.setattr(server_mod, "call_openai_chat_stream", fake_stream)

    client = TestClient(server_mod.app)
    with client.stream(
        "POST",
        "/v1/chat/completions",
        json={
            "model": "qwen3.5-4b",
            "stream": True,
            "messages": [{"role": "user", "content": "hi"}],
            "response_format": _RESPONSE_FORMAT,
            "chat_template_kwargs": _TEMPLATE_KWARGS,
        },
    ) as r:
        assert r.status_code == 200
        _ = "".join(r.iter_text())

    extra = captured["extra"]
    assert extra is not None
    assert extra["response_format"] == _RESPONSE_FORMAT
    assert extra["chat_template_kwargs"] == _TEMPLATE_KWARGS


def test_chat_completions_omits_structured_params_when_absent(monkeypatch):
    """No response_format/chat_template_kwargs in `extra` when the client omits them."""
    captured: dict = {}

    def fake_call(base_url, model, messages, *, max_tokens=None, temperature=None,
                  timeout=600.0, extra=None, headers=None):
        captured["extra"] = extra
        return {
            "id": "x", "object": "chat.completion", "model": model,
            "choices": [{
                "index": 0,
                "message": {"role": "assistant", "content": "hi"},
                "finish_reason": "stop",
            }],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        }

    monkeypatch.setattr(server_mod, "call_openai_chat", fake_call)

    client = TestClient(server_mod.app)
    r = client.post(
        "/v1/chat/completions",
        json={
            "model": "qwen3.5-4b",
            "messages": [{"role": "user", "content": "hi"}],
        },
    )
    assert r.status_code == 200, r.text
    # extra collapses to None when nothing optional is sent.
    assert captured["extra"] is None


# ---- no-think virtual alias injection (issue #161) ----
# The lite config ships no virtual alias row, so these build one via the
# write_config fixture: a `virtual` row sharing qwen's port with an
# `inject_extra` overlay — the mechanism `Model.inject_extra` +
# `_build_openai_extra` still implement.

def _nothink_config(write_config, monkeypatch):
    write_config({
        "hub": {"port": 8000},
        "hosts": {"pc": {"platform": "win32", "default": True,
                         "enabled": ["qwen", "qwen_nothink"]}},
        "models": {
            "qwen": {"display_name": "qwen3.5-4b", "backend": "openai",
                     "port": 8088, "aliases": ["agentic_light"]},
            "qwen_nothink": {
                "display_name": "qwen3.5-4b-nothink", "backend": "openai",
                "port": 8088, "virtual": True,
                "inject_extra": {"chat_template_kwargs": {"enable_thinking": False}},
            },
        },
    })


def _capture_call(captured: dict):
    def fake_call(base_url, model, messages, *, max_tokens=None, temperature=None,
                  timeout=600.0, extra=None, headers=None):
        captured["extra"] = extra
        captured["base_url"] = base_url
        return {
            "id": "x", "object": "chat.completion", "model": model,
            "choices": [{
                "index": 0,
                "message": {"role": "assistant", "content": "ok"},
                "finish_reason": "stop",
            }],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        }
    return fake_call


def test_nothink_alias_injects_chat_template_kwargs(monkeypatch, write_config):
    """model=qwen3.5-4b-nothink folds enable_thinking:false into the upstream
    payload AND routes to qwen's :8088 backend — no second process."""
    captured: dict = {}
    _nothink_config(write_config, monkeypatch)
    monkeypatch.setattr(server_mod, "call_openai_chat", _capture_call(captured))

    client = TestClient(server_mod.app)
    r = client.post(
        "/v1/chat/completions",
        json={
            "model": "qwen3.5-4b-nothink",
            "messages": [{"role": "user", "content": "hi"}],
        },
    )
    assert r.status_code == 200, r.text
    assert captured["extra"] == {"chat_template_kwargs": {"enable_thinking": False}}
    assert captured["base_url"] == "http://127.0.0.1:8088/v1"   # shares qwen


def test_plain_agentic_light_does_not_inject(monkeypatch, write_config):
    """Plain agentic_light (qwen3.5-4b) stays thinking-capable — no overlay."""
    captured: dict = {}
    _nothink_config(write_config, monkeypatch)
    monkeypatch.setattr(server_mod, "call_openai_chat", _capture_call(captured))

    client = TestClient(server_mod.app)
    r = client.post(
        "/v1/chat/completions",
        json={
            "model": "agentic_light",
            "messages": [{"role": "user", "content": "hi"}],
        },
    )
    assert r.status_code == 200, r.text
    # No tools, no inject_extra → extra collapses to None.
    assert captured["extra"] is None
    assert captured["base_url"] == "http://127.0.0.1:8088/v1"


def test_nothink_alias_caller_chat_template_kwargs_wins(monkeypatch, write_config):
    """A caller that sends its own chat_template_kwargs overrides the injected
    default (caller wins)."""
    captured: dict = {}
    _nothink_config(write_config, monkeypatch)
    monkeypatch.setattr(server_mod, "call_openai_chat", _capture_call(captured))

    client = TestClient(server_mod.app)
    r = client.post(
        "/v1/chat/completions",
        json={
            "model": "qwen3.5-4b-nothink",
            "messages": [{"role": "user", "content": "hi"}],
            "chat_template_kwargs": {"enable_thinking": True},
        },
    )
    assert r.status_code == 200, r.text
    assert captured["extra"] == {"chat_template_kwargs": {"enable_thinking": True}}


# ---- streaming reasoning fold ----


def test_stream_folds_reasoning_only_until_a_real_content_delta():
    strippers: dict = {}
    seen: set = set()
    out = []
    for chunk in (
        _delta(reasoning_content="think "),
        _delta(content="answer"),
        _delta(reasoning_content="late reasoning"),
    ):
        cleaned = clean_openai_chunk(chunk, strippers, seen)
        out.append(cleaned["choices"][0]["delta"])
    assert out[0]["content"] == "think "
    assert out[1]["content"] == "answer"
    # Once real content was seen, reasoning is no longer promoted to answer text.
    assert not out[2].get("content")
    assert out[2]["reasoning_content"] == "late reasoning"
