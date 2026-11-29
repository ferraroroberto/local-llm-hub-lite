"""The documented hub restart must run the same from Git Bash and PowerShell.

Git Bash rewrites a leading-slash argument into a Windows path and eats unquoted
backslashes, so the documented command may carry neither.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from src import restart_check
from src.host_profile import hub_port

_REPO = Path(__file__).resolve().parents[2]
_COMMAND = "./.venv/Scripts/python.exe -m scripts.restart_hub"


@pytest.mark.parametrize("doc", ["CLAUDE.md", "README.md", "docs/foundry-local.md"])
def test_documented_restart_survives_git_bash(doc: str) -> None:
    text = (_REPO / doc).read_text(encoding="utf-8")
    assert _COMMAND in text
    # The direct form needs --version-path /..., which Git Bash rewrites.
    assert "-m src.restart_check" not in text


def test_restart_hub_supplies_port_and_version_path(monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts import restart_hub

    seen: dict[str, Any] = {}

    def fake_restart(port: int, timeout_s: float, *, version_path: str) -> int:
        seen.update(port=port, timeout_s=timeout_s, version_path=version_path)
        return restart_check.EXIT_FAILED

    monkeypatch.setattr(restart_check, "restart", fake_restart)
    monkeypatch.setattr(restart_check, "_utf8_streams", lambda: None)

    assert restart_hub.main(["--timeout", "5"]) == restart_check.EXIT_FAILED
    assert seen == {"port": hub_port(), "timeout_s": 5.0, "version_path": "/admin/api/version"}
