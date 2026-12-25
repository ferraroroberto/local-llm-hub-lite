"""Playground tab API — model dropdown + send (proxies in-process to /v1/messages)."""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from src.host_profile import hub_port
from src.http.http_client import client_id_headers, get_async_client
from src.process.model_registry import enabled_models
from src.process.model_registry import resolve as resolve_model
from src.safe_files.safe_body import limited_upload
from src.safe_files.safe_redact import redact

#: The largest recording tried out in the playground.
MAX_AUDIO_BYTES = 200 * 1024 * 1024

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/api/playground/models")
async def playground_models() -> Dict[str, Any]:
    """List every enabled model by what the Play tab can do with it.

    ``models`` holds the chat models. Whisper rows go to
    ``transcribe_models`` instead: they speak only the transcription
    shape, never /v1/messages.
    """
    chat: List[Dict[str, Any]] = []
    transcribe: List[Dict[str, Any]] = []
    for m in enabled_models():
        row = {
            "id": m.id,
            "display_name": m.display_name,
            "backend": m.backend,
            "aliases": list(m.aliases or []),
        }
        (transcribe if m.backend == "whisper" else chat).append(row)
    return {"models": chat, "transcribe_models": transcribe}


@router.post("/api/playground/send")
async def playground_send(
    model: str = Form(...),
    prompt: str = Form(...),
    max_tokens: int = Form(512),
    system: Optional[str] = Form(None),
) -> Dict[str, Any]:
    """Send a single-turn prompt through the hub. Returns text + usage.

    We proxy through the hub's *own* ``/v1/messages`` endpoint over
    loopback so the routing/observability path is identical to a real
    external call — the playground gets recorded in the live request
    ring like any other request, which is exactly what an operator wants
    when sanity-checking a new backend.
    """
    import httpx

    target = resolve_model(model)
    if target is None:
        raise HTTPException(status_code=400, detail=f"unknown model {model!r}")

    content: List[Dict[str, Any]] = [{"type": "text", "text": prompt}]

    payload: Dict[str, Any] = {
        "model": target.display_name,
        "max_tokens": int(max_tokens),
        "messages": [{"role": "user", "content": content}],
    }
    if system:
        payload["system"] = system

    url = f"http://127.0.0.1:{hub_port()}/v1/messages"
    try:
        r = await get_async_client().post(
            url,
            json=payload,
            headers=client_id_headers("playground-send"),
            timeout=120.0,
        )
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"upstream error: {redact(exc)}")
    body: Dict[str, Any] = {}
    try:
        body = r.json()
    except Exception:  # noqa: BLE001
        body = {}
    if not r.is_success:
        # /v1/messages answers errors in the Anthropic envelope;
        # `detail` is kept as a fallback for anything else on this path.
        err = body.get("error") if isinstance(body, dict) else None
        detail = (
            (err.get("message") if isinstance(err, dict) else None)
            or (body.get("detail") if isinstance(body, dict) else None)
            or r.text
            or f"HTTP {r.status_code}"
        )
        raise HTTPException(status_code=r.status_code, detail=str(detail)[:500])

    text = ""
    blocks = body.get("content") if isinstance(body, dict) else None
    if isinstance(blocks, list):
        text = "\n".join(
            (b.get("text") or "") for b in blocks
            if isinstance(b, dict) and b.get("type") == "text"
        )
    return {
        "text": text,
        "stop_reason": body.get("stop_reason"),
        "usage": body.get("usage") or {},
    }


@router.post("/api/playground/transcribe")
async def playground_transcribe(
    file: UploadFile = File(...),
) -> Dict[str, Any]:
    """Transcribe an uploaded audio clip through the hub's own
    ``/v1/audio/transcriptions`` proxy.

    Same loopback-proxy pattern as :func:`playground_send` — the request
    lands in the observability ring like any external call. Returns the
    upstream transcript text plus the model that actually served it (the
    hub's ``X-Hub-Served-Model`` response header, when present).
    """
    import httpx

    raw = await limited_upload(file, MAX_AUDIO_BYTES)
    if not raw:
        raise HTTPException(status_code=400, detail="file is empty")
    files = {
        "file": (
            file.filename or "audio.wav",
            raw,
            file.content_type or "application/octet-stream",
        )
    }
    url = f"http://127.0.0.1:{hub_port()}/v1/audio/transcriptions"
    try:
        # Generous timeout: a lazy/CPU whisper backend may cold-load.
        r = await get_async_client().post(
            url,
            files=files,
            headers=client_id_headers("playground-transcribe"),
            timeout=300.0,
        )
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"upstream error: {redact(exc)}")
    body: Any = {}
    try:
        body = r.json()
    except Exception:  # noqa: BLE001
        body = {}
    if not r.is_success:
        detail = (
            (body.get("detail") if isinstance(body, dict) else None)
            or r.text
            or f"HTTP {r.status_code}"
        )
        raise HTTPException(status_code=r.status_code, detail=str(detail)[:500])
    text = body.get("text") if isinstance(body, dict) else None
    return {
        "text": text or "",
        "served_model": r.headers.get("x-hub-served-model", ""),
    }
