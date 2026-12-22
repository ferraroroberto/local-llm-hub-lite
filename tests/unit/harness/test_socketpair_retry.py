"""A momentary socket failure while an event loop starts does not fail a test."""

from __future__ import annotations

import socket

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.unit.harness.retry import ATTEMPTS, retrying_socketpair


@pytest.mark.windows_only  # only Windows' emulated socketpair calls accept()
def test_a_request_survives_one_refused_loopback_connection(monkeypatch):
    real_accept = socket.socket.accept
    refused: list[bool] = []

    def accept(self):
        if not refused:
            refused.append(True)
            raise OSError("injected refusal")
        return real_accept(self)

    monkeypatch.setattr(socket.socket, "accept", accept)
    with pytest.warns(RuntimeWarning, match="injected refusal"):
        assert TestClient(FastAPI()).get("/absent").status_code == 404
    assert refused


def test_a_failure_that_persists_is_still_raised():
    calls: list[bool] = []

    def always_refused():
        calls.append(True)
        raise OSError("still refused")

    with pytest.warns(RuntimeWarning), pytest.raises(OSError, match="still refused"):
        retrying_socketpair(always_refused)()
    assert len(calls) == ATTEMPTS
