"""The machine health tick, its time budget, staleness and act alerts.

One tick every ``interval_s`` reads each probe in a worker thread and keeps
the result; the endpoint answers from that memory only, so a request never
waits on a probe. Each reading has a time budget: one that overruns is
discarded and reads ``unknown`` with how long it took, never its value. A
tick that hangs is never stacked on (the loop awaits it), and once the last
sample is stale the verdict says the tick is still running.

A move into ``act`` is an alert, sent to the owner through the app's own
notifier (Telegram, from `config/webapp_config.json`) on a send thread. Each alert row
records its delivery: ``sent``, ``failed``, ``unconfigured`` (no channel set
up), ``held`` (the same condition was sent inside the cooldown) or
``pending`` while the send runs. The cooldown is one message per condition per
``COOLDOWN_S``, counted from the last *successful* send and kept on disk, so
neither a restart nor a flapping condition re-sends it; a failed send starts
no cooldown, so the next move into ``act`` tries again.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional, Protocol

from . import probes, verdict

logger = logging.getLogger(__name__)

INTERVAL_S = 30.0
# Per reading: each probe is one in-process call measured in milliseconds on a
# busy desktop, so two seconds is a stall, not a slow read.
BUDGET_MS = 2000.0
STALE_AFTER_INTERVALS = 3
BOOT_DELAY_S = 10.0
_MAX_ALERTS = 20
_DISK_HISTORY = max(int(line["sustain"]) for line in verdict.DISK_LOAD.values())

# One page per condition per six hours: long enough that a condition that
# stays bad all afternoon pages once, short enough that the next day's repeat pages again.
COOLDOWN_S = 6 * 3600.0
ALERT_STATE_FILE = "health_alerts.json"
APP_DATA = "local-llm-hub-lite"

Probe = Callable[[], Any]


class AlertNotifier(Protocol):
    def send_text(self, text: str) -> None:
        """Deliver one plain-text message; raise on failure."""
        ...


NotifierSource = Callable[[], Optional[AlertNotifier]]
Runner = Callable[[Callable[[], None]], None]


class AlertLedger:
    """When each condition was last sent. In memory, or also in one JSON file when
    ``path`` is given, so a restart keeps the cooldown."""

    def __init__(self, path: Optional[Callable[[], Path]] = None) -> None:
        self._path = path
        self._sent: Optional[Dict[str, float]] = None
        self._lock = threading.Lock()

    def _load(self) -> Dict[str, float]:
        if self._sent is None:
            self._sent = {}
            if self._path is not None:
                try:
                    raw = json.loads(self._path().read_text(encoding="utf-8"))
                    self._sent = {str(k): float(v) for k, v in raw.items()}
                except FileNotFoundError:
                    pass
                except (OSError, ValueError, AttributeError) as exc:
                    logger.warning("⚠️ machine health: alert cooldowns unreadable, starting empty: %s", exc)
        return self._sent

    def last_sent(self, condition: str) -> Optional[float]:
        with self._lock:
            return self._load().get(condition)

    def record(self, condition: str, ts: float) -> None:
        with self._lock:
            sent = self._load()
            sent[condition] = ts
            if self._path is None:
                return
            from src.process.runtime_files import checked_write_path
            try:
                target = checked_write_path(self._path())
                # runtime-write-exempt: the path comes from runtime_data_dir in _ledger_path
                target.write_text(json.dumps(sent, indent=1), encoding="utf-8")
            except OSError as exc:
                logger.warning("⚠️ machine health: alert cooldown not saved: %s", exc)


def _send_thread(send: Callable[[], None]) -> None:
    threading.Thread(target=send, daemon=True, name="health-alert").start()


def alert_text(app_name: str, reason: str, fix: Optional[str]) -> str:
    """The one alert message: the app, what is wrong and the suggested fix."""
    return f"🚨 {app_name}: {reason}." + (f" Suggested: {fix}." if fix else "")


def condition_of(payload: Dict[str, Any]) -> str:
    """The cooldown key of an act verdict: the metric of its worst finding."""
    worst = next((f for f in payload.get("findings") or [] if f["level"] == "act"), None)
    return worst["metric"] if worst else "act"


class HealthWatch:
    """The latest sample and verdict for this machine. The tick thread writes,
    request handlers read; one lock guards both."""

    def __init__(self, probe_map: Optional[Dict[str, Probe]] = None, *,
                 clock: Callable[[], float] = time.time,
                 host_id: Callable[[], str] = lambda: "",
                 interval_s: float = INTERVAL_S, budget_ms: float = BUDGET_MS,
                 stale_after_intervals: int = STALE_AFTER_INTERVALS,
                 ledger: Optional[AlertLedger] = None, run: Runner = _send_thread,
                 cooldown_s: float = COOLDOWN_S) -> None:
        self._probes = probe_map
        self._clock = clock
        self._host_id = host_id
        self.interval_s = interval_s
        self._budget_ms = budget_ms
        self._stale_after_s = interval_s * stale_after_intervals
        self._lock = threading.Lock()
        self._sample: Optional[Dict[str, Any]] = None
        self._samples = 0
        self._disk_levels: Dict[str, Deque[Optional[str]]] = {}
        self._alerts: Deque[Dict[str, Any]] = deque(maxlen=_MAX_ALERTS)
        self._in_act = False
        self._running_since: Optional[float] = None
        self._ledger = ledger or AlertLedger()
        self._run = run
        self._cooldown_s = cooldown_s
        self._notifier: Optional[NotifierSource] = None
        self._app_name = "Local LLM Hub Lite"

    def set_alert_channel(self, notifier: NotifierSource, app_name: str) -> None:
        """Where an act alert goes: ``notifier`` is read at send time, so a channel
        configured later applies without a restart."""
        self._notifier = notifier
        self._app_name = app_name

    def _read(self, name: str, probe: Probe) -> Dict[str, Any]:
        start = self._clock()
        try:
            value = probe()
        except probes.Unsupported as exc:
            return {"state": "unsupported", "reason": str(exc), "value": None}
        except probes.Warming as exc:
            return {"state": "warming", "reason": str(exc), "value": None}  # state-literal-exempt: one probe's reading this tick (ok, failed, unsupported, warming, overrun), re-read every tick, never a lifecycle
        except Exception as exc:  # noqa: BLE001 — any failed read is an unknown reading, never a crash
            logger.info("ℹ️ machine health: %s reading failed: %r", name, exc)
            return {"state": "failed", "reason": str(exc) or type(exc).__name__, "value": None}  # state-literal-exempt: one probe's reading this tick (ok, failed, unsupported, warming, overrun), re-read every tick, never a lifecycle
        took_ms = (self._clock() - start) * 1000.0
        if took_ms > self._budget_ms:
            logger.warning("⚠️ machine health: %s reading took %.0f ms, over its %.0f ms budget",
                           name, took_ms, self._budget_ms)
            return {"state": "overrun", "value": None,
                    "reason": f"it took {took_ms:.0f} ms, over its {self._budget_ms:.0f} ms budget"}
        return {"state": "ok", "reason": None, "value": value}

    def mark_running(self) -> None:
        with self._lock:
            self._running_since = self._clock()

    def tick(self) -> Dict[str, Any]:
        """Read every probe once, keep the sample and alert on a move into or
        out of ``act``. Blocking: run it in a worker thread."""
        if self._probes is None:
            self._probes = probes.default_probes()
        self.mark_running()
        start, cpu_start = self._clock(), time.thread_time()
        readings = {name: self._read(name, probe) for name, probe in self._probes.items()}
        sample = {"ts": self._clock(), "readings": readings,
                  "sample_ms": round((self._clock() - start) * 1000.0, 1),
                  "cpu_ms": round((time.thread_time() - cpu_start) * 1000.0, 1)}
        with self._lock:
            self._sample = sample
            self._samples += 1
            self._running_since = None
            seen = set()
            for row in readings["disk"]["value"] or []:
                levels = self._disk_levels.setdefault(row["disk"], deque(maxlen=_DISK_HISTORY))
                levels.append(verdict.disk_level(row))
                seen.add(row["disk"])
            for disk in set(self._disk_levels) - seen:
                del self._disk_levels[disk]
        payload = self.current()
        self._alert_on_transition(payload)
        return payload

    def _alert_on_transition(self, payload: Dict[str, Any]) -> None:
        now = self._clock()
        with self._lock:
            if payload["verdict"] == "act" and not self._in_act:
                self._in_act = True
                alert = {"ts": now, "kind": "act", "reason": payload["reason"], "fix": payload["fix"],
                         "delivery": "pending", "delivery_note": None}
                self._alerts.append(alert)
                logger.warning("🚨 machine health: act: %s. Suggested: %s", payload["reason"], payload["fix"])
            elif payload["verdict"] != "act" and self._in_act:
                self._in_act = False
                # A clear is shown here and logged, never paged.
                self._alerts.append({"ts": now, "kind": "cleared", "reason": payload["reason"], "fix": None,
                                     "delivery": None, "delivery_note": None})
                logger.info("✅ machine health: cleared, now %s: %s", payload["verdict"], payload["reason"])
                return
            else:
                return
        self._deliver(alert, condition_of(payload), now)

    def _deliver(self, alert: Dict[str, Any], condition: str, now: float) -> None:
        last = self._ledger.last_sent(condition)
        if last is not None and now - last < self._cooldown_s:
            self._settle(alert, "held", f"this condition was sent {verdict.fmt_count((now - last) / 60)} min ago; "
                                        f"one message per condition every {verdict.fmt_count(self._cooldown_s / 3600)} h")
            return
        text = alert_text(self._app_name, alert["reason"], alert["fix"])
        source = self._notifier

        def send() -> None:
            try:
                notifier = source() if source else None
                if notifier is None:
                    logger.warning("⚠️ machine health alert unconfigured, not sent: %s", text)
                    self._settle(alert, "unconfigured", "no Telegram bot token and chat id in config/webapp_config.json")
                    return
                notifier.send_text(text)
            # Whatever the transport raises is recorded; its message can carry the bot URL, so only its type is.
            except Exception as exc:  # noqa: BLE001
                logger.warning("⚠️ machine health alert failed (%s): %s", type(exc).__name__, text)
                self._settle(alert, "failed", f"the send raised {type(exc).__name__}")
                return
            self._ledger.record(condition, now)
            logger.info("✅ machine health alert sent: %s", text)
            self._settle(alert, "sent", None)

        self._run(send)

    def _settle(self, alert: Dict[str, Any], delivery: str, note: Optional[str]) -> None:
        with self._lock:
            alert["delivery"], alert["delivery_note"] = delivery, note

    def _stale_reason(self, sample: Dict[str, Any], running_since: Optional[float]) -> Optional[str]:
        now = self._clock()
        age = now - sample["ts"]
        if age <= self._stale_after_s:
            return None
        if running_since is not None:
            return (f"The last sample is {verdict.fmt_count(age)} s old and the next one is still running "
                    f"after {verdict.fmt_count(now - running_since)} s, so a probe may be stuck")
        return f"The last sample is {verdict.fmt_count(age / 60)} min old"

    def detail(self) -> Dict[str, Any]:
        """The verdict payload with Lite's own rows (``drives``, ``port_events``), from memory only."""
        with self._lock:
            sample, samples, running_since = self._sample, self._samples, self._running_since
            disk_levels: Dict[str, List[Optional[str]]] = {k: list(v) for k, v in self._disk_levels.items()}
            alerts = [dict(a) for a in self._alerts]
        if sample is None:
            body = verdict.no_sample(self.interval_s)
        else:
            body = verdict.judge(sample, disk_levels, self.interval_s, samples,
                                 stale_reason=self._stale_reason(sample, running_since))
        return {"host_id": self._host_id(), **body, "enabled": True,
                "interval_s": self.interval_s, "samples": samples, "alerts": alerts}

    def current(self) -> Dict[str, Any]:
        """The verdict payload in local-llm-hub's shape, so a launcher reads either hub alike."""
        body = self.detail()
        body.pop("drives", None)
        body.pop("port_events", None)
        return body


