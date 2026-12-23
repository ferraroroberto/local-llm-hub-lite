"""Models tab API — per-backend tile state + start/stop/force-stop/ping."""

from __future__ import annotations

import asyncio
import io
import logging
import time
import wave
from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

from src.http.http_client import get_async_client
from src.http.request_pools import HEAVY_READ, HOT_POLL, run_in_pool
from src.process import backend_process as bp
from src.process import on_demand
from src.process.hot_snapshot import HotSnapshot
from src.process.model_registry import (
    Model,
    enabled_models,
    is_launchable,
    is_spawnable,
)
from src.process.model_registry import (
    resolve as resolve_model,
)
from src.process.outcomes import Result
from src.process.server_process import (
    OWNERSHIP_NONE,
    snapshot_is_known,
    snapshot_listening_pids,
)
from src.process.serving_state import LOAD_DEADLINE_S

logger = logging.getLogger(__name__)
router = APIRouter()

# Per-backend readiness-probe timeout for the tile list. Short on purpose: a
# live local llama/whisper-server answers its health endpoint in milliseconds,
# and a wedged one must not stall the whole list (probes run concurrently, so
# the worst case is one timeout, not one per backend).
_READINESS_PROBE_TIMEOUT_S = 0.4
# A whisper ping sends a silent clip through the hub; a lazy/CPU whisper
# backend may cold-load first, so the budget is generous.
_WHISPER_PING_TIMEOUT_S = 60.0
# A chat ping goes through /v1/messages, which on an on-demand row waits for
# the backend's cold load (up to the serving state's load budget) before it
# generates its one token, so the ping covers that load plus a margin.
_CHAT_PING_TIMEOUT_S = LOAD_DEADLINE_S + 20.0


def _add_startup_fields(row: Dict[str, Any], m: Model) -> None:
    """Annotate a tile row with its declared startup policy — the registry
    fields the SPA's eager / on-demand badge renders.
    """
    row["startup"] = m.startup
    row["idle_unload_minutes"] = m.idle_unload_minutes
    row["est_vram_mb"] = m.est_vram_mb


def _lifecycle_response(result: Result) -> JSONResponse:
    """Shape a start/stop ``Result``: 200 on success, 409 otherwise.

    ``outcome`` is the declared value clients branch on; ``detail`` is the
    message derived from it, for display only.
    """
    return JSONResponse(
        status_code=200 if result.ok else 409,
        content={"ok": result.ok, "detail": result.message, "outcome": result.outcome.value},
    )


def _require_model(model_id: str) -> Model:
    """Resolve ``model_id`` via ``bp.resolve_model_by_id`` or raise 404."""
    target = bp.resolve_model_by_id(model_id)
    if target is None:
        raise HTTPException(status_code=404, detail=f"model {model_id!r} not enabled")
    return target


async def _build_tiles() -> Dict[str, Any]:
    """Per-tile state for every enabled model — all rows are local; every
    model operates purely on this host's ``backend_process``.

    Two pieces are expensive: probing reachability over HTTP per backend
    (each costs up to ``_READINESS_PROBE_TIMEOUT_S``) and resolving port → PID via netstat (one
    shell-out per call). We fan the HTTP probes out concurrently, and
    do a single netstat snapshot up front instead of one per backend —
    O(N) → O(1) subprocesses, O(N) → one probe timeout of wall time when
    all backends are alive.

    A controllable row's ``state`` / ``reason`` come from
    ``backend_process.serving``; ``ownership``, ``pid`` and ``reachable``
    are kept for older clients and read off the same observation.
    """
    local_models = list(enabled_models())

    # One scan answers every port — use it both for ownership *and* as a
    # cheap reachability gate so we never fire an HTTP probe at a port that
    # isn't bound.
    listening = await run_in_pool(
        HOT_POLL, snapshot_listening_pids, [m.port for m in local_models if m.port]
    )
    listening_known = snapshot_is_known(listening)

    async def _probe_reach(m: Model) -> Optional[bool]:
        if not m.port:
            return False
        if listening_known and m.port not in listening:
            # Port isn't bound → definitely not reachable; skip the
            # per-dead-backend HTTP probe. With an unknown
            # snapshot nothing is known to be unbound, so probe anyway.
            return False
        try:
            return await run_in_pool(HOT_POLL, bp.is_reachable, m, _READINESS_PROBE_TIMEOUT_S)
        except Exception as exc:  # noqa: BLE001 — an unrun probe is unknown, not "down"
            logger.warning("⚠️ readiness probe for %s could not be run: %s", m.id, exc)
            return None

    reach_results = await asyncio.gather(*(_probe_reach(m) for m in local_models))

    rows: List[Dict[str, Any]] = []
    for m, reachable in zip(local_models, reach_results):
        # Virtual aliases share an existing backend's port and own no process,
        # so they're reachable but never independently start/stop-able.
        controllable = is_launchable(m)
        own = OWNERSHIP_NONE
        pid: Any = None
        verdict = None
        if controllable:
            verdict = bp.serving(m, reachable, listening if listening_known else None)
            own, pid = verdict.ownership, verdict.pid
        row: Dict[str, Any] = {
            "id": m.id,
            "display_name": m.display_name,
            "backend": m.backend,
            "engine": m.engine,
            "runtime_model": m.runtime_model,
            "port": m.port,
            "url": m.url,
            "aliases": list(m.aliases or []),
            "controllable": controllable,
            "ownership": own,
            "pid": pid,
            "reachable": bool(reachable),
            "model_path": m.model_path,
        }
        if verdict is not None:
            row["state"] = verdict.state.value
            row["reason"] = verdict.reason
        _add_startup_fields(row, m)
        rows.append(row)

    return {"models": rows}


