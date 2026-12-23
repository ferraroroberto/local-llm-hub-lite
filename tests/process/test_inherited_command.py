"""A model server this hub did not spawn is checked against its row's launch command.

Fake processes stand in for the servers on every platform: nothing real is
read, started or stopped. States and outcomes are compared as the strings they
travel as.
"""

from __future__ import annotations

import subprocess
from types import SimpleNamespace
from typing import Any

import psutil
import pytest
from fastapi.testclient import TestClient

from src.process import backend_process as bp
from src.process import server_process as sp
from src.process.model_registry import ENGINE_FOUNDRY, Model

PID = 4242
PORT = 8123
PLATFORMS = ["win32", "darwin", "linux"]


def _llama(model_path: str = "models/new.gguf", args: tuple = ("-c", "4096")) -> Model:
    return Model(id="m", display_name="m", backend="openai", engine="llama-server",
                 port=PORT, model_path=model_path, args=list(args))


def _whisper() -> Model:
    return Model(id="w", display_name="w", backend="whisper", engine="whisper-server",
                 port=PORT, model_path="models/w.bin")


def _foundry(runtime_model: str = "asr:2") -> Model:
    return Model(id="f", display_name="f", backend="whisper", engine=ENGINE_FOUNDRY,
                 port=PORT, runtime_model=runtime_model)


def _launched(model: Model, monkeypatch) -> list:
    """The command line a server started for ``model`` runs, as the hub builds it."""
    from pathlib import Path

    from src.foundry import runtime

    monkeypatch.setattr(Path, "exists", lambda self: True)
    monkeypatch.setattr(runtime, "sdk_version", lambda: runtime.SDK_PIN)
    cmd = bp.build_command(model)
    monkeypatch.undo()
    return cmd


def _fake(cmdline: Any, exe: str = "/hub/vendor/llama.cpp/llama-server", pid: int = PID) -> SimpleNamespace:
    """One process as psutil reports it; an exception as ``cmdline`` is raised by the read."""

    def read_cmdline() -> list:
        if isinstance(cmdline, BaseException):
            raise cmdline
        return list(cmdline)

    return SimpleNamespace(pid=pid, exe=lambda: exe, cmdline=read_cmdline,
                           create_time=lambda: 1000.5, status=lambda: psutil.STATUS_RUNNING)


@pytest.fixture(autouse=True)
def _clean_states():
    bp._STATES.clear()
    yield
    bp._STATES.clear()


def _machine(monkeypatch, model: Model, process: SimpleNamespace, listening: Any) -> None:
    """``process`` is the one process running; ``listening`` is the port snapshot."""
    monkeypatch.setattr(bp, "enabled_models", lambda: [model])
    monkeypatch.setattr(sp, "snapshot_listening_pids", lambda *_ports: listening)
    monkeypatch.setattr(psutil, "pid_exists", lambda pid: True)
    monkeypatch.setattr(psutil, "Process", lambda pid: process)
    monkeypatch.setattr(psutil, "process_iter", lambda *a, **kw: iter([process]))


def _state(model: Model) -> Any:
    return bp.serving(model, True, {PORT: [PID]})


# --- a different command line is never the row's ready server -----------------


@pytest.mark.parametrize("platform", PLATFORMS)
@pytest.mark.parametrize(
    "old_row",
    [
        pytest.param(_llama(model_path="models/old.gguf"), id="model-file-replaced"),
        pytest.param(_llama(args=("-c", "65536")), id="args-changed"),
    ],
)
def test_an_inherited_server_started_for_another_row_reads_mismatched(platform, old_row, monkeypatch):
    cmdline = _launched(old_row, monkeypatch)
    monkeypatch.setattr(bp.sys, "platform", platform)
    row = _llama()
    _machine(monkeypatch, row, _fake(cmdline), {PORT: [PID]})

    assert bp.inherit_running_backends() == 1, "it stays the hub's, so Stop works and nothing doubles it"
    got = _state(row)

    assert got.state.value == "mismatched"
    assert (got.ownership, got.pid) == ("ours", PID)
    assert "Stop" in got.reason


@pytest.mark.parametrize("platform", PLATFORMS)
def test_an_inherited_server_running_the_rows_command_reads_ready(platform, monkeypatch):
    row = _llama()
    monkeypatch.setattr(bp.sys, "platform", platform)
    cmdline = _launched(row, monkeypatch)
    monkeypatch.setattr(bp.sys, "platform", platform)
    # The program path is the binary check's business, not the command comparison's.
    cmdline[0] = "/elsewhere/llama-server"
    _machine(monkeypatch, row, _fake(cmdline), {PORT: [PID]})

    bp.inherit_running_backends()

    assert _state(row).state.value == "ready"


@pytest.mark.parametrize("platform", PLATFORMS)
@pytest.mark.parametrize(
    "unreadable",
    [
        pytest.param(psutil.AccessDenied(PID), id="denied"),
        pytest.param([], id="empty"),
    ],
)
def test_an_unreadable_command_line_reads_unknown(platform, unreadable, monkeypatch):
    monkeypatch.setattr(bp.sys, "platform", platform)
    row = _llama()
    _machine(monkeypatch, row, _fake(unreadable), {PORT: [PID]})

    bp.inherit_running_backends()
    got = _state(row)

    assert got.state.value == "unknown"
    assert "command line could not be read" in got.reason


