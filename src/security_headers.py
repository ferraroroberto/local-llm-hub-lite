"""Security-header layer: frame, content-sniffing and referrer policy on every HTTP response.

Without these a page of the hub can be framed by another site (clickjacking), a response can
be sniffed into a type it did not declare, and a full URL, query string included, travels in
``Referer`` to whatever a page links to. The layer is pure ASGI, so it adds no buffering to the
SSE streams, and it never overrides a header a route already set.
"""

from __future__ import annotations

from typing import Any, Awaitable, Callable, Dict, Tuple

# Lower-case names, as ASGI carries them. DENY: no page of this app is meant to be framed.
SECURITY_HEADERS: Dict[bytes, bytes] = {
    b"x-frame-options": b"DENY",
    b"x-content-type-options": b"nosniff",
    b"referrer-policy": b"no-referrer",
}

Message = Dict[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]


class SecurityHeadersMiddleware:
    """Adds :data:`SECURITY_HEADERS` to every ``http`` response that does not already carry them."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Dict[str, Any], receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers: list[Tuple[bytes, bytes]] = list(message.get("headers") or [])
                present = {name.lower() for name, _ in headers}
                headers.extend((n, v) for n, v in SECURITY_HEADERS.items() if n not in present)
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_headers)
