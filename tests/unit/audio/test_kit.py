"""The offline kit with tiny stand-ins for the pinned files, rebuilt by the real rejoin scripts."""

from __future__ import annotations

import hashlib
import io
import json
import subprocess
import zipfile
from dataclasses import replace

import pytest

from src.audio.bench import artifacts as manifest
from src.audio.bench import kit
from src.no_window import NO_WINDOW

PART_MB = 0.02  # 20,000 bytes of text a part, so a model spans several
_BLOB = hashlib.shake_256(b"kit").digest(40_000)  # does not compress, as model weights do not


def _zip(names) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        for name in names:
            zf.writestr(f"Release/{name}", name.encode() + _BLOB)
    return out.getvalue()


@pytest.fixture
def inputs(tmp_path, monkeypatch):
    """A download cache, a System32 and a pip stand-in, so a build needs no network."""
    cache, system = tmp_path / "cache", tmp_path / "System32"
    system.mkdir()
    for name in kit._VC_RUNTIME:
        (system / name).write_bytes(name.encode())

    fakes = {}
    for item in ("whisper", "whisper-cpp", "cuda-runtime", "faster-whisper"):
        out = []
        for artifact in manifest.artifacts(item):
            if artifact.name.endswith(".zip"):
                body = _zip(kit._WHISPER_FILES)
            elif artifact.name.startswith("nvidia_cublas"):
                body = _zip(kit._CUBLAS_FILES)
            else:
                body = artifact.name.encode() + _BLOB
            file = cache / artifact.name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(body)
            out.append(replace(artifact, size=len(body), sha256=hashlib.sha256(body).hexdigest(),
                               url="https://example.invalid/never"))
        fakes[item] = out
    monkeypatch.setattr(kit, "artifacts", lambda item: fakes[item])

    def wheels(requirements, python, dest):
        dest.mkdir(parents=True, exist_ok=True)
        tag = "cp" + python.replace(".", "")
        (dest / f"{requirements.stem}-1.0-{tag}-{tag}-win_amd64.whl").write_bytes(tag.encode() + _BLOB)

    monkeypatch.setattr(kit, "download_wheels", wheels)
    return {"cache": cache, "system_dir": system}


def _build(out, inputs, **kwargs):
    return kit.build(out, part_mb=PART_MB, **inputs, **kwargs)


def _names(out):
    return [c["name"] for c in json.loads((out / "manifest.json").read_text(encoding="utf-8"))["components"]]


def test_the_kit_is_small_text_parts_with_every_wheel_and_a_size_report(tmp_path, inputs, capsys):
    out = tmp_path / "kit"
    components = _build(out, inputs)

    assert _names(out) == [c.name for c in components] == [
        "app", "whisper-cpp", "cuda-libs", "whisper-q8_0", "whisper-q5_0", "faster-whisper"]
    parts = sorted((out / "parts").glob("*.txt"))
    assert len(parts) == sum(c.parts for c in components) > len(components)
    assert all(p.stat().st_size <= PART_MB * 1_000_000 for p in parts)
    assert sorted(p.name for p in out.iterdir()) == ["README.txt", "manifest.json", "parts",
                                                     "rejoin.bat", "rejoin.ps1"]
    report = capsys.readouterr().out
    assert f"{sum(c.parts for c in components):>6}" in report.splitlines()[-1]
    readme = (out / "README.txt").read_text(encoding="utf-8")
    assert "3.12, 3.13, 3.14" in readme and "cuda-libs" in readme and "@" not in readme


def test_a_component_can_be_left_out_and_another_model_carried(tmp_path, inputs):
    model = tmp_path / "int8"
    model.mkdir()
    for name in ("model.bin", "config.json", "tokenizer.json"):
        (model / name).write_text("converted " + name, encoding="utf-8")
    out = tmp_path / "kit"
    _build(out, inputs, drop=["whisper-q8_0"], faster_whisper_dir=model, pythons=["3.12"])
    assert "whisper-q8_0" not in _names(out) and "faster-whisper" in _names(out)


def test_build_refuses_a_used_folder_an_incomplete_model_and_a_missing_runtime(tmp_path, inputs):
    used = tmp_path / "used"
    used.mkdir()
    (used / "old.txt").write_text("x", encoding="utf-8")
    with pytest.raises(kit.KitError, match="not empty"):
        _build(used, inputs)
    with pytest.raises(kit.KitError, match="not a CTranslate2 Whisper model: no model.bin"):
        _build(tmp_path / "a", inputs, faster_whisper_dir=used)
    (inputs["system_dir"] / "vcomp140.dll").unlink()
    with pytest.raises(kit.KitError, match="vcomp140.dll"):
        _build(tmp_path / "b", inputs)


