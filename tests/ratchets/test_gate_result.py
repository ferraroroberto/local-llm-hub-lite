"""The pre-ship gate ends every run with a `GATE-RESULT: PASS|FAIL` stdout line.

A pipeline reports its last command's status, so `verify-before-ship.ps1 | tail`
hands the caller `tail`'s 0 and a red gate reads green. The verdict line is the
part a pipe cannot rewrite. The helper block in the gate (between the
`gate-verdict` markers) is run for real, over a captured stdout (the same
anonymous pipe `|` creates), for a pass, a failed stage and an early terminating
error; the real script is run for the paths that need no stage to execute.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from src.no_window import NO_WINDOW

REPO_ROOT = Path(__file__).resolve().parents[2]
GATE = REPO_ROOT / "scripts" / "verify-before-ship.ps1"

_skip_off_windows = pytest.mark.skipif(sys.platform != "win32", reason="the gate is a Windows PowerShell script")


def windows_only(test):
    """Mark a test that runs the gate's PowerShell: the nightly excludes it, other platforms skip it."""
    return pytest.mark.windows_only(_skip_off_windows(test))


def _powershell() -> str:
    system_root = os.environ.get("SystemRoot", "")
    return str(Path(system_root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe")


def _gate_text() -> str:
    return GATE.read_text(encoding="utf-8").replace("\r\n", "\n")


def _verdict_block() -> str:
    match = re.search(r"# gate-verdict:begin\n(.*?)# gate-verdict:end", _gate_text(), re.DOTALL)
    assert match, "the gate lost its gate-verdict block"
    return match.group(1)


def _run(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [_powershell(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdin=subprocess.DEVNULL,
        creationflags=NO_WINDOW,
        timeout=120,
    )


def _run_scenario(scenario: str) -> subprocess.CompletedProcess[str]:
    script = f'$ErrorActionPreference = "Stop"\n{_verdict_block()}\n{scenario}\n'
    return _run(["-Command", script])


def _last_line(run: subprocess.CompletedProcess[str]) -> str:
    lines = [line.rstrip() for line in run.stdout.splitlines() if line.strip()]
    assert lines, f"nothing on stdout; stderr={run.stderr!r}"
    return lines[-1]


@windows_only
def test_pass_ends_with_pass_and_exits_zero() -> None:
    run = _run_scenario('Step "ok" { cmd /c exit 0 }\nComplete-Gate 0')
    assert run.returncode == 0, run.stdout
    assert _last_line(run) == "GATE-RESULT: PASS"


@windows_only
def test_failed_stage_ends_with_fail_and_keeps_the_stage_exit_code() -> None:
    run = _run_scenario('Step "bad" { cmd /c exit 7 }\nComplete-Gate 0')
    assert run.returncode == 7, run.stdout
    assert _last_line(run) == "GATE-RESULT: FAIL"
    assert "bad failed (exit 7)" in run.stdout


@windows_only
def test_early_terminating_error_reports_on_stdout_then_fails() -> None:
    run = _run_scenario('throw "boom before any stage"')
    assert run.returncode == 1, run.stdout
    assert _last_line(run) == "GATE-RESULT: FAIL"
    assert "boom before any stage" in run.stdout, "the error must reach stdout, not only stderr"


def _skip_if_policy_refused(run: subprocess.CompletedProcess[str]) -> None:
    """Skip when PowerShell refused to load the script file, so none of it ran.

    A policy set by Group Policy (``AllSigned``) outranks ``-ExecutionPolicy
    Bypass`` and refuses the unsigned temporary copy. The error id and the help
    topic are the same in every display language; stderr is word-wrapped.
    """
    stderr = "".join(run.stderr.splitlines())
    refused = re.search(r"FullyQualifiedErrorId\s*:\s*UnauthorizedAccess", stderr)
    if run.returncode != 0 and not run.stdout.strip() and refused and "about_Execution_Policies" in stderr:
        pytest.skip("not run: the PowerShell execution policy refuses this unsigned temporary copy of the gate")


def _run_copy(gate: Path) -> subprocess.CompletedProcess[str]:
    run = _run(["-File", str(gate)])
    _skip_if_policy_refused(run)
    return run


def _gate_copy(root: Path) -> Path:
    scripts = root / "scripts"
    scripts.mkdir()
    shutil.copy2(GATE, scripts / GATE.name)
    return scripts / GATE.name


@windows_only
def test_missing_venv_ends_with_fail_and_exits_one(tmp_path: Path) -> None:
    run = _run_copy(_gate_copy(tmp_path))
    assert run.returncode == 1, run.stdout
    assert _last_line(run) == "GATE-RESULT: FAIL"
    assert ".venv" in run.stdout


@windows_only
def test_unrunnable_interpreter_is_reported_as_fail_not_a_silent_run(tmp_path: Path) -> None:
    """A terminating error in the real script: the interpreter path exists but is not an executable."""
    gate = _gate_copy(tmp_path)
    interpreter = tmp_path / ".venv" / "Scripts" / "python.exe"
    interpreter.parent.mkdir(parents=True)
    interpreter.write_text("not an executable", encoding="utf-8")
    run = _run_copy(gate)
    assert run.returncode == 1, run.stdout
    assert _last_line(run) == "GATE-RESULT: FAIL"


# stderr as Windows PowerShell writes it for an unsigned script under AllSigned.
_REFUSAL = """File x.ps1 cannot be loaded. The
file x.ps1 is not digitally signed. For more information, see about_Execution_Policies at
https:/go.microsoft.com/fwlink/?LinkID=135170.
    + CategoryInfo          : SecurityError: (:) [], ParentContainsErrorRecordException
    + FullyQualifiedErrorId : UnauthorizedAccess
"""


def test_only_a_policy_refusal_skips_a_gate_copy() -> None:
    """A copy that ran and failed, or failed some other way, must still be judged."""
    with pytest.raises(pytest.skip.Exception, match="execution policy"):
        _skip_if_policy_refused(subprocess.CompletedProcess([], 1, "", _REFUSAL))
    for ran in (
        subprocess.CompletedProcess([], 1, "GATE-RESULT: FAIL", _REFUSAL),
        subprocess.CompletedProcess([], 1, "", "ParserError: unexpected token"),
        subprocess.CompletedProcess([], 1, "", "FullyQualifiedErrorId : UnauthorizedAccess"),
    ):
        _skip_if_policy_refused(ran)


def test_every_exit_goes_through_the_verdict() -> None:
    """A new `exit` that skips `Complete-Gate` would end a run with no verdict."""
    text = _gate_text()
    outside = text.replace(_verdict_block(), "")
    exits = re.findall(r"^\s*exit\s+\S+", outside, re.MULTILINE)
    # -RouteOnly prints the routing decision and runs no stage, so it makes no pass/fail claim.
    assert [e.strip() for e in exits] == ["exit 0"], "exit through Complete-Gate, not directly"
    assert text.rstrip().endswith("Complete-Gate 0"), "the pass path must end on its verdict"
