"""An in-memory answer for a slow admin read, rebuilt off the request path.

The Models tab polls its tile list every few seconds, and building that list
scans the listening ports and probes each live backend over HTTP. Serving the
last build from memory keeps the poll in single-digit milliseconds:

- a read younger than ``refresh_after_s`` is served as it is;
- an older read is still served, and starts one background rebuild, so
  rebuilding happens only while someone is reading;
- a read older than ``stale_after_s``, or one after :meth:`mark_dirty`,
  rebuilds inline: a stale or pre-write answer is never served as current;
- every answer carries its age.

A generation counter guards the dirty mark: a rebuild that began before a
write is stored as already out of date, so the next read rebuilds again
rather than showing the state the write replaced.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Awaitable, Callable, Generic, Optional, Tuple, TypeVar

logger = logging.getLogger(__name__)

T = TypeVar("T")


class HotSnapshot(Generic[T]):
    """The last answer of ``build`` with the refresh rules in the module docstring."""

    def __init__(
        self,
        build: Callable[[], Awaitable[T]],
        *,
        refresh_after_s: float,
        stale_after_s: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._build = build
        self._refresh_after_s = refresh_after_s
        self._stale_after_s = stale_after_s
        self._clock = clock
        self.reset()

    def reset(self) -> None:
        """Forget the stored answer and any rebuild in flight."""
        self._value: Optional[T] = None
        self._built_at = 0.0
        self._built_generation = -1
        self._generation = 0
        self._inflight: Optional[asyncio.Task] = None
        self._inflight_generation = -1

    def mark_dirty(self) -> None:
        """A write changed what ``build`` would return: the next read rebuilds inline."""
        self._generation += 1

    async def read(self) -> Tuple[T, float]:
        """The current answer and its age in seconds."""
        if self._value is not None and self._built_generation == self._generation:
            age = self._clock() - self._built_at
            if age < self._stale_after_s:
                if age >= self._refresh_after_s:
                    self._rebuild()
                return self._value, age
        # shield: a reader that disconnects must not cancel a build other readers share.
        value, started_at = await asyncio.shield(self._rebuild())
        return value, max(0.0, self._clock() - started_at)

    def _rebuild(self) -> asyncio.Task:
        """The rebuild in flight for the current generation, started if there is none."""
        task = self._inflight
        if (
            task is not None
            and not task.done()
            and self._inflight_generation == self._generation
            and task.get_loop() is asyncio.get_running_loop()
        ):
            return task
        generation = self._generation
        task = asyncio.get_running_loop().create_task(self._run(generation))
        task.add_done_callback(self._log_failure)
        self._inflight, self._inflight_generation = task, generation
        return task

    async def _run(self, generation: int) -> Tuple[T, float]:
        started_at = self._clock()
        value = await self._build()
        # A build overtaken by a newer one never replaces the newer answer.
        if generation >= self._built_generation:
            self._value, self._built_at, self._built_generation = value, started_at, generation
        logger.debug("hot snapshot rebuilt in %.0f ms", (self._clock() - started_at) * 1000)
        return value, started_at

    @staticmethod
    def _log_failure(task: asyncio.Task) -> None:
        # A background rebuild has no awaiting reader to raise into; the inline
        # path re-raises the same exception to its caller as well.
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            logger.warning("⚠️ hot snapshot rebuild failed: %s", exc)
