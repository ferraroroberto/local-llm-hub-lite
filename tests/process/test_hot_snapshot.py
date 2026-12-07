"""The in-memory snapshot behind the Models tab's tile list."""

from __future__ import annotations

import asyncio

import pytest

from src.process.hot_snapshot import HotSnapshot


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _counting_snapshot(clock: _Clock, gate: asyncio.Event | None = None):
    calls = {"n": 0}

    async def _build() -> int:
        calls["n"] += 1
        n = calls["n"]
        if gate is not None:
            await gate.wait()
        return n

    return HotSnapshot(_build, refresh_after_s=1.0, stale_after_s=15.0, clock=clock), calls


def test_a_young_answer_is_served_without_a_rebuild() -> None:
    async def scenario() -> None:
        clock = _Clock()
        snap, calls = _counting_snapshot(clock)
        assert await snap.read() == (1, 0.0)
        clock.now += 0.5
        assert await snap.read() == (1, 0.5)
        assert calls["n"] == 1

    asyncio.run(scenario())


def test_an_older_answer_is_served_and_rebuilt_in_the_background() -> None:
    async def scenario() -> None:
        clock = _Clock()
        snap, calls = _counting_snapshot(clock)
        await snap.read()
        clock.now += 5.0
        value, age = await snap.read()
        assert (value, age) == (1, 5.0)
        await asyncio.sleep(0)  # let the background rebuild run
        value, age = await snap.read()
        assert (value, age) == (2, 0.0)
        assert calls["n"] == 2

    asyncio.run(scenario())


def test_a_stale_answer_rebuilds_inline() -> None:
    async def scenario() -> None:
        clock = _Clock()
        snap, calls = _counting_snapshot(clock)
        await snap.read()
        clock.now += 60.0
        assert (await snap.read())[0] == 2
        assert calls["n"] == 2

    asyncio.run(scenario())


def test_a_write_makes_the_next_read_rebuild_inline() -> None:
    async def scenario() -> None:
        clock = _Clock()
        snap, calls = _counting_snapshot(clock)
        await snap.read()
        snap.mark_dirty()
        assert (await snap.read())[0] == 2

    asyncio.run(scenario())


def test_a_build_begun_before_a_write_is_not_served_as_current() -> None:
    async def scenario() -> None:
        clock = _Clock()
        gate = asyncio.Event()
        snap, calls = _counting_snapshot(clock, gate)
        first = asyncio.ensure_future(snap.read())
        await asyncio.sleep(0)  # build 1 is in flight, from before the write
        snap.mark_dirty()
        second = asyncio.ensure_future(snap.read())
        await asyncio.sleep(0)
        gate.set()
        assert (await first)[0] == 1
        assert (await second)[0] == 2  # its own build, not the pre-write one
        # The pre-write answer was never stored as current.
        assert (await snap.read())[0] == 2
        assert calls["n"] == 2

    asyncio.run(scenario())


def test_concurrent_inline_reads_share_one_build() -> None:
    async def scenario() -> None:
        clock = _Clock()
        gate = asyncio.Event()
        snap, calls = _counting_snapshot(clock, gate)
        reads = [asyncio.ensure_future(snap.read()) for _ in range(3)]
        await asyncio.sleep(0)
        gate.set()
        assert [r[0] for r in await asyncio.gather(*reads)] == [1, 1, 1]
        assert calls["n"] == 1

    asyncio.run(scenario())


def test_a_failed_inline_build_raises_and_is_not_stored() -> None:
    async def scenario() -> None:
        async def _boom() -> int:
            raise RuntimeError("scan failed")

        snap = HotSnapshot(_boom, refresh_after_s=1.0, stale_after_s=15.0)
        with pytest.raises(RuntimeError):
            await snap.read()
        with pytest.raises(RuntimeError):
            await snap.read()

    asyncio.run(scenario())
