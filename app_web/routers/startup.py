"""Settings › Startup: which models come up with the hub.

  * ``GET   /admin/api/startup`` → one row per model this machine launches,
    ``with_hub`` true for ``startup: eager``.
  * ``PATCH /admin/api/startup`` with ``{"id": ..., "with_hub": bool}`` →
    saves one toggle to ``config/models.local.yaml`` and returns the fresh rows.

The rules and the file live in ``src/process/startup_policy.py``. A saved
change applies the next time the hub starts; it starts and stops nothing now.
"""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from src.process import startup_policy

router = APIRouter()


class StartupChange(BaseModel):
    id: str
    with_hub: bool


@router.get("/api/startup")
async def get_startup() -> Dict[str, Any]:
    return {"models": startup_policy.startup_rows()}


@router.patch("/api/startup")
async def patch_startup(change: StartupChange) -> Dict[str, Any]:
    try:
        rows = startup_policy.set_with_hub(change.id, change.with_hub)
    except startup_policy.UnknownModel as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return {"ok": True, "models": rows}
