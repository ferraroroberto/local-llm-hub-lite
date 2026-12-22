"""What the first full run broke: faster-whisper's decoder, a silent CPU fallback and a lost table."""

from __future__ import annotations

import shutil
import sys
import textwrap
import time
import types
import wave
from pathlib import Path

import psutil
import pytest

from src.audio.bench import candidates as cands
from src.audio.bench import runner
from src.audio.bench.clips import load_clips
from src.audio.bench.measure import OK, Samples, run_all
from src.audio.bench.sessions import EngineError, RunnerSession, Transcript

SAMPLES = cands.PROJECT_ROOT / "assets" / "asr-bench-clips"


def _wav(path: Path) -> Path:
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(b"\x00\x00" * 1600)
    return path


def test_faster_whisper_gets_samples_not_a_path(tmp_path, monkeypatch):
    seen = []

    class Model:
        def __init__(self, *args, **kwargs):
            pass

        def transcribe(self, audio, **kwargs):
            seen.append(audio)
            return [], None

    numpy = types.SimpleNamespace(float32="float32", asarray=lambda data, dtype: (dtype, list(data)))
    monkeypatch.setitem(sys.modules, "numpy", numpy)
    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=Model))
    runner.FasterWhisperEngine(tmp_path, "cpu").transcribe(_wav(tmp_path / "a.wav"), "en")
    assert seen == [("float32", [0.0] * 1600)]


def test_cuda_engines_find_the_pip_installed_cuda_libraries(tmp_path, monkeypatch):
    cublas = tmp_path / "nvidia" / "cublas" / "bin"
    cublas.mkdir(parents=True)
    spec = types.SimpleNamespace(submodule_search_locations=[str(tmp_path / "nvidia")])
    monkeypatch.setattr(cands.importlib.util, "find_spec", lambda name: spec)
    by_id = {c.id: c for c in cands.catalog(tmp_path)}
    path = by_id["parakeet-unified-560ms-cuda"].open(tmp_path, frozenset()).child.env["PATH"]
    assert path.startswith(str(cublas)) and str(tmp_path / "vendor" / "whisper.cpp") in path
    assert str(cublas) not in by_id["parakeet-unified-560ms-cpu"].open(tmp_path, frozenset()).child.env["PATH"]


# sherpa-onnx's own behaviour when a CUDA library is missing: log it, carry on, report ready.
_FALLBACK_RUNNER = textwrap.dedent(r"""
    import sys
    sys.stderr.write('AppendCudaProviderV2 Failed to enable CUDA: Error loading "x.dll" '
                     'which depends on "cudnn64_9.dll" which is missing. Fallback to cpu\n')
    sys.stderr.flush()
    print('{"event": "ready"}', flush=True)
    sys.stdin.read()
""")


def test_a_silent_cpu_fallback_fails_the_cuda_row_and_names_the_library(tmp_path):
    session = RunnerSession([sys.executable, "-c", _FALLBACK_RUNNER], env=cands._python_env(),
                            cwd=tmp_path, log_path=tmp_path / "runner.log", ready_timeout_s=30)
    try:
        session.start()
        with pytest.raises(EngineError, match="would measure the CPU: cudnn64_9.dll is missing"):
            session.wait_ready()
    finally:
        session.stop()


# A launcher whose child does the work, as a venv's python.exe is on Windows.
_LAUNCHER = textwrap.dedent("""
    import subprocess, sys, time
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    open(sys.argv[1], "w").write(str(child.pid))
    time.sleep(60)
""")


def test_stopping_a_session_stops_the_engine_behind_a_launcher(tmp_path):
    pid_file = tmp_path / "pid"
    session = RunnerSession([sys.executable, "-c", _LAUNCHER, str(pid_file)], env=cands._python_env(),
                            cwd=tmp_path, log_path=tmp_path / "launcher.log")
    session.start()
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and not (pid_file.exists() and pid_file.read_text()):
        time.sleep(0.05)
    engine = psutil.Process(int(pid_file.read_text()))
    try:
        session.stop()
        assert not engine.is_running() or engine.status() == psutil.STATUS_ZOMBIE
    finally:
        if engine.is_running():
            engine.kill()


@pytest.mark.windows_only  # only Windows refuses to delete a file that is still open
def test_a_log_still_held_open_does_not_lose_the_table():
    held = []

    class Holding:
        def __init__(self, scratch):
            held.append((scratch / "engine.log").open("w"))

        def start(self):
            return 4242

        def wait_ready(self):
            pass

        def transcribe(self, clip, language):
            return Transcript("text", 0.1)

        def stop(self):
            pass

    class Sampler:
        phase = "load"

        def start(self):
            pass

        def stop(self):
            return Samples()

    candidate = cands.Candidate("holds-log", "x", cands.CPU, False, lambda: None,
                                lambda scratch, avoid: Holding(scratch))
    try:
        rows = run_all([candidate], load_clips(SAMPLES)[:1], avoid=frozenset(), language="en",
                       gpu=None, sampler_factory=lambda pid: Sampler())
        assert [r.status for r in rows] == [OK]
    finally:
        for fh in held:
            fh.close()
        # run_all could not remove its scratch folder while the log was held.
        for fh in held:
            shutil.rmtree(Path(fh.name).parent, ignore_errors=True)
