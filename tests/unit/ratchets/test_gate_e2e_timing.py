"""The gate leaves the e2e audit a timing source that outlives a worktree.

`.fleet.toml` `[e2e] junit_xml` names the report; the gate writes it on a
full-tier browser run and copies a green one to the primary checkout. The copy
helper (between the `e2e-timing` markers) is run for real in a throwaway repo
with a linked worktree.
"""

from __future__ import annotations

import os
import re
import subprocess
import tomllib
from pathlib import Path

from src.no_window import NO_WINDOW
from tests.unit.ratchets.test_gate_result import (
    REPO_ROOT,
    _gate_text,
    _run,
    windows_only,
)

REPORT = "data/logs/e2e-junit.xml"


def _timing_block() -> str:
    match = re.search(r"# e2e-timing:begin\n(.*?)# e2e-timing:end", _gate_text(), re.DOTALL)
    assert match, "the gate lost its e2e-timing block"
    return match.group(1)


def _git(checkout: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(checkout), *args],
        check=True,
        capture_output=True,
        stdin=subprocess.DEVNULL,
        creationflags=NO_WINDOW,
        timeout=60,
    )


def _publish(checkout: Path) -> None:
    quoted = str(checkout).replace("'", "''")
    script = (
        f"$ErrorActionPreference = 'Stop'\nSet-Location -LiteralPath '{quoted}'\n"
        f"{_timing_block()}\nPublish-E2eJunit $e2eJunit\n"
    )
    run = _run(["-Command", script])
    assert run.returncode == 0, run.stderr
    assert "[WARN]" not in run.stdout, run.stdout


def test_the_declared_report_is_the_one_the_gate_writes_on_a_full_run() -> None:
    declared = tomllib.loads((REPO_ROOT / ".fleet.toml").read_text(encoding="utf-8"))["e2e"]["junit_xml"]
    assert declared == REPORT
    assert f'$e2eJunit = "{REPORT}"' in _timing_block()
    assert 'if ($e2e.Tier -eq "full") { $e2eArgs += "--junitxml=$e2eJunit" }' in _gate_text()


@windows_only
def test_a_worktree_report_reaches_the_primary_checkout(tmp_path: Path, monkeypatch) -> None:
    for name in [n for n in os.environ if n.startswith("GIT_")]:
        monkeypatch.delenv(name)
    monkeypatch.delenv("E2E_JUNIT_PUBLISH", raising=False)
    primary = tmp_path / "primary"
    primary.mkdir()
    _git(primary, "init", "-q")
    # The machine's commit hooks are not under test.
    _git(primary, "config", "core.hooksPath", str(tmp_path / "no-hooks"))
    _git(primary, "config", "user.name", "t")
    _git(primary, "config", "user.email", "t@example.invalid")
    _git(primary, "commit", "-q", "--allow-empty", "-m", "i")
    worktree = tmp_path / "primary-wt-1"
    _git(primary, "worktree", "add", "-q", str(worktree))
    report = worktree / REPORT
    report.parent.mkdir(parents=True)
    report.write_text("<testsuites/>", encoding="utf-8")

    monkeypatch.setenv("E2E_JUNIT_PUBLISH", "0")
    _publish(worktree)
    assert not (primary / REPORT).exists()

    monkeypatch.delenv("E2E_JUNIT_PUBLISH")
    _publish(worktree)
    assert (primary / REPORT).read_text(encoding="utf-8") == "<testsuites/>"
    assert [p.name for p in (primary / REPORT).parent.iterdir()] == ["e2e-junit.xml"]

    _publish(primary)  # the primary's own report is already in place
    assert (primary / REPORT).read_text(encoding="utf-8") == "<testsuites/>"
