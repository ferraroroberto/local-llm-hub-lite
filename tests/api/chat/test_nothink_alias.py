"""The shipped ``qwen3.5-4b-nothink`` id: thinking stays off on every chat shape.

The registry is the committed one; only the llama-server calls are faked.
"""

from __future__ import annotations

from typing import Any, Dict, Iterator, List

import httpx
import pytest
import yaml
from fastapi.testclient import TestClient

from src import host_profile
from src import server as server_mod
from src.process import model_registry
from src.routes import anthropic_messages, token_counting
from src.translation import chat_translation

_ID = "qwen3.5-4b-nothink"
_OFF = {"enable_thinking": False}
_REQUEST = {"model": _ID, "max_tokens": 16, "messages": [{"role": "user", "content": "hi"}]}
_REPLY = {
    "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"},
                 "finish_reason": "stop"}],
    "usage": {"prompt_tokens": 1, "completion_tokens": 1},
}


def _post(path: str, **overrides: Any) -> httpx.Response:
    r = TestClient(server_mod.app).post(path, json={**_REQUEST, **overrides})
    assert r.status_code == 200, r.text
    return r


def _capture_buffered(monkeypatch, module: Any) -> Dict[str, Any]:
    captured: Dict[str, Any] = {}

    def fake(base_url, model, messages, **kwargs):
        captured.update(kwargs, base_url=base_url)
        return dict(_REPLY)

    monkeypatch.setattr(module, "call_openai_chat", fake)
    return captured


def _capture_stream(monkeypatch, module: Any) -> Dict[str, Any]:
    captured: Dict[str, Any] = {}

    def fake(base_url, model, messages, **kwargs) -> Iterator[str]:
        captured.update(kwargs)
        yield "data: [DONE]"

    monkeypatch.setattr(module, "call_openai_chat_stream", fake)
    return captured


def test_chat_completions_turns_thinking_off_for_a_client_that_says_nothing(monkeypatch):
    captured = _capture_buffered(monkeypatch, server_mod)

    _post("/v1/chat/completions")

    assert captured["extra"] == {"chat_template_kwargs": _OFF}
    assert captured["base_url"] == model_registry.resolve("qwen35_4b").url


def test_messages_turns_thinking_off(monkeypatch):
    captured = _capture_buffered(monkeypatch, chat_translation)

    _post("/v1/messages")

    assert captured["extra"] == {"chat_template_kwargs": _OFF}


def test_streamed_messages_turns_thinking_off(monkeypatch):
    captured = _capture_stream(monkeypatch, anthropic_messages)

    _post("/v1/messages", stream=True)

    assert captured["extra"]["chat_template_kwargs"] == _OFF
    assert captured["extra"]["stream_options"] == {"include_usage": True}


def test_count_tokens_renders_the_template_the_request_would_use(monkeypatch):
    bodies: List[Dict[str, Any]] = []

    class _Llama:
        def post(self, url: str, *, json: Dict[str, Any], timeout: float) -> httpx.Response:
            if httpx.URL(url).path == "/apply-template":
                bodies.append(json)
                return httpx.Response(200, json={"prompt": "p"})
            return httpx.Response(200, json={"tokens": [1]})

    monkeypatch.setattr(token_counting, "get_sync_client", lambda: _Llama())

    _post("/v1/messages/count_tokens")

    assert bodies[0]["chat_template_kwargs"] == _OFF


@pytest.mark.parametrize("overlay", [None, "models.foundry.yaml"])
def test_every_shipped_alias_points_at_an_enabled_backend(overlay, write_config):
    """An alias copies its backend's port, and an overlay's ``enabled`` list
    replaces the shipped one, so both files have to keep the pair together."""
    config_dir = host_profile.CONFIG_PATH.parent
    config = yaml.safe_load((config_dir / "models.yaml").read_text(encoding="utf-8"))
    if overlay:
        extra = yaml.safe_load((config_dir / overlay).read_text(encoding="utf-8"))
        config = host_profile.merge_overlay(config, extra)
    write_config(config)

    enabled = model_registry.enabled_models()
    owners = {m.port for m in enabled if model_registry.is_launchable(m)}
    aliases = [m for m in enabled if m.virtual]

    assert _ID in [m.display_name for m in aliases]
    assert [m.id for m in aliases if m.port not in owners] == []
