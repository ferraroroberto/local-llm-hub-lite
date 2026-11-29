"""Backend process identity, pinned on every platform with a fake process.

Each platform gets the image path, cmdline and failure shape its psutil reports,
injected through ``psutil.Process``, so no real process is read or touched.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Optional

import psutil
import pytest

from src.process import backend_process as bp
from src.process import server_process as sp

PID = 4242

# The path each platform reports for a vendored llama-server.
LLAMA_EXE = {
    "win32": r"\hub\vendor\llama.cpp\llama-server.exe",
    "darwin": "/opt/hub/vendor/llama.cpp/llama-server",
    # Linux marks the image of a binary replaced while it runs (an in-place update).
    "linux": "/opt/hub/vendor/llama.cpp/llama-server (deleted)",
}
# The interpreter each platform reports for a Python worker: macOS framework
# Python re-execs into Python.app, so the image is not the path that was spawned.
WORKER_IMAGE = {
    "win32": r"\Python312\python.exe",
    "darwin": "/Library/Frameworks/Python.framework/Versions/3.12/Resources/Python.app/Contents/MacOS/Python",
    "linux": "/usr/bin/python3.12",
}


@pytest.fixture(autouse=True)
def _clean_states():
    bp._STATES.clear()
    yield
    bp._STATES.clear()


def _model(engine: str = "llama-server") -> SimpleNamespace:
    return SimpleNamespace(id="m", engine=engine, backend="openai", port=8123, url=None, virtual=False)


def _fake_process(
    monkeypatch, exe: Any = "", cmdline: Optional[list] = None, status: str = psutil.STATUS_RUNNING,
) -> None:
    """``psutil.Process`` for one PID; an exception as ``exe`` is raised by the read."""

    def read_exe() -> str:
        if isinstance(exe, BaseException):
            raise exe
        return exe

    process = SimpleNamespace(
        exe=read_exe, cmdline=lambda: cmdline or [], create_time=lambda: 1000.5, status=lambda: status,
    )
    monkeypatch.setattr(psutil, "pid_exists", lambda pid: True)
    monkeypatch.setattr(psutil, "Process", lambda pid: process)


@pytest.mark.parametrize(
    ("platform", "llama", "whisper"),
    [
        ("win32", "llama-server.exe", "whisper-server.exe"),
        ("darwin", "llama-server", "whisper-server"),
        ("linux", "llama-server", "whisper-server"),
    ],
)
def test_the_spawned_binary_is_named_for_the_platform(platform, llama, whisper, monkeypatch):
    monkeypatch.setattr(bp.sys, "platform", platform)

    assert bp.llama_server_binary().name == llama
    assert bp.whisper_server_binary().name == whisper


@pytest.mark.parametrize("platform", ["win32", "darwin", "linux"])
def test_a_listener_is_confirmed_by_the_image_path_the_platform_reports(platform, monkeypatch):
    monkeypatch.setattr(bp.sys, "platform", platform)
    _fake_process(monkeypatch, exe=LLAMA_EXE[platform])
    assert bp.holder_confirmed(_model(), PID) is True

    _fake_process(monkeypatch, exe=WORKER_IMAGE[platform])
    assert bp.holder_confirmed(_model(), PID) is False


@pytest.mark.parametrize(
    ("platform", "unreadable"),
    [
        pytest.param("win32", psutil.AccessDenied(PID), id="windows-protected-process"),
        pytest.param("darwin", psutil.ZombieProcess(PID), id="macos-zombie"),
        pytest.param("linux", "", id="linux-another-users-exe-reads-empty"),
    ],
)
def test_an_unreadable_image_is_unknown_not_a_mismatch(platform, unreadable, monkeypatch):
    monkeypatch.setattr(bp.sys, "platform", platform)
    _fake_process(monkeypatch, exe=unreadable)

    assert bp.holder_confirmed(_model(), PID) is None


@pytest.mark.parametrize("platform", ["win32", "darwin", "linux"])
def test_a_foundry_worker_is_known_by_its_cmdline_not_its_image(platform, monkeypatch):
    monkeypatch.setattr(bp.sys, "platform", platform)
    cmdline = [WORKER_IMAGE[platform], "-m", bp.FOUNDRY_WORKER_MODULE, "m"]
    _fake_process(monkeypatch, exe=WORKER_IMAGE[platform], cmdline=cmdline)

    assert bp.holder_confirmed(_model(bp.ENGINE_FOUNDRY), PID) is True


@pytest.mark.parametrize("platform", ["win32", "darwin", "linux"])
def test_a_listening_backend_is_inherited(platform, monkeypatch):
    monkeypatch.setattr(bp.sys, "platform", platform)
    monkeypatch.setattr(bp, "enabled_models", lambda: [_model()])
    monkeypatch.setattr(sp, "snapshot_listening_pids", lambda *_ports: {8123: [PID]})
    _fake_process(monkeypatch, exe=LLAMA_EXE[platform])

    assert bp.inherit_running_backends() == 1
    assert bp.pid("m") == PID


@pytest.mark.parametrize(
    ("platform", "status"),
    [("darwin", psutil.STATUS_ZOMBIE), ("linux", psutil.STATUS_ZOMBIE), ("linux", psutil.STATUS_DEAD)],
)
def test_a_posix_backend_that_exited_unreaped_is_not_alive(platform, status, monkeypatch):
    monkeypatch.setattr(bp.sys, "platform", platform)
    _fake_process(monkeypatch, status=status)
    state = bp._state_for("m")
    state.inherited_pid, state.inherited_identity = PID, 1000.5

    assert bp.is_running("m") is False
    assert state.inherited_pid is None


@pytest.mark.parametrize(
    ("platform", "spawned", "launcher_env"),
    [
        # A Windows venv python is a launcher: spawn the base so the PID is the listener's.
        pytest.param("win32", "base-python", {"__PYVENV_LAUNCHER__": "venv-python"}, id="windows"),
        pytest.param("darwin", "venv-python", {}, id="macos"),
        pytest.param("linux", "venv-python", {}, id="linux"),
    ],
)
def test_the_worker_interpreter_keeps_the_spawned_pid_on_the_port(platform, spawned, launcher_env, monkeypatch):
    monkeypatch.setattr(bp.sys, "platform", platform)
    monkeypatch.setattr(bp.sys, "executable", "venv-python")
    monkeypatch.setattr(bp.sys, "_base_executable", "base-python", raising=False)
    monkeypatch.setattr(bp.sys, "prefix", "venv")
    monkeypatch.setattr(bp.sys, "base_prefix", "base")

    assert bp._worker_python() == (spawned, launcher_env)
