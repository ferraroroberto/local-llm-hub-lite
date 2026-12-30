"""The invented readings a captured hub serves in place of this machine's."""

from __future__ import annotations

from scripts import synthetic_readings
from src import install
from src.health import lanes, watch
from src.observability import system_stats
from src.process import server_process
from src.usage import copilot_usage


def _volatile_free(payload):
    """A health payload without its sample times and what each sample cost."""
    volatile = {"sampled_at", "sample_ms", "cpu_ms"}
    ports = {k: v for k, v in payload["ports"].items() if k not in volatile}
    return {**{k: v for k, v in payload.items() if k not in volatile}, "ports": ports}


def test_every_machine_reading_is_the_invented_one(monkeypatch):
    synthetic_readings.install(monkeypatch.setattr)

    first = watch.WATCH.detail()
    assert (first["verdict"], first["reason"], first["host_id"]) == ("ok", "No pressure found", "this-pc")
    assert first["port_events"] == []
    assert [d["drive"] for d in first["drives"]] == ["C:"]

    watch.WATCH.tick()
    later = watch.WATCH.detail()
    for payload in (first, later):
        payload.pop("samples")
        payload["ports"].pop("samples")
    assert _volatile_free(later) == _volatile_free(first)

    lanes.WATCH.tick()
    assert (lanes.WATCH.current()["lanes"], lanes.WATCH.current()["others"]) == ([], [])
    assert system_stats.ram_stats()["total_gb"] == 32.0
    assert system_stats.gpu_stats()[0]["name"] == "NVIDIA GeForce RTX 4060"
    assert install.run_all_checks().worst_status == "ok"
    assert install.cached_report(1.0)[0].worst_status == "ok"
    assert [s["windows"]["30"]["sessions"] for s in copilot_usage.read_usage()["sources"]] == [15, 15]
    assert server_process.lan_ip() is None