def test_a_row_whose_new_model_file_is_missing_still_reads_mismatched(monkeypatch):
    """A pull can name a file that is not downloaded yet: the old server is still not it."""
    cmdline = _launched(_llama(model_path="models/old.gguf"), monkeypatch)
    row = _llama(model_path="models/not-downloaded.gguf")
    _machine(monkeypatch, row, _fake(cmdline), {PORT: [PID]})

    bp.inherit_running_backends()

    assert _state(row).state.value == "mismatched"


def test_a_foundry_worker_for_another_runtime_model_reads_mismatched(monkeypatch):
    cmdline = _launched(_foundry("asr:1"), monkeypatch)
    row = _foundry("asr:2")
    _machine(monkeypatch, row, _fake(cmdline, exe="/usr/bin/python3"), {PORT: [PID]})

    bp.inherit_running_backends()

    assert _state(row).state.value == "mismatched"


# --- a listener the hub does not own -------------------------------------------


@pytest.mark.parametrize(
    ("running", "state", "outcome"),
    [
        pytest.param("other", "mismatched", "mismatched_listener", id="different"),
        pytest.param("unreadable", "unknown", "unconfirmed_listener", id="unreadable"),
        pytest.param("same", "adopted", "adopted", id="same"),
    ],
)
def test_a_foreign_listener_is_adopted_only_with_the_rows_command(running, state, outcome, monkeypatch):
    row = _llama()
    cmdline = {
        "other": _launched(_llama(model_path="models/old.gguf"), monkeypatch),
        "unreadable": psutil.AccessDenied(PID),
        "same": _launched(row, monkeypatch),
    }[running]
    _machine(monkeypatch, row, _fake(cmdline), {PORT: [PID]})
    monkeypatch.setattr(bp, "is_reachable", lambda m, timeout=1.5: True)
    monkeypatch.setattr(bp, "external_pid", lambda model_id: PID)

    assert _state(row).state.value == state
    assert bp.start(row.id).outcome.value == outcome


def test_audio_health_is_not_ok_on_a_mismatched_server(monkeypatch):
    from src.audio import server_audio_asr as asr
    from src.server import app

    cmdline = _launched(_whisper(), monkeypatch) + ["--threads", "99"]
    row = _whisper()
    _machine(monkeypatch, row, _fake(cmdline, exe="/hub/vendor/whisper.cpp/whisper-server"), {PORT: [PID]})
    bp.inherit_running_backends()
    monkeypatch.setattr(asr, "_local_asr", lambda: row)
    monkeypatch.setattr(bp, "is_reachable", lambda m, timeout=1.5: True)
    monkeypatch.setattr(sp, "snapshot_listening_pids", lambda *_ports: {PORT: [PID]})

    response = TestClient(app).get("/v1/audio/health")

    assert response.status_code == 503
    assert response.json()["status"] == "degraded"
    assert response.json()["backends"][0]["state"] == "mismatched"


# --- a restart during a model load --------------------------------------------


@pytest.mark.parametrize("platform", PLATFORMS)
@pytest.mark.parametrize(
    ("row", "exe"),
    [
        pytest.param(_whisper(), "/hub/vendor/whisper.cpp/whisper-server", id="whisper"),
        pytest.param(_foundry(), "/usr/bin/python3", id="foundry"),
    ],
)
def test_a_server_still_loading_is_inherited_and_not_launched_twice(platform, row, exe, monkeypatch):
    """Neither opens its port until the model is loaded: only its command line shows it."""
    monkeypatch.setattr(bp.sys, "platform", platform)
    cmdline = _launched(row, monkeypatch)
    monkeypatch.setattr(bp.sys, "platform", platform)
    _machine(monkeypatch, row, _fake(cmdline, exe=exe), {})
    monkeypatch.setattr(bp, "is_reachable", lambda m, timeout=1.5: False)
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: pytest.fail("a second server was launched"))

    assert bp.inherit_running_backends() == 1
    assert bp.start(row.id).outcome.value == "already_running"
    assert bp.serving(row, False, {}).state.value == "loading"


def test_a_loading_server_is_found_when_the_port_scan_fails(monkeypatch):
    row = _whisper()
    cmdline = _launched(row, monkeypatch)
    failed = sp.ListeningSnapshot()
    failed.known = False
    _machine(monkeypatch, row, _fake(cmdline, exe="/hub/vendor/whisper.cpp/whisper-server"), failed)

    assert bp.inherit_running_backends() == 1


@pytest.mark.parametrize(
    ("cmdline", "exe"),
    [
        pytest.param(["whisper-server", "--port", "9999"], "/x/whisper-server", id="another-port"),
        pytest.param(["whisper-server", "--port"], "/x/whisper-server", id="no-port-value"),
        pytest.param(["python", "tool.py", "--port", str(PORT)], "/usr/bin/python3", id="another-program"),
        pytest.param(psutil.AccessDenied(PID), "/x/whisper-server", id="unreadable"),
    ],
)
def test_a_process_not_launched_for_the_rows_port_is_left_alone(cmdline, exe, monkeypatch):
    row = _whisper()
    _machine(monkeypatch, row, _fake(cmdline, exe=exe), {})

    assert bp.inherit_running_backends() == 0
    assert bp.is_running(row.id) is False
