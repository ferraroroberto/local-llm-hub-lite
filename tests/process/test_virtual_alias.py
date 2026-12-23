"""A ``virtual`` alias owns no process: nothing starts, adopts, kills or offers
one under its id, and its requests count against the backend that answers.
"""

from __future__ import annotations

import os

import pytest

from src import run_backend
from src.process import backend_process as bp
from src.process import model_registry, on_demand
from src.process import server_process as sp
from src.process.outcomes import Outcome, Result
from tray import tray


@pytest.fixture(autouse=True)
def _registry(write_config):
    write_config({
        "hosts": {"local": {"enabled": ["owner", "alias"]}},
        "models": {
            "owner": {"display_name": "m", "backend": "openai", "engine": "llama-server",
                      "port": 8123, "startup": "on_demand", "idle_unload_minutes": 5},
            "alias": {"display_name": "m-nothink", "backend": "openai",
                      "port": 8123, "virtual": True},
        },
    })
    on_demand.reset()
    bp._STATES.clear()
    yield
    on_demand.reset()
    bp._STATES.clear()


def _forbid(monkeypatch, module, name: str) -> None:
    def _boom(*args, **kwargs):
        raise AssertionError(f"{name} must not be called")

    monkeypatch.setattr(module, name, _boom)


def test_start_refuses_an_alias_even_while_its_backend_answers(monkeypatch):
    _forbid(monkeypatch, bp, "is_reachable")

    assert bp.start("alias").outcome is Outcome.NOT_LAUNCHABLE


def test_force_stop_on_an_alias_never_kills_the_backend(monkeypatch):
    monkeypatch.setattr(bp, "find_port_pids", lambda port: [os.getpid()])
    _forbid(monkeypatch, bp, "kill_pid")

    ok, _ = bp.force_stop_external("alias")

    assert ok is False


def test_a_restarted_hub_inherits_the_backend_once(monkeypatch):
    monkeypatch.setattr(sp, "snapshot_listening_pids", lambda *_ports: {8123: [os.getpid()]})
    monkeypatch.setattr(bp, "_holder_matches", lambda proc, model: True)

    assert bp.inherit_running_backends() == 1
    assert list(bp.running_backends()) == ["owner"]


def test_the_tray_and_the_launcher_offer_no_alias(monkeypatch):
    monkeypatch.setattr(tray, "ensure_auth_token", lambda: None)

    menu = tray.TrayApp(tray.TrayConfig())

    assert [m.id for m in menu._models] == ["owner"]
    assert run_backend._run_backend("alias") == 2


def test_a_request_to_an_alias_loads_and_holds_its_backend(monkeypatch):
    started: list[str] = []
    monkeypatch.setattr(on_demand, "READY_POLL_S", 0.01)
    monkeypatch.setattr(bp, "is_reachable", lambda m, timeout=1.5: bool(started))
    monkeypatch.setattr(bp, "running_backends", dict)
    monkeypatch.setattr(
        bp, "start", lambda mid: (started.append(mid), Result(Outcome.STARTED))[1])
    alias = model_registry.resolve("alias")

    on_demand.ensure_ready(alias)
    with on_demand.tracking(alias):
        assert on_demand._idle_state("owner")[0] == 1

    assert started == ["owner"]