def test_a_part_never_exceeds_the_size_asked_for():
    assert kit.raw_bytes_per_part(15) == 11_103_885  # 194,805 lines of 57 bytes
    with pytest.raises(kit.KitError):
        kit.raw_bytes_per_part(0.00001)


def test_the_scripts_ship_with_windows_line_ends_and_the_kits_pythons():
    text = kit._batch("run-bench.bat", ["3.12", "3.14"]).decode("utf-8")
    assert "for %%V in (3.14 3.12)" in text and "[(3,14),(3,12)]" in text and "@PY" not in text
    assert text.count("\r\n") == text.count("\n")
    assert "--no-index" in text and "--profile p1000" in text


# --- the real rejoin.bat on Windows PowerShell ---------------------------------

def _rejoin(out, *args):
    return subprocess.run(["cmd", "/c", str(out / "rejoin.bat"), *args], capture_output=True, text=True,
                          errors="replace", stdin=subprocess.DEVNULL, timeout=180, creationflags=NO_WINDOW)


@pytest.fixture
def built(tmp_path, inputs):
    out = tmp_path / "the kit"  # a space, as a Desktop or user folder may have
    _build(out, inputs)
    return out


@pytest.mark.windows_only
def test_rejoin_rebuilds_the_kit_even_after_line_ends_changed(built, inputs):
    first = sorted((built / "parts").glob("app.*"))[0]
    first.write_bytes(first.read_bytes().replace(b"\n", b"\r\n"))

    done = _rejoin(built)

    assert done.returncode == 0, done.stdout + done.stderr
    bench = built / "bench"
    assert (bench / "app" / "vendor" / "whisper.cpp" / "cublas64_12.dll").read_bytes() == b"cublas64_12.dll" + _BLOB
    assert (bench / "app" / "vendor" / "whisper.cpp" / "whisper-server.exe").is_file()
    weights = "ggml-large-v3-turbo-q5_0.bin"
    assert (bench / "app" / "models" / weights).read_bytes() == (inputs["cache"] / weights).read_bytes()
    assert (bench / "run-bench.bat").is_file() and (bench / "app" / "src" / "audio" / "bench" / "kit.py").is_file()
    assert len(list((bench / "wheels").glob("*.whl"))) == 6
    assert not (built / ".rejoin").exists() and not (built / "bench.partial").exists()
    again = _rejoin(built)
    assert again.returncode == 1 and "already there" in again.stdout


@pytest.mark.windows_only
@pytest.mark.parametrize("damage, message", [
    (lambda p: p.unlink(), "missing part: {}"),
    (lambda p: p.write_bytes(p.read_bytes()[:-77]), "corrupted part: {} (SHA-256 does not match)"),
    (lambda p: p.write_bytes((b"B" if p.read_bytes()[:1] == b"A" else b"A") + p.read_bytes()[1:]),
     "corrupted part: {} (SHA-256 does not match)"),
    (lambda p: p.write_bytes(b"<html>blocked</html>"), "corrupted part: {} (not readable as base64 text)"),
])
def test_rejoin_refuses_a_missing_or_corrupted_part_by_name(built, damage, message):
    victim = sorted((built / "parts").glob("whisper-q5_0.*"))[1]
    damage(victim)

    done = _rejoin(built)

    assert done.returncode == 1
    assert message.format(victim.name) in done.stdout
    assert "Nothing was unpacked" in done.stdout
    assert not (built / "bench").exists()


@pytest.mark.windows_only
def test_rejoin_skips_only_what_it_is_told_to_and_may(built):
    for part in (built / "parts").glob("faster-whisper.*"):
        part.unlink()
    refused = _rejoin(built, "-Skip", "cuda-libs")
    assert refused.returncode == 1 and "cannot skip 'cuda-libs'" in refused.stdout

    done = _rejoin(built, "-Skip", "faster-whisper,whisper-q8_0")

    assert done.returncode == 0, done.stdout + done.stderr
    assert not (built / "bench" / "requirements-faster-whisper.txt").exists()
    assert (built / "bench" / "requirements-core.txt").is_file()
