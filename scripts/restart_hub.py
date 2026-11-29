"""Restart the hub and prove the new build, the same from Git Bash and PowerShell.

    ./.venv/Scripts/python.exe -m scripts.restart_hub

Git Bash rewrites a leading-slash argument into a Windows path, so the version path is set
here and never typed. ``src.restart_check`` does the restart; extra options go to it.
"""

from __future__ import annotations

import sys
from typing import Optional

from src import restart_check
from src.host_profile import hub_port

_VERSION_PATH = "/admin/api/version"


def main(argv: Optional[list[str]] = None) -> int:
    extra = sys.argv[1:] if argv is None else argv
    # Extras must reach the parser: a dropped --help would restart the live hub.
    return restart_check.main(
        ["restart", "--port", str(hub_port()), "--version-path", _VERSION_PATH, *extra]
    )


if __name__ == "__main__":
    sys.exit(main())
