"""Setting the benchmark up where downloads fail: block pages, TLS inspection, bundles and sample clips."""

from __future__ import annotations

import hashlib
import io
import logging
import ssl
import tarfile
import zipfile
from pathlib import Path

import httpx
import pytest
import truststore

from src.audio.bench import __main__ as bench_cli
from src.audio.bench import fetch

# What a filtering proxy serves with a 200 in place of the file asked for.
_BLOCK_PAGE = b"<html>blocked</html>" * 80


class _Reply:
    def __init__(self, body: bytes):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def raise_for_status(self):
        pass

    def iter_bytes(self, size):
        yield self.body


@pytest.fixture
def network(monkeypatch):
    """Serve ``bodies[url]`` (the block page for any other URL) and record every request."""
    class Network:
        bodies: dict = {}
        calls: list = []

    def stream(method, url, **kwargs):
        Network.calls.append((url, kwargs))
        return _Reply(Network.bodies.get(url, _BLOCK_PAGE))

    Network.bodies, Network.calls = {}, []
    monkeypatch.setattr(httpx, "stream", stream)
    return Network


def test_a_block_page_fails_by_name_and_is_not_kept(tmp_path, network, caplog):
    for _attempt in range(2):
        assert fetch.fetch(tmp_path, ["sherpa-560ms"]) == 1
    url = network.calls[0][0]
    assert f"wrong size: {len(_BLOCK_PAGE):,} bytes from {url}, expected 501,360,769" in caplog.text
    assert len(network.calls) == 2  # the page was not kept as the archive and reused
    assert not [p for p in tmp_path.rglob("*") if p.is_file()]


def test_downloads_verify_against_the_operating_system_store(tmp_path, network):
    fetch.fetch(tmp_path, ["sherpa-560ms"])
    context = network.calls[0][1]["verify"]
    assert isinstance(context, truststore.SSLContext)
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname


def test_an_untrusted_certificate_has_its_own_error(tmp_path, monkeypatch, caplog):
    def refuse(method, url, **kwargs):
        raise httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED] unable to get local issuer certificate")

    monkeypatch.setattr(httpx, "stream", refuse)
    assert fetch.fetch(tmp_path, ["sherpa-560ms"]) == 1
    assert "certificate not trusted by this PC's certificate store" in caplog.text