# The tab polls every 5 s: each poll past 1 s starts a background rebuild, so the
# tile list trails reality by at most one poll; past 15 s nobody was watching and
# the read rebuilds inline rather than show an old answer as current.
_TILES = HotSnapshot(_build_tiles, refresh_after_s=1.0, stale_after_s=15.0)


@router.get("/api/models")
async def list_models_for_admin() -> Dict[str, Any]:
    """The tile list from memory (:mod:`src.process.hot_snapshot`), with its age in ``age_s``."""
    body, age = await _TILES.read()
    return {**body, "age_s": round(age, 3)}


@router.post("/api/models/{model_id}/start")
async def model_start(model_id: str) -> JSONResponse:
    target = _require_model(model_id)
    if target.virtual:
        raise HTTPException(
            status_code=400,
            detail=f"model {model_id!r} is a virtual alias of another backend — nothing to start",
        )
    if not is_spawnable(target):
        raise HTTPException(
            status_code=400,
            detail=f"backend {target.backend!r} has no managed process",
        )
    on_demand.arm_idle_clock(model_id)
    # A refusal (``already_running`` included) is a 409 carrying its outcome.
    result = bp.start(model_id)
    _TILES.mark_dirty()
    return _lifecycle_response(result)


@router.post("/api/models/{model_id}/stop")
async def model_stop(model_id: str) -> JSONResponse:
    _require_model(model_id)
    result = bp.stop(model_id)
    _TILES.mark_dirty()
    return _lifecycle_response(result)


@router.post("/api/models/{model_id}/force-stop")
async def model_force_stop(model_id: str) -> Dict[str, Any]:
    """Force-kill whatever process holds this model's port.

    Use when the hub doesn't own the process — e.g. a stale backend
    from a previous tray session, or a llama-server someone started
    by hand. taskkill on Windows, SIGKILL on POSIX. The hub doesn't
    know what's listening — that's the whole point — so the caller
    is implicitly saying "I take responsibility for this PID".
    """
    _require_model(model_id)
    ok, msg = bp.force_stop_external(model_id)
    _TILES.mark_dirty()
    if not ok:
        raise HTTPException(status_code=409, detail=msg)
    return {"ok": True, "detail": msg}


@router.get("/api/models/{model_id}/log")
async def model_log(model_id: str, limit: int = 400) -> Dict[str, Any]:
    """Tail of a managed backend's log file (``data/logs/backend-<id>.log``).

    Readable for a backend the hub spawned *and* one it inherited across a
    restart — the child owns the log fd. Empty ``lines`` (200) when the
    backend has never started; 404 only for an unknown model.
    """
    target = _require_model(model_id)
    if not is_spawnable(target):
        raise HTTPException(
            status_code=400,
            detail=f"backend {target.backend!r} has no managed process",
        )
    limit = max(1, min(limit, bp.LOG_TAIL_LINES * 10))
    lines = await run_in_pool(HEAVY_READ, bp.log_lines, model_id, limit)
    return {
        "id": model_id,
        "lines": lines,
        "path": f"data/logs/backend-{model_id}.log",
    }


