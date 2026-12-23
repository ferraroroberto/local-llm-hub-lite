"""Remote-control security contract: this app's redirect, replay and ticket behaviour.

The hub serves no webhook route and no WebSocket route, so only the redirect control has a
surface to drive; replay and ticket carry a reasoned exemption below. Contract:
docs/ratchets/safety/security-ratchet.md ("Safe remote control"); the checks: fleet_ratchets.security_contract.
"""

from __future__ import annotations

from fleet_ratchets.security_contract import assert_redirect_to_metadata_refused


def test_a_redirect_to_the_metadata_address_is_refused() -> None:
    from src.safe_outbound import OutboundRefused, fetch

    # The hub fetches no caller-named URL today; `safe_outbound.fetch` is the one outbound path a
    # URL a request or setting names must take, so the contract drives it with loopback allowed
    # for the first hop only.
    assert_redirect_to_metadata_refused(lambda url: fetch(url, allow_loopback=True), refused=OutboundRefused)


# security-contract-exempt: replay: the hub accepts no webhook; every route is a model request or an admin call, and no signed delivery reaches it, so there is no delivery to replay
# security-contract-exempt: ticket: the hub has no WebSocket route (src/http/auth_middleware.py); every live stream is SSE over plain HTTP behind the same auth middleware, so no ticket is minted or redeemed
