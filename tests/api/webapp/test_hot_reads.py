"""The admin's two slow reads answer from memory: the stats read from the 2 s
sampler's last reading, the install read from the last battery's report."""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from src import install as install_mod
from src import server as server_mod
from src.observability import system_stats
from src.observability.hub_observability import OBS


@pytest.fixture
def no_live_probe(monkeypatch):
    def _boom(*_a, **_k):
        raise AssertionError("live probe ran while a fresh reading was in memory")

    monkeypatch.setattr(system_stats, "gpu_stats", _boom)
    monkeypatch.setattr(system_stats, "ram_stats", _boom)
    monkeypatch.setattr(system_stats, "cpu_stats", _boom)


def test_stats_served_from_the_sampler_reading(no_live_probe, monkeypatch) -> None:
    monkeypatch.setattr(OBS, "_latest_resources", None)
    OBS.record_resources({"percent": 41.0}, {"percent": 7.0}, [{"name": "gpu", "vram_percent": 12.0}])
    body = TestClient(server_mod.app).get("/admin/api/hub/stats").json()
    assert body["ram"] == {"percent": 41.0}
    assert body["cpu"] == {"percent": 7.0}
    assert body["gpus"][0]["vram_percent"] == 12.0
    assert 0.0 <= body["age_s"] < 10.0
    assert "history" in body


def test_stale_sampler_reading_is_read_live(monkeypatch) -> None:
    monkeypatch.setattr(OBS, "_latest_resources", (time.monotonic() - 60.0, {"ram": {}, "cpu": {}, "gpus": []}))
    monkeypatch.setattr(system_stats, "ram_stats", lambda: {"percent": 50.0})
    monkeypatch.setattr(system_stats, "cpu_stats", lambda: {"percent": 5.0})
    monkeypatch.setattr(system_stats, "gpu_stats", lambda: [])
    body = TestClient(server_mod.app).get("/admin/api/hub/stats").json()
    assert body["ram"] == {"percent": 50.0}
    assert body["age_s"] == 0.0


@pytest.fixture
def battery(monkeypatch):
    """Count battery runs; each run returns a one-check report."""
    monkeypatch.setattr(install_mod, "_cached_report", None)
    monkeypatch.setattr(install_mod, "_cached_at", 0.0)
    monkeypatch.setattr(install_mod, "_cache_generation", 0)
    calls = {"n": 0}

    def _run(*, use_cache: bool = False):
        calls["n"] += 1
        report = install_mod.Report(checks=[install_mod.Check("venv", "venv", "ok")])
        install_mod._cached_report = report
        install_mod._cached_at = time.monotonic()
        return report

    monkeypatch.setattr(install_mod, "run_all_checks", _run)
    return calls


def test_install_status_reuses_the_last_report(battery) -> None:
    client = TestClient(server_mod.app)
    assert client.get("/admin/api/install/status").json()["age_s"] == 0.0
    second = client.get("/admin/api/install/status").json()
    assert battery["n"] == 1
    assert second["checks"][0]["id"] == "venv"
    assert second["age_s"] >= 0.0


def test_install_status_fresh_runs_the_battery(battery) -> None:
    client = TestClient(server_mod.app)
    client.get("/admin/api/install/status")
    client.get("/admin/api/install/status?fresh=1")
    assert battery["n"] == 2


def test_install_report_too_old_is_rebuilt_inline(battery, monkeypatch) -> None:
    client = TestClient(server_mod.app)
    client.get("/admin/api/install/status")
    monkeypatch.setattr(install_mod, "_cached_at", time.monotonic() - 3600.0)
    assert client.get("/admin/api/install/status").json()["age_s"] == 0.0
    assert battery["n"] == 2


def test_invalidate_drops_the_report(monkeypatch) -> None:
    monkeypatch.setattr(install_mod, "_cached_report", install_mod.Report(checks=[]))
    monkeypatch.setattr(install_mod, "_cached_at", time.monotonic())
    monkeypatch.setattr(install_mod, "_cache_generation", 0)
    install_mod.invalidate_cache()
    assert install_mod.cached_report(300.0) is None


def test_battery_started_before_a_fix_does_not_store_its_report(monkeypatch) -> None:
    monkeypatch.setattr(install_mod, "_cached_report", None)
    monkeypatch.setattr(install_mod, "_cached_at", 0.0)
    monkeypatch.setattr(install_mod, "_cache_generation", 0)
    ok = install_mod.Check("x", "x", "ok")

    def _deps_while_a_fix_lands():
        install_mod.invalidate_cache()
        return ok

    for name in ("_check_python_venv", "_check_host_profile", "_check_gpu", "_check_llama_cpp"):
        monkeypatch.setattr(install_mod, name, lambda: ok)
    for name in ("_check_registry", "_check_foundry", "_check_models", "_check_ports"):
        monkeypatch.setattr(install_mod, name, lambda: [])
    monkeypatch.setattr(install_mod, "_whisper_enabled", lambda: False)
    monkeypatch.setattr(install_mod, "_check_deps", _deps_while_a_fix_lands)

    install_mod.run_all_checks()
    assert install_mod.cached_report(300.0) is None


def test_models_tiles_served_from_memory_until_a_stop(monkeypatch) -> None:
    from app_web.routers import models as models_router
    from src.process import backend_process as bp
    from src.process.outcomes import Outcome, Result

    scans = {"n": 0}

    def _scan(*_ports):
        scans["n"] += 1
        return {}

    monkeypatch.setattr(models_router, "snapshot_listening_pids", _scan)
    monkeypatch.setattr(bp, "stop", lambda _mid: Result(Outcome.STOPPED))
    client = TestClient(server_mod.app)
    first = client.get("/admin/api/models").json()
    second = client.get("/admin/api/models").json()
    assert scans["n"] == 1
    assert second["models"] == first["models"]
    assert 0.0 <= second["age_s"] < 1.0
    model_id = first["models"][0]["id"]
    assert client.post(f"/admin/api/models/{model_id}/stop").status_code == 200
    client.get("/admin/api/models")
    assert scans["n"] == 2