def _silent_wav(seconds: float = 0.5, rate: int = 16000) -> bytes:
    """A tiny mono 16-bit PCM WAV of silence, built in memory.

    Just enough for whisper-server to decode and return a (blank)
    transcription — proves the backend can actually run inference, not
    merely that its port is open.
    """
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x00" * int(rate * seconds))
    return buf.getvalue()


async def _probe(url: str, *, timeout: float, **kwargs: Any) -> tuple[Any, float, Optional[str]]:
    """POST ``url`` through the shared pooled client, timing the round trip.

    Both ``model_ping`` arms (whisper/chat) only differ in URL, payload
    shape, and timeout — this is that shared probe. Goes through
    ``get_async_client()`` rather than constructing a fresh ``httpx.AsyncClient``
    per call, which is exactly what that shared client exists to avoid
    (~0.26s per construction vs ~1ms reused).

    On success returns ``(response, latency_ms, None)``; on ``httpx.HTTPError``
    returns ``(None, latency_ms, str(exc))`` — callers shape the two cases into
    the identical ``{"ok": False, "status": 0, ...}`` payload themselves.
    """
    client = get_async_client()
    t0 = time.monotonic_ns()
    try:
        r = await client.post(url, timeout=timeout, **kwargs)
    except httpx.HTTPError as exc:
        return None, (time.monotonic_ns() - t0) / 1e6, str(exc)
    return r, (time.monotonic_ns() - t0) / 1e6, None


def _ping_result(r: Any, latency_ms: float) -> Dict[str, Any]:
    """Shape a backend probe response into the tile's ping payload."""
    body: Dict[str, Any] = {}
    try:
        body = r.json()
    except Exception:  # noqa: BLE001
        body = {"raw": r.text[:300]}
    usage = body.get("usage") if isinstance(body, dict) else None
    return {
        "ok": r.is_success,
        "status": r.status_code,
        "latency_ms": round(latency_ms, 1),
        "usage": usage or {},
        "error": "" if r.is_success else (body.get("detail") if isinstance(body, dict) else str(r.status_code)),
    }


@router.post("/api/models/{model_id}/ping")
async def model_ping(model_id: str) -> Dict[str, Any]:
    """Probe the backend through the hub and report latency.

    Confirms the backend actually answers, not just that the port is open.
    The probe is protocol-aware: chat/ASR backends speak different APIs, so
    a chat ping at a whisper row would always 400. Whisper rows get a real
    audio transcription probe instead; everything else gets a 1-token chat
    probe.
    """
    target = bp.resolve_model_by_id(model_id)
    if target is None:
        # bp.resolve_model_by_id only matches the registry id; fall back to
        # the broader lookup (id, display_name, or alias) so pinging by an
        # alias like "agentic_light" still resolves.
        target = resolve_model(model_id)
    if target is None:
        raise HTTPException(status_code=404, detail=f"unknown model {model_id!r}")

    from src.host_profile import hub_port

    port = hub_port()
    if target.backend == "whisper":
        # Whisper speaks the OpenAI audio API, not chat — send a tiny silent
        # clip to the hub's transcription proxy (model=display_name routes it
        # to this exact backend and keeps the hit in the observability ring).
        url = f"http://127.0.0.1:{port}/v1/audio/transcriptions"
        files = {"file": ("ping.wav", _silent_wav(), "audio/wav")}
        data = {"model": target.display_name}
        r, latency_ms, error = await _probe(
            url, timeout=_WHISPER_PING_TIMEOUT_S, files=files, data=data
        )
        if error is not None:
            return {"ok": False, "status": 0, "latency_ms": latency_ms, "error": error}
        return _ping_result(r, latency_ms)

    url = f"http://127.0.0.1:{port}/v1/messages"
    payload = {
        "model": target.display_name,
        "max_tokens": 1,
        "messages": [{"role": "user", "content": "ping"}],
    }
    r, latency_ms, error = await _probe(url, timeout=_CHAT_PING_TIMEOUT_S, json=payload)
    if error is not None:
        return {"ok": False, "status": 0, "latency_ms": latency_ms, "error": error}
    return _ping_result(r, latency_ms)
