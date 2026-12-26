"""Throwaway hub for the design-review walk's synthetic run.

``/design-review local-llm-hub-lite --synthetic`` (and ``measure --e2e``) runs this,
declared in ``.fleet.toml`` ``[design.review.synthetic]``, with the repo's venv
python from the repo root. It prints ``URL=<base>`` once the hub answers, then
waits until its stdin closes and tears the hub down.

What makes it disposable:

* **Invented registry.** A scratch ``models.yaml`` in a temp folder holds one chat
  row and one transcription row, both ``on_demand`` with weights that do not exist,
  so the boot starts no backend and adopts none, and no row binds a port until a
  request asks for it. It replaces ``host_profile.CONFIG_PATH``, the same seam the
  unit tests and ``scripts.smoke_hub`` use, and the machine-local overlay beside it
  is the scratch folder's, which has none.
* **Invented settings.** ``webapp_config.DEFAULT_CONFIG_PATH`` points into the temp
  folder, so the live bearer token is never read and a Settings change writes there.
  The sign-in password file is there too, so setting a password never touches the live one.
* **Invented data.** The runtime-data folder (the usage log) is the temp folder.
* **Invented machine.** Health, load, drives, install checks and Copilot usage are
  the fixed readings of ``scripts.synthetic_readings``.
* **A free loopback port**, never the live hub's.

Stdout carries only ``URL=``; logging goes to stderr and the hub logs to a file in
the temp folder.
"""

from __future__ import annotations

import logging
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Optional

import httpx
import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.no_window import NO_WINDOW  # noqa: E402
from src.process import win_job  # noqa: E402
from src.process.runtime_files import checked_write_path  # noqa: E402
from src.runtime_data import app_dir_env_var  # noqa: E402

logger = logging.getLogger("design_review_synthetic")

LOOPBACK = "127.0.0.1"
STARTUP_TIMEOUT_S = 60.0
STOP_GRACE_S = 5.0
SERVE_FLAG = "--serve"


def _free_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind((LOOPBACK, 0))
        return s.getsockname()[1]
    finally:
        s.close()


def _registry(hub_port: int, chat_port: int, asr_port: int) -> dict:
    """An invented registry: two on-demand rows whose weights and ports are never used."""
    return {
        "hub": {"port": hub_port, "bind_host": LOOPBACK},
        "hosts": {"local": {"enabled": ["demo_chat", "demo_whisper"]}},
        "models": {
            "demo_chat": {
                "display_name": "demo-chat",
                "aliases": ["agentic_light"],
                "backend": "openai",
                "engine": "llama-server",
                "port": chat_port,
                "est_vram_mb": 2100,
                "model_path": "models/demo-chat.gguf",
                "startup": "on_demand",
                "idle_unload_minutes": 10,
            },
            "demo_whisper": {
                "display_name": "demo-whisper",
                "aliases": ["audio_transcribe"],
                "backend": "whisper",
                "engine": "whisper-server",
                "port": asr_port,
                "est_vram_mb": 2000,
                "model_path": "models/demo-whisper.bin",
                "startup": "on_demand",
            },
        },
    }


def serve(hub_port: int, data_dir: Path) -> int:
    """Child process: swap the config seams to the scratch folder, then run the hub."""
    scratch = checked_write_path(data_dir / "models.yaml")
    scratch.write_text(
        yaml.safe_dump(_registry(hub_port, _free_port(), _free_port())), encoding="utf-8"
    )
    from scripts import synthetic_readings
    from src import host_profile, password
    from src.http import webapp_config

    host_profile.CONFIG_PATH = scratch
    webapp_config.DEFAULT_CONFIG_PATH = data_dir / "webapp_config.json"
    # Settings can set the sign-in password: keep that write in the scratch folder too.
    os.environ[password.ENV_VAR] = str(data_dir / "app_password.json")
    synthetic_readings.install()
    from src import server

    server.main()
    return 0


def _wait_ready(proc: subprocess.Popen, base: str, log_path: Path) -> bool:
    deadline = time.time() + STARTUP_TIMEOUT_S
    while time.time() < deadline:
        if proc.poll() is not None:
            logger.error("❌ synthetic hub exited early; log: %s", log_path)
            return False
        try:
            # security-exempt: `base` is the loopback address of the synthetic hub this script just spawned on a free port
            if httpx.get(f"{base}/health", timeout=1.0, trust_env=False).status_code == 200:
                return True
        except httpx.HTTPError:
            pass
        time.sleep(0.3)
    logger.error("❌ synthetic hub not reachable after %ss; log: %s", STARTUP_TIMEOUT_S, log_path)
    return False


def _stop(proc: subprocess.Popen, job: Optional[int]) -> None:
    if job:
        win_job.terminate_and_close(job)
    else:
        proc.terminate()
    try:
        proc.wait(timeout=STOP_GRACE_S)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=STOP_GRACE_S)


def main(argv: list[str]) -> int:
    if argv and argv[0] == SERVE_FLAG:
        return serve(int(argv[1]), Path(argv[2]))
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    port = _free_port()
    base = f"http://{LOOPBACK}:{port}"
    data_dir = Path(tempfile.mkdtemp(prefix="llh-lite-synthetic-"))
    log_path = data_dir / "hub.log"
    env = {
        **os.environ,
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        app_dir_env_var("local-llm-hub-lite"): str(data_dir / "runtime"),
    }
    try:
        with log_path.open("w", encoding="utf-8") as log_fp:
            proc = subprocess.Popen(
                [sys.executable, "-m", "scripts.design_review_synthetic", SERVE_FLAG, str(port), str(data_dir)],
                cwd=str(PROJECT_ROOT), stdout=log_fp, stderr=subprocess.STDOUT,
                env=env, creationflags=NO_WINDOW,
            )
            job = win_job.create_kill_on_close_job(f"llh-lite-synthetic-{port}")
            if job:
                win_job.assign_pid(job, proc.pid)
            try:
                if not _wait_ready(proc, base, log_path):
                    return 1
                logger.info("✅ synthetic hub up on %s (state %s)", base, data_dir)
                print(f"URL={base}", flush=True)
                # The walk closes our stdin when it is done; reading to EOF blocks until then.
                sys.stdin.read()
                return 0
            finally:
                _stop(proc, job)
    finally:
        shutil.rmtree(data_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
