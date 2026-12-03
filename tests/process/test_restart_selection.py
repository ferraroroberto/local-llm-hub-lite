"""A restart stops the tray and the hub, and leaves the model servers running.

The live check runs the real ``scripts/tray_lifecycle.ps1`` the way ``tray.bat`` does, against a
throwaway tree: a unique tray match and a temp ``-VenvDir``, so no real tray can be selected.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import textwrap
import time
import uuid
from pathlib import Path
from typing import Optional

import psutil
import pytest

from src.no_window import NO_WINDOW
from src.process import backend_process as bp

_REPO = Path(__file__).resolve().parents[2]


def _spare_match() -> Optional[str]:
    """The pattern ``tray.bat`` hands the helper, ``None`` when it declares none."""
    found = re.search(r'^set "SPARE_MATCH=(.+)"\s*$', (_REPO / "tray.bat").read_text(encoding="utf-8"), re.M)
    return found.group(1) if found else None


@pytest.mark.parametrize(
    "argv",
    [
        [str(bp.llama_server_binary()), "-m", "model.gguf", "--port", "1"],
        [str(bp.whisper_server_binary()), "--port", "1"],
        [r"C:\a folder\vendor\llama.cpp\llama-server.exe", "-m", "model.gguf"],
        [r"C:\Python\python.exe", "-m", bp.FOUNDRY_WORKER_MODULE, "some_row"],
    ],
)
def test_restart_spares_every_backend_command(argv: list[str]) -> None:
    pattern = _spare_match()
    assert pattern, "tray.bat declares no SPARE_MATCH"
    assert re.search(pattern, subprocess.list2cmdline(argv), re.I)


@pytest.mark.parametrize(
    "command",
    [
        r"<root>\.venv\Scripts\pythonw.exe -m tray",
        r"<root>\.venv\Scripts\pythonw.exe -m src.server",
        r"<root>\.venv\Scripts\python.exe -m scripts.install_llama_cpp",
        r"<root>\.venv\Scripts\python.exe tool.py <root>\vendor\llama.cpp\llama-server.exe",
    ],
)
def test_restart_does_not_spare_the_hub_or_its_helpers(command: str) -> None:
    pattern = _spare_match()
    assert pattern, "tray.bat declares no SPARE_MATCH"
    assert not re.search(pattern, command, re.I)


# tray -> hub -> {a native model server, a foundry worker, an ordinary helper}
_TREE = """
import json, subprocess, sys, time
from pathlib import Path

here = Path(__file__).parent
flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
quiet = dict(stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)
if sys.argv[1] != "hub":
    subprocess.Popen([sys.executable, __file__, "hub"], **quiet)
else:
    nap = [sys._base_executable, "-c", "import time; time.sleep(120)"]
    pids = {
        "server": subprocess.Popen([str(here / "llama-server.exe"), "-n", "120", "127.0.0.1"], **quiet).pid,
        "worker": subprocess.Popen([*nap, "-m", "src.foundry.worker", "row"], **quiet).pid,
        "helper": subprocess.Popen(nap, **quiet).pid,
    }
    import os
    pids["hub"] = os.getpid()
    (here / "pids.tmp").write_text(json.dumps(pids))
    (here / "pids.tmp").replace(here / "pids.json")
time.sleep(120)
"""


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.mark.windows_only
@pytest.mark.skipif(sys.platform != "win32", reason="the tray lifecycle helper is Windows-only")
def test_restart_stops_the_hub_and_keeps_the_model_servers(tmp_path: Path) -> None:
    marker = f"restart-selection-{uuid.uuid4().hex}"
    script = tmp_path / "tree.py"
    script.write_text(textwrap.dedent(_TREE), encoding="utf-8")
    # A renamed ping.exe is a long-running native process called llama-server.exe.
    shutil.copy(Path(os.environ["SystemRoot"]) / "System32" / "PING.EXE", tmp_path / "llama-server.exe")

    port = _free_port()
    env = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
    env.update(
        PSL_ARG_AppName="restart selection test",
        PSL_ARG_ScriptDir=str(_REPO),
        PSL_ARG_VenvDir=str(tmp_path),
        PSL_ARG_TrayMatch=marker,
        PSL_ARG_Ports=str(port),
        PSL_ARG_TrayLaunch="-c pass",
        PSL_ARG_VersionUrl=f"http://127.0.0.1:{port}/version",
        PSL_ARG_VerifyTimeoutSeconds="1",
        PSL_SWITCH_Restart="1",
    )
    pattern = _spare_match()
    if pattern:
        env["PSL_ARG_SpareMatch"] = pattern

    tray = subprocess.Popen(
        [sys.executable, str(script), marker],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=NO_WINDOW,
    )
    started: list[psutil.Process] = []
    try:
        pids_file = tmp_path / "pids.json"
        deadline = time.monotonic() + 30
        while not pids_file.exists():
            assert time.monotonic() < deadline, "the throwaway tree did not start"
            time.sleep(0.1)
        pids = json.loads(pids_file.read_text())
        root = psutil.Process(tray.pid)
        started = [root, *root.children(recursive=True)]
        procs = {name: psutil.Process(pid) for name, pid in pids.items()}

        done = subprocess.run(
            [sys.executable, "-m", "src.ps_script", str(_REPO / "scripts" / "tray_lifecycle.ps1"), "launch"],
            cwd=str(_REPO),
            env=env,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=120,
            check=False,
            creationflags=NO_WINDOW,
        )
        assert "Stopping previous" in done.stdout, done.stdout + done.stderr

        _, alive = psutil.wait_procs([procs["hub"], procs["helper"], root], timeout=10)
        assert not alive, f"the restart left the tray tree running: {alive}"
        assert procs["server"].is_running(), "the restart killed the model server\n" + done.stdout
        assert procs["worker"].is_running(), "the restart killed the foundry worker\n" + done.stdout
    finally:
        # ``started`` was taken while the tree was whole: the survivors are orphans by now.
        if not started and psutil.pid_exists(tray.pid):
            started = [psutil.Process(tray.pid), *psutil.Process(tray.pid).children(recursive=True)]
        for proc in started:
            try:
                proc.kill()
            except psutil.NoSuchProcess:
                pass