@pytest.mark.parametrize("args", [[], ["--clips", "no-such-folder"]])
def test_run_without_clips_says_what_to_do(args, caplog):
    assert bench_cli.main(["run", *args]) == 2
    errors = [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 1 and "\n" not in errors[0]
    assert "--clips" in errors[0] and "samples" in errors[0] and "asr-bench-clips" in errors[0]


def test_the_shipped_samples_are_usable_clips():
    from src.audio.bench.clips import load_clips

    clips = load_clips(bench_cli.SAMPLE_CLIPS)  # refuses anything but 16 kHz mono 16-bit PCM
    assert len(clips) >= 4 and all(c.reference for c in clips)


# --- the bundle, with small stand-ins for the pinned files -------------------

def _tar(folder: str, names) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:bz2") as tar:
        for name in names:
            info = tarfile.TarInfo(f"{folder}/{name}")
            info.size = 4
            tar.addfile(info, io.BytesIO(b"data"))
    return out.getvalue()


def _zip(folder: str, names) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        for name in names:
            zf.writestr(f"{folder}/{name}", b"data")
    return out.getvalue()


@pytest.fixture
def fake_files(monkeypatch, network):
    """Every item, with the real names and targets but tiny contents served by ``network``."""
    from dataclasses import replace

    from src.audio.bench import artifacts as manifest

    real = manifest.artifacts
    fakes = {}
    for item in manifest.ALL_ITEMS:
        out = []
        for artifact in real(item, "3.12"):
            if artifact.name.endswith(".tar.bz2"):
                # Any inner folder name unpacks; a short one keeps the staged path short.
                body = _tar("m", artifact.unpacks)
            elif artifact.name.endswith(".zip"):
                body = _zip("Release", artifact.unpacks)
            else:
                body = f"content of {artifact.name}".encode()
            network.bodies[artifact.url] = body
            out.append(replace(artifact, size=len(body), sha256=hashlib.sha256(body).hexdigest()))
        fakes[item] = out
    monkeypatch.setattr(fetch, "artifacts", lambda item, python=None: fakes[item])
    return [a for files in fakes.values() for a in files]


def _offline(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("fetch --from must download nothing")

    monkeypatch.setattr(httpx, "stream", refuse)


# Where long paths are off, Windows refuses a path of 260 characters. What lies below
# pytest's base temp folder is this budget; the rest is left for %TEMP% and the user name.
_MAX_BELOW_BASETEMP = 150


@pytest.fixture
def unpacked(monkeypatch):
    """Every path a tar unpack writes: the deepest ones an install makes."""
    paths: list = []
    extractall = tarfile.TarFile.extractall

    def record(tar, path=".", *args, **kwargs):
        paths.extend(Path(path) / name for name in tar.getnames())
        extractall(tar, path, *args, **kwargs)

    monkeypatch.setattr(tarfile.TarFile, "extractall", record)
    return paths


def test_a_bundle_installs_everything_with_no_downloads(tmp_path_factory, unpacked, fake_files,
                                                        monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    short = tmp_path_factory.mktemp("b")  # tmp_path would spend 31 characters on the test's name
    pack, root = short / "bundle", short / "checkout"
    assert fetch.bundle(pack, python="3.12") == 0
    assert all((pack / a.name).is_file() for a in fake_files)

    _offline(monkeypatch)
    assert fetch.fetch(root, source=pack, python="3.12") == 0
    for artifact in fake_files:
        placed = [root / artifact.target / n for n in artifact.unpacks] or [root / artifact.target]
        assert all(p.is_file() for p in placed), artifact.name
    wheel = next(a for a in fake_files if a.name.endswith(".whl"))
    assert "pip install --no-index" in caplog.text and f'"{root / wheel.target}"' in caplog.text
    assert (root / "vendor" / "whisper.cpp" / "whisper-server.exe").is_file()
    assert all((pack / a.name).is_file() for a in fake_files)  # the bundle is left whole
    assert fetch.fetch(root, source=pack, python="3.12") == 0  # and a second run changes nothing
    base = tmp_path_factory.getbasetemp()
    assert max(len(str(p.relative_to(base))) for p in unpacked) <= _MAX_BELOW_BASETEMP


@pytest.mark.parametrize("suffix, item", [(".whl", "sherpa-wheel"), (".tar.bz2", "sherpa-560ms")])
def test_a_truncated_bundle_file_fails_by_name(tmp_path, fake_files, monkeypatch, caplog, suffix, item):
    pack, root = tmp_path / "bundle", tmp_path / "checkout"
    assert fetch.bundle(pack, [item]) == 0
    victim = next(pack.glob(f"*{suffix}"))
    victim.write_bytes(victim.read_bytes()[:-3])

    _offline(monkeypatch)
    assert fetch.fetch(root, [item], source=pack) == 1
    assert "wrong size" in caplog.text and str(victim) in caplog.text
    assert not [p for p in root.rglob("*") if p.is_file()]


def test_the_right_size_with_other_content_is_refused(tmp_path, fake_files, monkeypatch, caplog):
    pack = tmp_path / "bundle"
    assert fetch.bundle(pack, ["sherpa-wheel"]) == 0
    victim = next(pack.glob("*.whl"))
    victim.write_bytes(b"x" * victim.stat().st_size)

    _offline(monkeypatch)
    assert fetch.fetch(tmp_path / "checkout", ["sherpa-wheel"], source=pack) == 1
    assert "wrong SHA-256" in caplog.text


def test_a_cut_short_installed_file_is_reported_and_left_alone(tmp_path, network, caplog):
    weight = tmp_path / "models" / "ggml-large-v3-turbo.bin"
    weight.parent.mkdir()
    weight.write_bytes(_BLOCK_PAGE)
    assert fetch.fetch(tmp_path, ["whisper"]) == 1
    assert "move it aside" in caplog.text
    assert weight.read_bytes() == _BLOCK_PAGE


def test_a_python_without_a_cuda_wheel_is_refused(tmp_path, caplog):
    assert fetch.bundle(tmp_path, ["sherpa-wheel"], python="3.11") == 2
    assert "no pinned CUDA wheel for Python 3.11" in caplog.text


def test_every_item_is_pinned_and_follows_the_installer():
    from scripts import install_whisper_cpp
    from src.audio.bench import artifacts as manifest

    for python in manifest.python_versions():
        for item in manifest.ALL_ITEMS:
            files = manifest.artifacts(item, python)
            assert files and all(a.url.startswith("https://") and a.size > 0 for a in files), item
    assert f"/{install_whisper_cpp.PINNED_TAG}/" in manifest.WHISPER_CPP_URL
    assert install_whisper_cpp.WIN_CUDA_PREFS[0] in manifest.WHISPER_CPP_URL
    hashes = [a.sha256 for item in manifest.ALL_ITEMS for a in manifest.artifacts(item, "3.12")]
    assert all(len(h) == 64 and set(h) <= set("0123456789abcdef") for h in hashes)


def test_a_table_from_another_machine_says_it_is_a_smoke_test():
    from src.audio.bench import report

    assert report.render([], [], "NVIDIA GeForce RTX 3060").startswith("Smoke test, not a decision")
    assert report.render([], [], "Quadro P1000 (4096 MiB)").startswith("Machine:")
