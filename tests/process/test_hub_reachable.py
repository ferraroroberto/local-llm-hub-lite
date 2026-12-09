"""The hub's own liveness probe answers from the shared client, not from a guess."""

from __future__ import annotations

from src.process import server_process


class _Resp:
    def __init__(self, status_code: int) -> None:
        self.status_code = status_code


class _Client:
    def __init__(self, outcome) -> None:
        self._outcome = outcome

    def get(self, url, timeout=None):
        if isinstance(self._outcome, Exception):
            raise self._outcome
        return self._outcome


def test_is_reachable_true_on_200(monkeypatch):
    monkeypatch.setattr(server_process, "get_sync_client", lambda: _Client(_Resp(200)))
    assert server_process.is_reachable() is True


def test_is_reachable_false_on_other_status(monkeypatch):
    monkeypatch.setattr(server_process, "get_sync_client", lambda: _Client(_Resp(503)))
    assert server_process.is_reachable() is False


def test_is_reachable_false_when_the_probe_raises(monkeypatch):
    monkeypatch.setattr(
        server_process, "get_sync_client", lambda: _Client(OSError("refused"))
    )
    assert server_process.is_reachable() is False