def _host_id() -> str:
    from ..host_profile import resolve
    try:
        return resolve().id
    except (OSError, RuntimeError, ValueError) as exc:
        logger.info("ℹ️ machine health: host id unreadable: %s", exc)
        return ""


def _ledger_path() -> Path:
    from ..runtime_data import runtime_data_dir
    return runtime_data_dir(APP_DATA, create=True) / ALERT_STATE_FILE


WATCH = HealthWatch(host_id=_host_id, ledger=AlertLedger(_ledger_path))


async def run_loop() -> None:
    """Tick forever on the fixed cadence; a tick that raises is logged, never fatal."""
    from src.http.request_pools import HEALTH, run_in_pool

    await asyncio.sleep(BOOT_DELAY_S)
    first = True
    while True:
        try:
            payload = await run_in_pool(HEALTH, WATCH.tick)
            (logger.info if first else logger.debug)(
                "ℹ️ machine health: %s (%s), sample took %s ms, %s ms CPU", payload["verdict"],
                payload["reason"], payload["sample_ms"], payload["ports"]["cpu_ms"])
            first = False
        except Exception as exc:  # noqa: BLE001 — the loop must outlive one bad tick
            logger.warning("⚠️ machine health: tick raised: %r", exc)
        await asyncio.sleep(WATCH.interval_s)
