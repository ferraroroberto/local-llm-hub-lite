"""Machine health alerts: free-space and port-exhaustion rules, delivery and the cooldown."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from src.health.watch import AlertLedger, HealthWatch, alert_text

from ._fakes import FakeClock, Fixed, healthy_probes, memory


def _drive(free_gb: float, total_gb: float = 1000.0, drive: str = "C:"):
    return [{"drive": drive, "free_gb": free_gb, "total_gb": total_gb,
             "free_percent": round(100.0 * free_gb / total_gb, 1)}]


def _event(ts: float, event_id: int = 4231):
    proto = "udp" if event_id == 4266 else "tcp"
    return {"record_id": 1, "ts": ts, "event_id": event_id, "protocol": proto, "reason": "TCP ran out of ephemeral ports"}


class Notifier:
    def __init__(self, fail: bool = False) -> None:
        self.fail, self.sent = fail, []

    def send_text(self, text: str) -> None:
        if self.fail:
            raise ConnectionError("https://api.telegram.org/bot<secret>/sendMessage refused")
        self.sent.append(text)


def _watch(clock, probe_map, notifier=None, ledger=None) -> HealthWatch:
    watch = HealthWatch(probe_map, clock=clock, host_id=lambda: "host-a", ledger=ledger or AlertLedger(),
                        run=lambda send: send())
    if notifier is not None:
        watch.set_alert_channel(lambda: notifier, "Hub")
    return watch


def _finding(payload, metric):
    return next(f for f in payload["findings"] if f["metric"] == metric)


@pytest.mark.parametrize(("free_gb", "total_gb", "level"), [
    pytest.param(8.0, 100.0, "act", id="under-10-gb"),
    pytest.param(40.0, 1000.0, "act", id="under-5-percent"),
    pytest.param(120.0, 1000.0, "watch", id="under-15-percent"),
    pytest.param(400.0, 1000.0, None, id="room"),
])
def test_free_space_rule(free_gb, total_gb, level):
    clock = FakeClock()
    probe_map = {**healthy_probes(clock), "space": Fixed(clock, _drive(free_gb, total_gb))}
    watch = _watch(clock, probe_map)
    watch.tick()
    body = watch.detail()
    found = [f["level"] for f in body["findings"] if f["metric"] == "disk_free"]
    assert found == ([level] if level else [])
    assert body["drives"][0]["drive"] == "C:"
    assert body["system"]["disk_free_gb"] == free_gb


def test_a_recent_exhaustion_event_is_act_and_an_older_one_watch():
    clock = FakeClock()
    probe_map = {**healthy_probes(clock), "port_events": Fixed(clock, [_event(clock.now - 60)])}
    watch = _watch(clock, probe_map)
    watch.tick()
    finding = _finding(watch.detail(), "tcp_exhaustion")
    assert finding["level"] == "act"
    assert "1 min ago" in finding["reason"]

    probe_map["port_events"].value = [_event(clock.now - 40 * 60)]
    watch.tick()
    assert _finding(watch.detail(), "tcp_exhaustion")["level"] == "watch"


def test_a_port_reuse_event_is_never_act():
    clock = FakeClock()
    probe_map = {**healthy_probes(clock), "port_events": Fixed(clock, [_event(clock.now - 30, 4227)])}
    watch = _watch(clock, probe_map)
    watch.tick()
    assert _finding(watch.detail(), "tcp_exhaustion")["level"] == "watch"


def test_lite_rows_stay_out_of_the_upstream_shaped_payload():
    clock = FakeClock()
    watch = _watch(clock, {**healthy_probes(clock), "space": Fixed(clock, _drive(500.0))})
    watch.tick()
    assert "drives" not in watch.current() and "port_events" not in watch.current()
    assert watch.detail()["drives"]


def _act_then_clear(clock, probe_map, watch):
    probe_map["memory"].value = memory(commit_percent=96.0)
    watch.tick()
    probe_map["memory"].value = memory()
    watch.tick()


def test_an_act_alert_is_sent_once_then_held_inside_the_cooldown():
    clock = FakeClock()
    probe_map = {**healthy_probes(clock), "memory": Fixed(clock, memory())}
    notifier = Notifier()
    watch = _watch(clock, probe_map, notifier)
    _act_then_clear(clock, probe_map, watch)
    acts = [a for a in watch.detail()["alerts"] if a["kind"] == "act"]
    assert acts[-1]["delivery"] == "sent"
    assert notifier.sent == [alert_text("Hub", acts[-1]["reason"], acts[-1]["fix"])]

    clock.advance(3600)
    _act_then_clear(clock, probe_map, watch)
    acts = [a for a in watch.detail()["alerts"] if a["kind"] == "act"]
    assert acts[-1]["delivery"] == "held"
    assert "60 min ago" in acts[-1]["delivery_note"]
    assert len(notifier.sent) == 1

    clock.advance(6 * 3600)
    _act_then_clear(clock, probe_map, watch)
    assert len(notifier.sent) == 2


def test_a_failed_send_starts_no_cooldown_and_names_only_the_error_type():
    clock = FakeClock()
    probe_map = {**healthy_probes(clock), "memory": Fixed(clock, memory())}
    notifier = Notifier(fail=True)
    watch = _watch(clock, probe_map, notifier)
    _act_then_clear(clock, probe_map, watch)
    act = [a for a in watch.detail()["alerts"] if a["kind"] == "act"][-1]
    assert act["delivery"] == "failed"
    assert act["delivery_note"] == "the send raised ConnectionError"

    notifier.fail = False
    _act_then_clear(clock, probe_map, watch)
    assert [a for a in watch.detail()["alerts"] if a["kind"] == "act"][-1]["delivery"] == "sent"


def test_no_channel_is_recorded_as_unconfigured():
    clock = FakeClock()
    probe_map = {**healthy_probes(clock), "memory": Fixed(clock, memory(commit_percent=96.0))}
    watch = _watch(clock, probe_map)
    watch.set_alert_channel(lambda: None, "Hub")
    watch.tick()
    act = watch.detail()["alerts"][-1]
    assert act["delivery"] == "unconfigured"
    assert "webapp_config.json" in act["delivery_note"]


def test_the_cooldown_survives_a_restart(tmp_path):
    path = tmp_path / "health_alerts.json"
    AlertLedger(lambda: path).record("commit_percent", 1000.0)
    assert AlertLedger(lambda: path).last_sent("commit_percent") == 1000.0
    path.write_text("not json", encoding="utf-8")
    assert AlertLedger(lambda: path).last_sent("commit_percent") is None


def test_detail_endpoint_serves_lite_rows(monkeypatch):
    from app_web.routers import machines
    from src.server import app

    clock = FakeClock()
    watch = _watch(clock, {**healthy_probes(clock), "space": Fixed(clock, _drive(500.0))})
    watch.tick()
    monkeypatch.setattr(machines.health_watch, "WATCH", watch)
    body = TestClient(app).get("/admin/api/machines/health/detail").json()
    assert body["drives"][0]["free_gb"] == 500.0
    assert body["port_events"] == []
