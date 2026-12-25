"""In-memory live-ops surface for the hub.

The "is the kitchen on fire" pane that lives in-process, in-memory, and
answers "what's happening right now?".

Holds:
  * a ring buffer of the last ~200 routed requests
  * a ring buffer of the last ~50 non-2xx responses
  * per-backend counters since hub start (req, err, latencies, tokens)
  * a 5-minute ring of system resource samples for sparklines
  * an asyncio fan-out for SSE subscribers
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Callable, Deque, Dict, List, Optional, Tuple

from src.observability.async_fanout import AsyncFanout

logger = logging.getLogger(__name__)

REQUEST_RING_MAX = 200
ERROR_RING_MAX = 50
STATS_RING_MAX = 150  # 150 samples × 2s tick = 5 min


@dataclass
class RequestRecord:
    ts: float                 # wall-clock epoch seconds
    path: str                 # e.g. "/v1/messages"
    model: str = ""           # request model alias the client sent (what was *asked* for)
    # Model id that actually served the request, when the hub resolved the
    # requested name to something else — a role alias (``audio_transcribe``)
    # resolving to its backing model id. Empty when nothing resolved it (the
    # ordinary chat paths) — never guess: a consumer reads "requested=X
    # served=Y" only when this is set.
    served_model: str = ""
    # Host id that actually served the request — this is a single-host fork
    # (no chains, no remote hops, no peer hubs), so this is simply the
    # active host's id when a served backend is known. Set on the audio
    # paths alongside served_model. Empty when nothing resolved it.
    served_host: str = ""
    backend: str = ""         # "openai" | "whisper" | ""
    status: int = 0           # HTTP status of the response
    latency_ms: float = 0.0
    in_tok: int = 0
    out_tok: int = 0
    stop_reason: str = ""
    client: str = ""          # client IP (best-effort)
    # Which app sent it: the ``X-Client-Id`` header, else the ``User-Agent``,
    # else empty (the admin UI words that "unknown caller").
    caller: str = ""
    error_detail: str = ""    # filled when status >= 400


@dataclass
class BackendCounters:
    requests: int = 0
    errors: int = 0
    in_tok: int = 0
    out_tok: int = 0
    latencies_ms: List[float] = field(default_factory=list)


@dataclass
class StatSample:
    ts: float
    ram_percent: float
    cpu_percent: float = 0.0
    gpu0_vram_percent: Optional[float] = None
    gpu0_util_percent: Optional[float] = None


class ObservabilityCtx:
    """Per-request scratch space stashed on ``request.state.obs_ctx``.

    The middleware creates one of these; the route handler enriches it
    with model + token counts; the middleware finalises and pushes to
    the ring on response.
    """

    __slots__ = (
        "start_ns",
        "model",
        "served_model",
        "served_host",
        "backend",
        "in_tok",
        "out_tok",
        "stop_reason",
        "error_detail",
    )

    def __init__(self) -> None:
        self.start_ns: int = time.monotonic_ns()
        self.model: str = ""
        self.served_model: str = ""
        self.served_host: str = ""
        self.backend: str = ""
        self.in_tok: int = 0
        self.out_tok: int = 0
        self.stop_reason: str = ""
        self.error_detail: str = ""


CALLER_MAX_LEN = 120  # a header is caller-controlled text; bound what the ring and the UI hold


def caller_from_headers(headers: Any) -> str:
    """Name the app behind a request: ``X-Client-Id``, else ``User-Agent``, else ``""``.

    Control characters are dropped so a header cannot forge a line in the log.
    """
    for name in ("x-client-id", "user-agent"):
        raw = str(headers.get(name) or "")
        value = "".join(ch for ch in raw if ch.isprintable()).strip()
        if value:
            return value[:CALLER_MAX_LEN]
    return ""


def stamp_ctx_failure(ctx: Any, detail: str) -> None:
    """Record why a call failed on its ring context; the first stamp wins.

    For a stream that broke after its 200 was sent, this is the only sign the
    ring has that the call failed.
    """
    if ctx is not None and not ctx.error_detail:
        ctx.error_detail = detail[:500]


class Observatory:
    """Singleton holder for ring buffers, counters, and SSE subscribers."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._requests: Deque[RequestRecord] = deque(maxlen=REQUEST_RING_MAX)
        self._errors: Deque[RequestRecord] = deque(maxlen=ERROR_RING_MAX)
        self._counters: Dict[str, BackendCounters] = {}
        self._stats: Deque[StatSample] = deque(maxlen=STATS_RING_MAX)
        # The sampler's last full reading (ram, cpu, every GPU) with its monotonic
        # time, so the stats read answers from memory instead of re-running nvidia-smi.
        self._latest_resources: Optional[Tuple[float, Dict[str, Any]]] = None
        self._pubsub: AsyncFanout[RequestRecord] = AsyncFanout(maxsize=200)
        self._started_at = time.time()

    # ----------------------------------------------------------- writes
    def record_request(self, rec: RequestRecord) -> None:
        # A stream can fail after its 200, which only ``error_detail`` shows.
        failed = rec.status >= 400 or bool(rec.error_detail)
        with self._lock:
            self._requests.append(rec)
            if failed:
                self._errors.append(rec)
            # Count against the model that *served*: a role-addressed audio
            # request would otherwise pile every call onto the alias
            # ("audio_transcribe") and hide which backend actually carried the
            # traffic. ``served_model`` is only ever set once a
            # model has really answered, so a request nothing served (a strict
            # rejection, or a chain where every candidate was down) falls back
            # to the requested name and is never charged to a model that never
            # ran.
            key = rec.served_model or rec.model or rec.backend or "unknown"
            c = self._counters.setdefault(key, BackendCounters())
            c.requests += 1
            if failed:
                c.errors += 1
            c.in_tok += rec.in_tok
            c.out_tok += rec.out_tok
            c.latencies_ms.append(rec.latency_ms)
            # Bound the latency vector so memory doesn't grow unbounded;
            # only the most-recent 1000 samples per backend feed p50/p95.
            if len(c.latencies_ms) > 1000:
                c.latencies_ms = c.latencies_ms[-1000:]
        self._pubsub.push(rec)

    def record_stat(self, sample: StatSample) -> None:
        with self._lock:
            self._stats.append(sample)

    def record_resources(self, ram: Dict[str, Any], cpu: Dict[str, Any], gpus: List[Dict[str, Any]]) -> None:
        with self._lock:
            self._latest_resources = (time.monotonic(), {"ram": ram, "cpu": cpu, "gpus": gpus})

    def latest_resources(self, max_age_s: float) -> Optional[Dict[str, Any]]:
        """The sampler's last reading plus its ``age_s``, or None when none is that fresh."""
        with self._lock:
            latest = self._latest_resources
        if latest is None:
            return None
        age_s = time.monotonic() - latest[0]
        if age_s > max_age_s:
            return None
        return {**latest[1], "age_s": round(age_s, 1)}

    # ------------------------------------------------------------ reads
    def recent_requests(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self._lock:
            items = list(self._requests)[-limit:]
        return [_rec_to_dict(r) for r in reversed(items)]

    def recent_errors(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self._lock:
            items = list(self._errors)[-limit:]
        return [_rec_to_dict(r) for r in reversed(items)]

    def overall_p50_ms(self) -> Optional[float]:
        """Median latency over every backend's retained samples since hub
        start (the Hub glance's one latency figure); ``None`` before the
        first request so a caller never shows a made-up zero."""
        with self._lock:
            samples = [v for c in self._counters.values() for v in c.latencies_ms]
        return round(_percentile(samples, 50.0), 1) if samples else None

    def counters_snapshot(self) -> List[Dict[str, Any]]:
        with self._lock:
            rows = []
            for key, c in sorted(self._counters.items()):
                p50 = _percentile(c.latencies_ms, 50.0)
                p95 = _percentile(c.latencies_ms, 95.0)
                rows.append(
                    {
                        "key": key,
                        "requests": c.requests,
                        "errors": c.errors,
                        "p50_ms": round(p50, 1),
                        "p95_ms": round(p95, 1),
                        "in_tok": c.in_tok,
                        "out_tok": c.out_tok,
                    }
                )
            return rows

    def stats_snapshot(self) -> List[Dict[str, Any]]:
        with self._lock:
            items = list(self._stats)
        return [
            {
                "ts": s.ts,
                "ram_percent": s.ram_percent,
                "cpu_percent": s.cpu_percent,
                "gpu0_vram_percent": s.gpu0_vram_percent,
                "gpu0_util_percent": s.gpu0_util_percent,
            }
            for s in items
        ]

    def started_at(self) -> float:
        return self._started_at

    # --------------------------------------------------- SSE fan-out
    def attach_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """Capture the running event loop so non-async callers can fan
        out without grabbing the loop themselves."""
        self._pubsub.attach_loop(loop)

    def subscribe(self) -> "asyncio.Queue[RequestRecord]":
        return self._pubsub.subscribe()

    def unsubscribe(self, q: "asyncio.Queue[RequestRecord]") -> None:
        self._pubsub.unsubscribe(q)


def _percentile(values: List[float], pct: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    k = (len(s) - 1) * (pct / 100.0)
    f = int(k)
    c = min(f + 1, len(s) - 1)
    if f == c:
        return s[int(k)]
    d0 = s[f] * (c - k)
    d1 = s[c] * (k - f)
    return d0 + d1


def _rec_to_dict(r: RequestRecord) -> Dict[str, Any]:
    return {
        "ts": r.ts,
        "path": r.path,
        "model": r.model,
        "served_model": r.served_model,
        "served_host": r.served_host,
        "backend": r.backend,
        "status": r.status,
        "latency_ms": round(r.latency_ms, 1),
        "in_tok": r.in_tok,
        "out_tok": r.out_tok,
        "stop_reason": r.stop_reason,
        "client": r.client,
        "caller": r.caller,
        "error_detail": r.error_detail,
    }


# Module-level singleton — imported by both the hub server (the writer)
# and the admin webapp (the reader).
OBS = Observatory()


# ---------------------------------------------------------------- middleware

from starlette.middleware.base import BaseHTTPMiddleware  # noqa: E402
from starlette.requests import Request  # noqa: E402

OBSERVABLE_PATHS = (
    "/v1/messages",
    "/v1/chat/completions",
    "/v1/audio/transcriptions",
)


class ObservatoryMiddleware(BaseHTTPMiddleware):
    """Stash an :class:`ObservabilityCtx` for routed requests, record on response.

    Only acts on the chat/messages routes — model listing and the admin
    sub-app are noise in the request ring.
    """

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if not any(path.startswith(p) for p in OBSERVABLE_PATHS):
            return await call_next(request)

        ctx = ObservabilityCtx()
        request.state.obs_ctx = ctx
        client = request.client.host if request.client else ""
        caller = caller_from_headers(request.headers)

        # Pull the model name out of the JSON body without consuming the
        # request — starlette caches the bytes on first read.
        try:
            # security-exempt: the framework keeps these bytes for the route, which needs the whole prompt anyway
            body_bytes = await request.body()
            if body_bytes:
                import json
                doc = json.loads(body_bytes)
                if isinstance(doc, dict):
                    ctx.model = str(doc.get("model") or "")
        except Exception:  # noqa: BLE001 — best-effort peek
            pass

        status = 500
        deferred = False

        def record() -> None:
            OBS.record_request(
                RequestRecord(
                    ts=time.time(),
                    path=path,
                    model=ctx.model,
                    served_model=ctx.served_model,
                    served_host=ctx.served_host,
                    backend=ctx.backend,
                    status=status,
                    latency_ms=(time.monotonic_ns() - ctx.start_ns) / 1e6,
                    in_tok=ctx.in_tok,
                    out_tok=ctx.out_tok,
                    stop_reason=ctx.stop_reason,
                    client=client,
                    caller=caller,
                    error_detail=ctx.error_detail,
                )
            )

        try:
            response = await call_next(request)
            status = response.status_code
            if response.headers.get("content-type", "").startswith("text/event-stream"):
                # ``call_next`` returns when a stream starts, not when it ends:
                # recording now would keep its tokens, stop reason, latency and
                # failure out of the ring for good.
                response.body_iterator = _observed_body(response.body_iterator, ctx, record)
                deferred = True
            return response
        except Exception as exc:  # noqa: BLE001 — log + re-raise
            stamp_ctx_failure(ctx, f"{type(exc).__name__}: {exc}")
            raise
        finally:
            if not deferred:
                record()


async def _observed_body(
    body: AsyncIterator[bytes],
    ctx: ObservabilityCtx,
    record: Callable[[], None],
) -> AsyncIterator[bytes]:
    """Relay a stream's chunks, then record it, however the stream ended."""
    try:
        async for chunk in body:
            yield chunk
    except (asyncio.CancelledError, GeneratorExit):
        stamp_ctx_failure(ctx, "client disconnected mid-stream")
        raise
    except Exception as exc:  # noqa: BLE001 — log + re-raise
        stamp_ctx_failure(ctx, f"{type(exc).__name__}: {exc}")
        raise
    finally:
        record()
