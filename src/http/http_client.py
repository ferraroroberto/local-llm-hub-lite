"""Shared, pooled ``httpx`` clients for the hub.

Constructing an ``httpx.Client`` / ``httpx.AsyncClient`` is **expensive** —
each construction builds an SSL context and a fresh connection pool. On the
reference Windows box that measured ~0.26 s *per construction*, independent of
the request itself (a reused client answers a loopback call in ~1 ms).

These module-level singletons are built once and reused for the lifetime of
the process, so each call pays ~1 ms instead. Both are created lazily — the
async one binds whatever event loop is running on first use — and closed on hub
shutdown via :func:`aclose` / :func:`close`.

Per-call timeouts differ widely (a 0.4 s reachability probe vs a 300 s cold
whisper transcription), so the clients carry a single generous default and
callers pass the real timeout via the request's ``timeout=`` argument (httpx
applies it per-request). Do **not** close the shared client inside a request
handler.

These clients are for loopback calls only (the hub and its backends), so they
set ``trust_env=False``: a PC with ``HTTP_PROXY`` and no ``NO_PROXY`` would
otherwise send ``127.0.0.1`` to the proxy and read a healthy model as down.
An outside address needs the proxy, so it must not go through them.
"""

from __future__ import annotations

import threading
from typing import Optional

import httpx

# A keep-alive pool large enough for the hub's concurrent loopback fan-out to
# the local backends; expiry keeps idle sockets from lingering forever.
_LIMITS = httpx.Limits(max_keepalive_connections=32, keepalive_expiry=60.0)
# Generous default — real per-call timeouts are passed on each request.
_DEFAULT_TIMEOUT = 300.0

_async_client: Optional[httpx.AsyncClient] = None
_sync_client: Optional[httpx.Client] = None
# Guards get_sync_client()'s check-then-construct: unlike the async client
# (never awaits between check and assignment, so race-free under asyncio),
# this one is called from real OS threads in a threadpool, where two
# concurrent first-callers could otherwise both construct a client and leak
# the loser's connection pool.
_sync_client_lock = threading.Lock()

# The hub's request log names the sender by this header, so each feature that
# calls a hub says which one it is.
CLIENT_ID_HEADER = "X-Client-Id"
CLIENT_ID_PREFIX = "local-llm-hub-lite"


def client_id_headers(feature: str) -> dict[str, str]:
    """Headers naming this repo's ``feature`` as the sender of a hub request."""
    return {CLIENT_ID_HEADER: f"{CLIENT_ID_PREFIX}/{feature}"}


def get_async_client() -> httpx.AsyncClient:
    """Return the shared async client, building it on first use.

    Race-free under asyncio: there is no ``await`` between the check and the
    assignment, so concurrent first-callers can't both construct one.
    """
    global _async_client
    if _async_client is None or _async_client.is_closed:
        _async_client = httpx.AsyncClient(
            timeout=_DEFAULT_TIMEOUT, limits=_LIMITS, trust_env=False
        )
    return _async_client


def get_sync_client() -> httpx.Client:
    """Return the shared sync client (for upstream helpers run in a threadpool).

    Lock-guarded because callers run on real OS threads, not a single event
    loop — see ``_sync_client_lock`` above.
    """
    global _sync_client
    with _sync_client_lock:
        if _sync_client is None or _sync_client.is_closed:
            _sync_client = httpx.Client(
                timeout=_DEFAULT_TIMEOUT, limits=_LIMITS, trust_env=False
            )
        return _sync_client


async def aclose() -> None:
    """Close the shared async client (hub shutdown)."""
    global _async_client
    if _async_client is not None and not _async_client.is_closed:
        await _async_client.aclose()
    _async_client = None


def close() -> None:
    """Close the shared sync client (hub shutdown)."""
    global _sync_client
    if _sync_client is not None and not _sync_client.is_closed:
        _sync_client.close()
    _sync_client = None
