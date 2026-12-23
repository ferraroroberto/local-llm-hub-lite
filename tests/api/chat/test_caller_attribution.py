"""Which app sent a request: the ring's ``caller`` and the unknown-model 400 body.

An unknown model is the cheapest request to provoke (no backend is called), so
it drives the middleware end to end; the ring row is read back from ``OBS``.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from src import server as server_mod
from src.observability.hub_observability import CALLER_MAX_LEN, OBS, caller_from_headers
from src.process.model_registry import enabled_models

_BODY = {"model": "claude-haiku-4-5", "max_tokens": 16, "messages": [{"role": "user", "content": "hi"}]}


def _post(headers: dict[str, str] | None = None, path: str = "/v1/messages"):
    return TestClient(server_mod.app).post(path, json=_BODY, headers=headers or {})


def test_x_client_id_is_the_caller():
    r = _post({"X-Client-Id": "notes-app", "User-Agent": "python-httpx/1"})
    assert r.status_code == 400
    assert OBS.recent_errors(limit=1)[0]["caller"] == "notes-app"


def test_user_agent_is_the_fallback():
    _post({"User-Agent": "my-agent/2.0"})
    assert OBS.recent_errors(limit=1)[0]["caller"] == "my-agent/2.0"


def test_caller_is_empty_when_no_header_names_one():
    # The UI words an empty caller "unknown caller"; the API never invents a name.
    assert caller_from_headers({}) == ""
    assert caller_from_headers({"x-client-id": "   "}) == ""


def test_caller_reaches_the_request_ring_on_the_openai_route_too():
    _post({"X-Client-Id": "chat-app"}, path="/v1/chat/completions")
    assert OBS.recent_requests(limit=1)[0]["caller"] == "chat-app"


def test_caller_is_bounded_and_printable():
    caller = caller_from_headers({"x-client-id": "a\x1b[31mb" + "c" * 500})
    assert "\x1b" not in caller
    assert len(caller) == CALLER_MAX_LEN


def test_unknown_model_400_names_the_model_and_the_served_ids():
    served = [m.display_name for m in enabled_models()]
    assert served, "the test registry serves at least one model"

    messages = _post().json()["error"]["message"]
    chat = _post(path="/v1/chat/completions").json()["detail"]
    for text in (messages, chat):
        assert "unknown model 'claude-haiku-4-5'" in text
        for name in served:
            assert name in text
