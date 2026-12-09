"""The tray's waits are tied to the budgets they have to outlast."""

from __future__ import annotations

from src.process.backend_process import STOP_KILL_WAIT_S, STOP_TERMINATE_WAIT_S
from src.process.serving_state import LOAD_DEADLINE_S
from tray import tray


def test_model_wait_outlasts_the_hub_load_budget():
    """The tray must not call a model unreachable while the hub still counts
    it as loading."""
    assert tray.MODEL_READY_WAIT_S > LOAD_DEADLINE_S


def test_admin_call_outlasts_a_full_backend_stop():
    """A model stop can run the whole terminate, kill sequence."""
    worst_stop_s = STOP_TERMINATE_WAIT_S + STOP_KILL_WAIT_S
    assert tray.ADMIN_CALL_TIMEOUT_S > worst_stop_s


def test_admin_call_names_the_tray_as_sender(monkeypatch):
    """Every hub request says which feature sent it."""
    seen: dict = {}

    class _Resp:
        content = b""
        is_success = True

        def json(self):
            return {}

    def _fake_request(method, url, **kw):
        seen.update(kw)
        return _Resp()

    monkeypatch.setattr(tray.httpx, "request", _fake_request)
    app = tray.TrayApp.__new__(tray.TrayApp)
    app.hub = type("_Hub", (), {"base_url": lambda self: "http://127.0.0.1:1"})()
    assert app._admin_call("GET", "/x")[0] is True
    assert seen["headers"] == {"X-Client-Id": "local-llm-hub-lite/tray-admin"}
