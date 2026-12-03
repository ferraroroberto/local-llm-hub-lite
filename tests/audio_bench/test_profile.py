"""The P1000 profile: which rows it runs, the free-VRAM check, and loopback requests that skip a proxy."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from src.audio.bench import __main__ as bench_cli
from src.audio.bench import candidates as cands
from src.audio.bench import report
from src.audio.bench.clips import load_clips
from src.audio.bench.measure import OK, SKIPPED_VRAM, GpuProbe, run_all
from src.audio.bench.profiles import PROFILES
from src.audio.bench.sessions import HttpServerSession, free_port
from tests.audio_bench.test_bench import _FAKE_SERVER, FakeSampler, FakeSession

P1000 = PROFILES["p1000"]


class _Gpu:
    def __init__(self, free):
        self.free = free

    def free_mb(self):
        return self.free

    def read(self):
        return None

    def name(self):
        return "Quadro P1000 (4096 MiB)"


def _fake(cid, device, session):
    return cands.Candidate(cid, cid, device, False, lambda: None, lambda scratch, avoid: session)


def _clips():
    return load_clips(bench_cli.SAMPLE_CLIPS)


def test_the_p1000_profile_names_real_rows_and_no_float16_or_sherpa(tmp_path):
    ids = {c.id: c.device for c in cands.catalog(tmp_path)}
    assert set(P1000) <= set(ids)
    assert not [i for i in P1000 if "f16" in i or "parakeet" in i or "nemotron" in i]
    # Every CUDA row has a VRAM floor within the card's 4 GB, and no CPU row has one.
    for cid, need in P1000.items():
        assert (need is not None and 0 < need < 4096) if ids[cid] == cands.CUDA else need is None


def test_run_with_the_profile_reports_a_vram_skip_instead_of_starting(tmp_path, monkeypatch):
    """Every catalog row is installed here; the profile alone decides which run."""
    started = []

    def opener(cid):
        def open_session(scratch, avoid):
            started.append(cid)
            return FakeSession()

        return open_session

    every = [cands.Candidate(c.id, c.engine, c.device, c.streaming, lambda: None, opener(c.id))
             for c in cands.catalog(tmp_path)]
    monkeypatch.setattr(cands, "catalog", lambda root: every)
    monkeypatch.setattr(bench_cli, "GpuProbe", lambda index: _Gpu(900.0))
    monkeypatch.setattr("src.audio.bench.measure.Sampler", lambda pid, gpu: FakeSampler())
    out = tmp_path / "table.md"

    assert bench_cli.main(["run", "--profile", "p1000", "--clips", str(bench_cli.SAMPLE_CLIPS),
                           "--out", str(out)]) == 0

    table = out.read_text(encoding="utf-8")
    rows = {line.split("|")[1].strip(): [c.strip() for c in line.strip("|").split("|")]
            for line in table.splitlines() if line.startswith(("| whisper", "| faster", "| parakeet", "| nemotron"))}
    assert set(rows) == set(P1000)
    cuda = [cid for cid, need in P1000.items() if need]
    for cid in cuda:
        assert rows[cid][2] == SKIPPED_VRAM
        assert all(cell == report.NO_VALUE for cell in rows[cid][3:11])
        assert rows[cid][11] == f"needs {P1000[cid]} MiB of free VRAM, 900 MiB free"
    assert sorted(started) == sorted(set(P1000) - set(cuda))


def test_enough_free_vram_runs_the_row(tmp_path):
    rows = run_all([_fake("g", cands.CUDA, FakeSession())], _clips(), avoid=frozenset(), language="en",
                   gpu=_Gpu(2000.0), sampler_factory=lambda pid: FakeSampler(), vram_needs={"g": 1300})
    assert rows[0].status == OK and "VRAM not checked" not in rows[0].note


@pytest.mark.parametrize("gpu", [None, _Gpu(None)])
def test_unreadable_free_vram_is_said_on_the_row_not_assumed(gpu):
    rows = run_all([_fake("g", cands.CUDA, FakeSession()), _fake("b", cands.CUDA, FakeSession(fail_on="ready"))],
                   _clips(), avoid=frozenset(), language="en", gpu=gpu,
                   sampler_factory=lambda pid: FakeSampler(), vram_needs={"g": 1300, "b": 1300})
    assert [r.status for r in rows] == [OK, "failed"]
    assert all("free VRAM not checked" in r.note for r in rows)


@pytest.mark.parametrize("parts, free", [(["3021"], 3021.0), (["[N/A]"], None), (None, None)])
def test_free_vram_is_none_when_nvidia_smi_cannot_say(monkeypatch, parts, free):
    probe = GpuProbe()
    monkeypatch.setattr(probe, "_query", lambda fields: parts)
    assert probe.free_mb() == free


def test_a_configured_proxy_never_sees_the_loopback_engine(tmp_path, monkeypatch):
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    dead = f"http://127.0.0.1:{free_port()}"
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY"):
        monkeypatch.setenv(name, dead)
    port = free_port()
    session = HttpServerSession([sys.executable, "-c", _FAKE_SERVER, str(port)], port=port,
                                model_name="fake", env=cands._python_env(), cwd=tmp_path,
                                log_path=tmp_path / "server.log", ready_timeout_s=10)
    try:
        session.start()
        session.wait_ready()
        assert session.transcribe(Path(_clips()[0].path), "en").text == "fake words"
    finally:
        session.stop()
