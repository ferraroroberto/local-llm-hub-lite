"""Which processes are the roots of the launcher's running Jobs.

The launcher owns the Jobs and lists each running one's root process in
``GET /api/jobs/running``; every process under a root is that Job's. A Job is
started by the launcher's ``run-job`` executor, so a process under one that the
list does not name may still be a Job's while the list is not complete.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Dict, Optional, Tuple

import httpx

from src.host_profile import launcher_url

logger = logging.getLogger(__name__)

_LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})
# Loopback answers in milliseconds, and a sample waits for it.
_TIMEOUT_S = 1.0
# A launcher that is down is not asked at every sample: a refused connection takes the whole timeout on Windows.
_RETRY_S = 15.0

OK, PARTIAL, UNKNOWN, OFF = "ok", "partial", "unknown", "off"


@dataclass(frozen=True)
class RunningJobs:
    """``roots`` is ``{pid: start time}``. While ``state`` is ``unknown`` they are the last ones listed."""

    state: str = UNKNOWN
    roots: Dict[int, float] = field(default_factory=dict)

    @property
    def complete(self) -> bool:
        return self.state in (OK, OFF)


def _parse(body: Any) -> RunningJobs:
    roots = {int(job["pid"]): float(job["pid_create_time"]) for job in body["jobs"]}
    return RunningJobs(PARTIAL if int(body["unconfirmed"]) else OK, roots)


class JobsReader:
    """Not thread-safe: one sampler thread owns it, and its one kept-open connection."""

    def __init__(self, base_url: Optional[str] = None, *, transport: Optional[httpx.BaseTransport] = None,
                 steady: Callable[[], float] = time.monotonic) -> None:
        self._base = base_url
        self._transport, self._steady = transport, steady
        self._client: Optional[httpx.Client] = None
        self._retry_at = float("-inf")
        self._last = RunningJobs()

    def read(self) -> RunningJobs:
        if self._base is None:
            try:
                self._base = launcher_url()
            except (OSError, ValueError) as exc:
                logger.warning("⚠️ lane load: %s", exc)
                return self._last
        if not self._base:
            return RunningJobs(OFF)
        if self._steady() < self._retry_at:
            return self._last
        try:
            now = _parse(self._get())
        except (httpx.HTTPError, httpx.InvalidURL, KeyError, TypeError, ValueError) as exc:
            self._retry_at = self._steady() + _RETRY_S
            now = replace(self._last, state=UNKNOWN)
            logger.debug("lane load: running Jobs unreadable: %s", type(exc).__name__)
        if now.state != self._last.state:
            logger.info("ℹ️ lane load: the launcher's running Jobs are %s", now.state)
        self._last = now
        return now

    def _get(self) -> Any:
        if self._client is None:
            # The launcher's certificate names another host, or is self-signed; only loopback goes unverified.
            verify = httpx.URL(self._base).host not in _LOOPBACK
            self._client = httpx.Client(verify=verify, timeout=_TIMEOUT_S, trust_env=False, transport=self._transport)
        # security-exempt: the address is the owner's own setting or the loopback default; no request reaches it
        answer = self._client.get(f"{self._base}/api/jobs/running")
        answer.raise_for_status()
        return answer.json()
