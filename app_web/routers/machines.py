"""This machine's health verdict, in two shapes, and its load per lane.

``GET /admin/api/machines/health`` — ports in use, commit charge and per-disk
load judged ``ok`` / ``watch`` / ``act`` / ``unknown``, in the same shape as
local-llm-hub's endpoint so a launcher reads either hub alike.

``GET /admin/api/machines/health/detail`` — the same verdict plus Lite's own
rows, for the Hub tab's Health sheet: free space per fixed drive and the
port-exhaustion events of the last hour.

``GET /admin/api/machines/lanes`` — CPU, memory and process count per agent
lane and the machine's CPU split by owner (``src/health/lanes.py``), for
app-launcher-lite's per-lane CPU ring and CPU section.

All three answer from their tick's memory, so they are cheap to poll and never
wait on a probe.
"""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter

from src.health import lanes as lane_load
from src.health import watch as health_watch

router = APIRouter()


@router.get("/api/machines/health")
async def machines_health() -> Dict[str, Any]:
    return health_watch.WATCH.current()


@router.get("/api/machines/health/detail")
async def machines_health_detail() -> Dict[str, Any]:
    return health_watch.WATCH.detail()


@router.get("/api/machines/lanes")
async def machines_lanes() -> Dict[str, Any]:
    return lane_load.WATCH.current()
