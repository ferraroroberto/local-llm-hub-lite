"""This machine's health verdict, in two shapes.

``GET /admin/api/machines/health`` — ports in use, commit charge and per-disk
load judged ``ok`` / ``watch`` / ``act`` / ``unknown``, in the same shape as
local-llm-hub's endpoint so a launcher reads either hub alike.

``GET /admin/api/machines/health/detail`` — the same verdict plus Lite's own
rows, for the Hub tab's Health sheet: free space per fixed drive and the
port-exhaustion events of the last hour.

Both answer from the health tick's memory (``src/health/watch.py``), so they
are cheap to poll and never wait on a probe.
"""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter

from src.health import watch as health_watch

router = APIRouter()


@router.get("/api/machines/health")
async def machines_health() -> Dict[str, Any]:
    return health_watch.WATCH.current()


@router.get("/api/machines/health/detail")
async def machines_health_detail() -> Dict[str, Any]:
    return health_watch.WATCH.detail()
