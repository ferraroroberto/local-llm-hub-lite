"""Demand-paced sampling: how often the resource sampler runs.

Only the Hub tab's sparklines read the sampler's output, and each sample
shells out to ``nvidia-smi``, so an unwatched hub would otherwise start a
process every two seconds for nobody. The sampler runs at the live cadence
only while a viewer has read the stats recently, and at the idle cadence
otherwise. A stats read records demand and wakes a sleeping sampler, so the
viewer's next poll is fresh.
"""

from __future__ import annotations

import asyncio
import threading
import time
from typing import Callable, Optional

# A viewer watching: fine enough that the sparklines look live.
LIVE_INTERVAL_S = 2.0
# Nobody watching: the history keeps a coarse trace at two nvidia-smi spawns a minute.
IDLE_INTERVAL_S = 30.0
# A viewer counts as watching this long after its last read: the Hub tab polls while
# visible and stops in a hidden tab, so a few missed polls end the window.
DEMAND_WINDOW_S = 15.0


class LiveStats:
    """The demand window and the sampler's wake-up. Thread-safe: request handlers
    note demand on the event loop that also runs the sampler."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._last_demand: Optional[float] = None
        self._wake: Optional[asyncio.Event] = None

    def note_demand(self) -> None:
        """A viewer read the stats: keep the live cadence, and cut an idle sleep short
        when this read starts the window. Call on the sampler's event loop."""
        was_watched = self.watched()
        with self._lock:
            self._last_demand = self._clock()
        # Only the idle-to-watched edge wakes the sampler: waking it on every poll
        # would sample once per poll on top of the live cadence.
        if not was_watched and self._wake is not None:
            self._wake.set()

    def watched(self) -> bool:
        with self._lock:
            last = self._last_demand
        return last is not None and self._clock() - last < DEMAND_WINDOW_S

    def interval_s(self) -> float:
        return LIVE_INTERVAL_S if self.watched() else IDLE_INTERVAL_S

    async def sleep(self, seconds: float) -> None:
        """Sleep ``seconds``, or less when demand arrives while idle."""
        # A fresh event per sleep: an asyncio.Event binds to the loop it first waits on.
        wake = self._wake = asyncio.Event()
        try:
            await asyncio.wait_for(wake.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            pass
        finally:
            self._wake = None


LIVE = LiveStats()
