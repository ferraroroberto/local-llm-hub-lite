"""``GET /admin/api/copilot/usage``: Copilot sessions and requests on this computer.

Read from Copilot's own session files when the Hub tab's card opens, never on a
poll and never over the network (``src/usage/copilot_usage.py``).
"""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter

from src.http.request_pools import HEAVY_READ, run_in_pool
from src.usage import copilot_usage

router = APIRouter()


@router.get("/api/copilot/usage")
async def usage() -> Dict[str, Any]:
    return await run_in_pool(HEAVY_READ, copilot_usage.read_usage)
