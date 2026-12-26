"""The design-review synthetic hub boots with no reading of this machine."""

from __future__ import annotations

from scripts import design_review_synthetic
from src import host_profile, install, password, server
from src.health import watch
from src.http import webapp_config
from src.observability import system_stats
from src.process import server_process
from src.usage import copilot_usage

# Everything ``serve`` swaps for good, so the test can put it back.
_SWAPPED = (
    (host_profile, "CONFIG_PATH"), (webapp_config, "DEFAULT_CONFIG_PATH"), (watch, "WATCH"),
    (system_stats, "ram_stats"), (system_stats, "cpu_stats"), (system_stats, "gpu_stats"),
    (install, "run_all_checks"), (install, "cached_report"), (copilot_usage, "read_usage"),
    (server_process, "lan_ip"),
)


def test_the_synthetic_hub_serves_an_invented_machine(monkeypatch, tmp_path):
    for module, name in _SWAPPED:
        monkeypatch.setattr(module, name, getattr(module, name))
    monkeypatch.setenv(password.ENV_VAR, str(tmp_path / "app_password.json"))
    seen = {}

    def _boot() -> None:
        seen["health"] = watch.WATCH.detail()
        seen["ram"] = system_stats.ram_stats()

    monkeypatch.setattr(server, "main", _boot)

    design_review_synthetic.serve(1, tmp_path)

    assert (seen["health"]["verdict"], seen["health"]["reason"]) == ("ok", "No pressure found")
    assert [d["drive"] for d in seen["health"]["drives"]] == ["C:"]
    assert seen["ram"]["total_gb"] == 32.0
