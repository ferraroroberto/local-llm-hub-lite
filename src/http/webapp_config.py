"""Webapp-specific configuration loader for the /admin sub-app.

Stored separately from ``config/models.yaml`` because these settings are
authored from the web UI ("Save settings" button) and persist across runs.
The tray also reads this file so all surfaces share one source of truth.

Holds:
  * auth token (bearer) and optional password gate
  * tailnet allowlist (extra IPs/CIDRs beyond loopback that bypass
    bearer-token enforcement)
  * CORS allowed origins (extra browser origins beyond loopback that may
    read a hub response from page JavaScript)
  * Telegram credentials for the wrong-password alert
"""

from __future__ import annotations

import json
import logging
import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional
from urllib.parse import urlencode, urlparse, urlunparse

from src.process.runtime_files import checked_write_path

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "webapp_config.json"
SAMPLE_CONFIG_PATH = PROJECT_ROOT / "config" / "webapp_config.sample.json"


@dataclass
class WebappConfig:
    """User-authored, persisted webapp settings."""

    # Bearer token every non-local caller must present (see
    # src/http/auth_middleware.py for what counts as local). Empty string admits
    # local and ``extra_allowlist`` callers only.
    auth_token: str = ""
    # Optional password gate that hands the bearer token back to the
    # browser when the user types it correctly. Lets a fresh device
    # bootstrap without copy-pasting a tokenised URL.
    auth_password: str = ""
    # Extra IPs / CIDRs allowed to bypass the bearer-token gate on top
    # of loopback. Empty by default — keep auth strict.
    extra_allowlist: list = field(default_factory=list)
    # Extra browser origins allowed to call the hub from page JavaScript,
    # on top of loopback (which is always allowed — see src/http/cors_policy.py).
    # Exact origins only, e.g. "https://llm.example.com"; a "*" entry is
    # dropped with a warning rather than honoured. Read once at startup,
    # so a change here needs a hub restart — unlike ``auth_token``.
    cors_allow_origins: list = field(default_factory=list)
    # Telegram bot token and chat id for the owner alert sent when a client
    # keeps guessing wrong passwords. Either empty (the default) sends nothing.
    telegram_bot_token: str = ""
    telegram_alert_chat_id: str = ""


def load_webapp_config(path: Optional[Path] = None) -> WebappConfig:
    """Load the webapp config, falling back to defaults if missing."""
    target = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    if not target.exists():
        logger.info(
            f"📂 webapp_config not found at {target}, using defaults "
            f"(file will be created when settings change)"
        )
        return WebappConfig()

    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning(
            f"⚠️  Could not read {target} ({exc}); falling back to defaults"
        )
        return WebappConfig()

    cfg = WebappConfig(
        auth_token=str(raw.get("auth_token", "")),
        auth_password=str(raw.get("auth_password", "")),
        extra_allowlist=list(raw.get("extra_allowlist") or []),
        cors_allow_origins=list(raw.get("cors_allow_origins") or []),
        telegram_bot_token=str(raw.get("telegram_bot_token", "")),
        telegram_alert_chat_id=str(raw.get("telegram_alert_chat_id", "")),
    )
    return cfg


# (stat key, token) of the last read. One slot is enough: there is one config
# file, and every caller on the hub and the /admin sub-app shares it.
_token_cache: tuple[object, str] = (None, "")


def current_auth_token() -> str:
    """The bearer token both the hub and the /admin sub-app enforce.

    Re-read only when ``config/webapp_config.json`` changes (mtime/size) or
    appears, so a rotation on disk takes effect on the next request without a
    restart, while a steady state costs one ``stat``. A missing or unreadable
    file is logged when it is first seen, not on every request.
    """
    global _token_cache
    target = DEFAULT_CONFIG_PATH
    try:
        st = target.stat()
        key: object = (target, st.st_mtime_ns, st.st_size)
    except OSError:
        key = (target, None, None)
    cached_key, token = _token_cache
    if key == cached_key:
        return token
    try:
        token = load_webapp_config(target).auth_token or ""
    except Exception as exc:  # noqa: BLE001 - a bad file means "no token", never a 500
        logger.warning(f"⚠️  Could not resolve auth_token from {target}: {exc}")
        token = ""
    _token_cache = (key, token)
    return token


def reset_auth_token_cache() -> None:
    """Forget the cached token so the next call re-reads the config file."""
    global _token_cache
    _token_cache = (None, "")


def save_webapp_config(cfg: WebappConfig, path: Optional[Path] = None) -> Path:
    """Atomically write the config back to disk."""
    target = checked_write_path(path if path is not None else DEFAULT_CONFIG_PATH)
    target.parent.mkdir(parents=True, exist_ok=True)

    payload = {
        "auth_token": cfg.auth_token,
        "auth_password": cfg.auth_password,
        "extra_allowlist": cfg.extra_allowlist,
        "cors_allow_origins": cfg.cors_allow_origins,
        "telegram_bot_token": cfg.telegram_bot_token,
        "telegram_alert_chat_id": cfg.telegram_alert_chat_id,
    }

    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(tmp, target)
    logger.info(f"💾 Saved webapp_config to {target}")
    return target


def ensure_auth_token(cfg: Optional[WebappConfig] = None) -> WebappConfig:
    """Mint a random bearer token if the config has none. Returns the
    (possibly updated) config. Called by the tray on boot so the user
    never has an unprotected non-loopback hub by accident.
    """
    cfg = cfg if cfg is not None else load_webapp_config()
    if cfg.auth_token:
        return cfg
    cfg.auth_token = secrets.token_urlsafe(32)
    save_webapp_config(cfg)
    logger.info("🔐 Generated a fresh bearer token for the admin webapp")
    return cfg


def store_auth_token(token: str) -> None:
    """Persist ``token`` as the bearer token; :func:`current_auth_token` reads it on the next request."""
    cfg = load_webapp_config()
    cfg.auth_token = token
    save_webapp_config(cfg)


def append_auth_token(url: str, token: Optional[str]) -> str:
    """Return ``url`` with ``#token=<token>`` appended when ``token`` is set.

    The token rides in the fragment, which a browser never sends to a server,
    a log or a Referer header; the admin page reads it and strips it from the
    address bar on first load.
    """
    if not token:
        return url
    parsed = urlparse(url)
    extra = urlencode({"token": token})
    fragment = f"{parsed.fragment}&{extra}" if parsed.fragment else extra
    return urlunparse(parsed._replace(fragment=fragment))
