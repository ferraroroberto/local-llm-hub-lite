"""Keep one failed loopback connection from failing whichever test hit it.

Every new asyncio loop builds a self-pipe with ``socket.socketpair()``, and
``TestClient`` starts a new loop per request. Windows has no native socketpair:
CPython connects two TCP sockets over loopback, which the OS can refuse for a
moment on a busy PC. The test running then fails on its request, whatever it
asserts, and the half-built loop later warns that it has no ``_ssock``.
"""

from __future__ import annotations

import socket
import time
import warnings
from collections.abc import Callable
from typing import Any

# Enough to ride out a momentary refusal; a PC that cannot make loopback
# connections at all still fails, with the OS error.
ATTEMPTS = 3
DELAY_S = 0.05

SocketPair = tuple[socket.socket, socket.socket]


def retrying_socketpair(real: Callable[..., SocketPair]) -> Callable[..., SocketPair]:
    """``real`` retried on ``OSError``, each failure named in the run's warnings."""

    def socketpair(*args: Any, **kwargs: Any) -> SocketPair:
        for attempt in range(1, ATTEMPTS):
            try:
                return real(*args, **kwargs)
            except OSError as exc:
                warnings.warn(f"socketpair attempt {attempt}/{ATTEMPTS} failed: {exc!r}", RuntimeWarning, stacklevel=2)
                time.sleep(DELAY_S)
        return real(*args, **kwargs)

    return socketpair
