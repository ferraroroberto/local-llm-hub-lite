"""Demand-paced sampling: the sampler's cadence, its wake-up and the stats read's demand."""

from __future__ import annotations

import asyncio
import time

import pytest
from fastapi.testclient import TestClient

from src.health import live_stats


@pytest.fixture(autouse=True)
def _reset_live():
    yield
    live_stats.LIVE._last_demand = None


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_unwatched_hub_samples_at_the_idle_cadence():
    live = live_stats.LiveStats(Clock())
    assert not live.watched()
    assert live.interval_s() == live_stats.IDLE_INTERVAL_S
    assert live_stats.IDLE_INTERVAL_S >= 10 * live_stats.LIVE_INTERVAL_S


def test_a_stats_read_holds_the_live_cadence_for_the_demand_window():
    clock = Clock()
    live = live_stats.LiveStats(clock)
    live.note_demand()
    assert live.interval_s() == live_stats.LIVE_INTERVAL_S
    clock.now += live_stats.DEMAND_WINDOW_S - 0.1
    assert live.watched()
    clock.now += 0.2
    assert not live.watched()
    assert live.interval_s() == live_stats.IDLE_INTERVAL_S


def test_demand_cuts_an_idle_sleep_short():
    live = live_stats.LiveStats()

    async def scenario() -> float:
        started = time.monotonic()
        sleeper = asyncio.create_task(live.sleep(live_stats.IDLE_INTERVAL_S))
        await asyncio.sleep(0.05)
        live.note_demand()
        await asyncio.wait_for(sleeper, timeout=2.0)
        return time.monotonic() - started

    assert asyncio.run(scenario()) < 2.0


def test_a_poll_inside_the_window_does_not_wake_the_live_sleep():
    """Waking on every poll would add one sample per poll on top of the live cadence."""
    live = live_stats.LiveStats()
    live.note_demand()

    async def scenario() -> bool:
        sleeper = asyncio.create_task(live.sleep(0.5))
        await asyncio.sleep(0.05)
        live.note_demand()
        await asyncio.sleep(0.1)
        return sleeper.done()

    assert asyncio.run(scenario()) is False


def test_hub_stats_read_marks_a_viewer_watching(monkeypatch):
    from src import server as server_mod
    from src.observability import system_stats

    monkeypatch.setattr(system_stats, "gpu_stats", lambda: [])
    monkeypatch.setattr(live_stats.LIVE, "_last_demand", None)

    resp = TestClient(server_mod.app).get("/admin/api/hub/stats")

    assert resp.status_code == 200, resp.text
    assert live_stats.LIVE.watched()
