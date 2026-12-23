"""What the two chat shapes' client-disconnect tests share.

The ``served_app`` and ``lazy_model`` fixtures in ``conftest.py`` set the stage:
a real socket to close, and an on-demand model whose in-flight count shows
whether the request was released.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable, Dict, List

from src.observability.hub_observability import OBS
from src.process import on_demand


def wait_for(predicate: Callable[[], bool], timeout: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return False


def assert_disconnect_released_the_backend(
    upstream_closed: threading.Event, since: float,
) -> None:
    """After the client left: the backend stream is closed, ``lazy_model`` is
    free again and the ring holds the disconnect."""
    assert upstream_closed.wait(timeout=10), "the llama-server stream was left open"
    assert wait_for(lambda: on_demand._IN_FLIGHT["lazy"] == 0)

    def recorded() -> List[Dict[str, Any]]:
        return [r for r in OBS.recent_errors(limit=5)
                if r["model"] == "lazy-model" and r["ts"] >= since]

    assert wait_for(lambda: bool(recorded())), "the disconnect never reached the ring"
    assert recorded()[0]["error_detail"] == "client disconnected mid-stream"
