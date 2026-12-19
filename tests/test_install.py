"""Sanity tests for src.install — run every check, assert shape + fix wiring."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from src import install as install_mod


def test_run_all_checks_returns_nonempty_report():
    report = install_mod.run_all_checks()
    assert len(report.checks) >= 5
    ids = {c.id for c in report.checks}
    for expected in ("python", "deps", "host", "gpu", "llama_cpp", "whisper_cpp"):
        assert expected in ids, f"missing check {expected!r}"
    # Every check has a known status glyph.
    for c in report.checks:
        assert c.status in ("ok", "warn", "missing", "error"), c.status


def test_worst_status_ordering():
    from src.install import Check, Report
    r = Report(checks=[
        Check("a", "a", "ok"),
        Check("b", "b", "warn"),
        Check("c", "c", "missing"),
    ])
    assert r.worst_status == "missing"
    assert r.ok is False

    r2 = Report(checks=[Check("a", "a", "ok"), Check("b", "b", "warn")])
    assert r2.worst_status == "warn"
    assert r2.ok is True


def test_fix_fn_for_known_ids():
    from src.install import Check
    assert install_mod.fix_fn_for(Check("x", "x", "missing", fix_id="deps")) is not None
    assert install_mod.fix_fn_for(Check("x", "x", "missing", fix_id="llama_cpp")) is not None
    assert install_mod.fix_fn_for(Check("x", "x", "missing", fix_id="whisper_cpp")) is not None
    assert install_mod.fix_fn_for(Check("x", "x", "missing", fix_id="download_qwen")) is not None
    assert install_mod.fix_fn_for(Check("x", "x", "missing", fix_id=None)) is None
    assert install_mod.fix_fn_for(Check("x", "x", "ok")) is None


def test_gpu_check_uses_nvidia_smi_on_linux(monkeypatch):
    """The Linux branch reuses the same nvidia-smi probe as Windows (#368)."""
    monkeypatch.setattr(install_mod.sys, "platform", "linux")
    sentinel = install_mod.Check("gpu", "GPU / accelerator detected", "ok", "GTX 1070")
    called = {"n": 0}

    def _fake_probe():
        called["n"] += 1
        return sentinel

    monkeypatch.setattr(install_mod, "_nvidia_smi_gpu_check", _fake_probe)
    c = install_mod._check_gpu()
    assert called["n"] == 1
    assert c is sentinel


def _reset_cache(monkeypatch):
    monkeypatch.setattr(install_mod, "_cached_report", None)
    monkeypatch.setattr(install_mod, "_cached_at", 0.0)


def _counting_venv_check(monkeypatch):
    """Replace the cheapest check with a call-counting stub so cache
    hit/miss is observable without shelling out to claude/nvidia-smi."""
    calls = {"n": 0}

    def _stub():
        calls["n"] += 1
        from src.install import Check
        return Check("python", "stub", "ok")

    monkeypatch.setattr(install_mod, "_check_python_venv", _stub)
    return calls


def test_use_cache_true_reuses_a_recent_report(monkeypatch):
    _reset_cache(monkeypatch)
    calls = _counting_venv_check(monkeypatch)

    install_mod.run_all_checks(use_cache=True)
    assert calls["n"] == 1  # cache was empty -> ran fresh

    install_mod.run_all_checks(use_cache=True)
    assert calls["n"] == 1  # cache hit -> did not re-run the battery


def test_use_cache_true_falls_back_to_fresh_when_stale(monkeypatch):
    _reset_cache(monkeypatch)
    calls = _counting_venv_check(monkeypatch)

    install_mod.run_all_checks(use_cache=True)
    assert calls["n"] == 1

    # Simulate the TTL having elapsed.
    monkeypatch.setattr(install_mod, "_cached_at", 0.0)
    install_mod.run_all_checks(use_cache=True)
    assert calls["n"] == 2  # cache expired -> ran fresh again


def test_use_cache_false_always_runs_fresh(monkeypatch):
    _reset_cache(monkeypatch)
    calls = _counting_venv_check(monkeypatch)

    install_mod.run_all_checks()  # default use_cache=False
    install_mod.run_all_checks()
    assert calls["n"] == 2  # no caching applied on the default path


def test_run_all_checks_always_refreshes_the_cache_for_later_use_cache_calls(monkeypatch):
    _reset_cache(monkeypatch)
    calls = _counting_venv_check(monkeypatch)

    install_mod.run_all_checks()  # fresh, non-cached call — still warms the cache
    assert calls["n"] == 1
    install_mod.run_all_checks(use_cache=True)
    assert calls["n"] == 1  # served from the cache the plain call just warmed


def test_linux_llama_build_hint_uses_configured_arch(monkeypatch):
    from scripts import install_llama_cpp

    monkeypatch.setenv("LOCAL_LLM_HUB_CUDA_ARCH", "75")
    hint = install_llama_cpp._linux_cuda_build_hint()
    assert "sm_75" in hint
    assert "-DCMAKE_CUDA_ARCHITECTURES=75" in hint
    assert "-DGGML_CUDA=ON" in hint
    assert "llama-server" in hint


def test_linux_whisper_build_hint_uses_configured_arch(monkeypatch):
    from scripts import install_whisper_cpp

    monkeypatch.setenv("LOCAL_LLM_HUB_CUDA_ARCH", "61")
    hint = install_whisper_cpp._linux_cuda_build_hint()
    assert "sm_61" in hint
    assert "-DCMAKE_CUDA_ARCHITECTURES=61" in hint
    assert "whisper-server" in hint
    assert install_whisper_cpp.PINNED_TAG in hint


# --------------------------------------------------------------- macOS from-source build (#413)


def test_find_macos_asset_none_when_no_arm64_asset():
    from scripts import install_whisper_cpp

    release = {"assets": [{"name": "whisper-bin-x64.zip"}, {"name": "whisper-v1.8.6-xcframework.zip"}]}
    assert install_whisper_cpp._find_macos_asset(release) is None


def test_find_macos_asset_matches_when_present():
    from scripts import install_whisper_cpp

    release = {"assets": [{"name": "whisper-bin-x64.zip"}, {"name": "whisper-bin-arm64.zip"}]}
    picked = install_whisper_cpp._find_macos_asset(release)
    assert picked["name"] == "whisper-bin-arm64.zip"


def test_pick_assets_no_longer_handles_darwin(monkeypatch):
    import pytest

    from scripts import install_whisper_cpp

    monkeypatch.setattr(install_whisper_cpp.sys, "platform", "darwin")
    with pytest.raises(install_whisper_cpp.InstallError, match="unsupported platform"):
        install_whisper_cpp._pick_assets({"assets": []})


def test_macos_find_cmake_prefers_path(monkeypatch):
    from scripts import install_whisper_cpp

    monkeypatch.setattr(install_whisper_cpp.shutil, "which", lambda name: "/usr/bin/cmake")
    assert install_whisper_cpp._macos_find_cmake() == "/usr/bin/cmake"


def test_macos_find_cmake_falls_back_to_homebrew_path(monkeypatch):
    from scripts import install_whisper_cpp

    monkeypatch.setattr(install_whisper_cpp.shutil, "which", lambda name: None)
    monkeypatch.setattr(
        install_whisper_cpp.Path, "exists",
        lambda self: self.as_posix() == "/opt/homebrew/bin/cmake",
    )
    assert install_whisper_cpp._macos_find_cmake() == "/opt/homebrew/bin/cmake"


def test_macos_find_cmake_none_when_absent_everywhere(monkeypatch):
    from scripts import install_whisper_cpp

    monkeypatch.setattr(install_whisper_cpp.shutil, "which", lambda name: None)
    monkeypatch.setattr(install_whisper_cpp.Path, "exists", lambda self: False)
    assert install_whisper_cpp._macos_find_cmake() is None


def test_macos_build_prereqs_raises_actionable_message_when_cmake_missing(monkeypatch):
    import pytest

    from scripts import install_whisper_cpp

    monkeypatch.setattr(install_whisper_cpp, "_macos_find_cmake", lambda: None)
    with pytest.raises(install_whisper_cpp.InstallError, match="brew install cmake"):
        install_whisper_cpp._macos_build_prereqs()


def test_macos_build_prereqs_raises_actionable_message_when_clt_missing(monkeypatch):
    import pytest

    from scripts import install_whisper_cpp

    monkeypatch.setattr(install_whisper_cpp, "_macos_find_cmake", lambda: "/opt/homebrew/bin/cmake")

    class _R:
        returncode = 2

    monkeypatch.setattr(install_whisper_cpp.subprocess, "run", lambda *a, **k: _R())
    with pytest.raises(install_whisper_cpp.InstallError, match="xcode-select --install"):
        install_whisper_cpp._macos_build_prereqs()


def test_macos_build_prereqs_ok_returns_cmake_path(monkeypatch):
    from scripts import install_whisper_cpp

    monkeypatch.setattr(install_whisper_cpp, "_macos_find_cmake", lambda: "/opt/homebrew/bin/cmake")

    class _R:
        returncode = 0

    monkeypatch.setattr(install_whisper_cpp.subprocess, "run", lambda *a, **k: _R())
    assert install_whisper_cpp._macos_build_prereqs() == "/opt/homebrew/bin/cmake"


def test_macos_build_from_source_flattens_dylibs_and_fixes_rpath(monkeypatch, tmp_path):
    """Exercises the real flatten + symlink-preservation + rpath-fix control
    flow against a synthetic build tree shaped like the real whisper.cpp
    cmake output (nested dirs, versioned real .dylib + symlink chain); this
    test locks in the Python-side file/process orchestration."""
    from scripts import install_whisper_cpp

    vendor_dir = tmp_path / "vendor"
    monkeypatch.setattr(install_whisper_cpp, "VENDOR_DIR", vendor_dir)
    monkeypatch.setattr(
        install_whisper_cpp, "whisper_server_binary", lambda: vendor_dir / "whisper-server"
    )
    monkeypatch.setattr(install_whisper_cpp.sys, "platform", "darwin")
    monkeypatch.setattr(install_whisper_cpp, "_macos_build_prereqs", lambda: "/opt/homebrew/bin/cmake")

    def _fake_mkdtemp(prefix=None):
        d = tmp_path / "tmproot"
        d.mkdir()
        return str(d)

    monkeypatch.setattr(install_whisper_cpp.tempfile, "mkdtemp", _fake_mkdtemp)

    install_name_tool_calls = []

    def _fake_run(cmd, **kwargs):
        if cmd[0] == "git":
            src_dir = Path(cmd[-1])
            src_dir.mkdir(parents=True)
        elif cmd[0] == "/opt/homebrew/bin/cmake" and cmd[1] == "-B":
            build_dir = Path(cmd[2])
            build_dir.mkdir(parents=True)
        elif cmd[0] == "/opt/homebrew/bin/cmake" and cmd[1] == "--build":
            build_dir = Path(cmd[2])
            bin_dir = build_dir / "bin"
            bin_dir.mkdir(parents=True)
            (bin_dir / "whisper-server").write_bytes(b"MACHO-BINARY")
            base_real = build_dir / "ggml" / "src" / "libggml-base.0.13.1.dylib"
            base_real.parent.mkdir(parents=True)
            base_real.write_bytes(b"MACHO-DYLIB")
            # Real whisper.cpp cmake output symlinks the unversioned/soname
            # names to the fully-versioned real file. Creating actual OS
            # symlinks needs elevated privilege on Windows dev machines, so
            # these are plain files here — is_symlink() is monkeypatched
            # below by name to stand in for that OS-level fact instead.
            (build_dir / "ggml" / "src" / "libggml-base.0.dylib").write_bytes(b"MACHO-DYLIB")
            (build_dir / "ggml" / "src" / "libggml-base.dylib").write_bytes(b"MACHO-DYLIB")
        elif cmd[0] == "install_name_tool":
            install_name_tool_calls.append(cmd[-1])
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(install_whisper_cpp.subprocess, "run", _fake_run)

    symlink_names = {"libggml-base.0.dylib", "libggml-base.dylib"}
    monkeypatch.setattr(Path, "is_symlink", lambda self: self.name in symlink_names)

    install_whisper_cpp._macos_build_from_source()

    assert (vendor_dir / "whisper-server").read_bytes() == b"MACHO-BINARY"
    assert (vendor_dir / "libggml-base.0.13.1.dylib").read_bytes() == b"MACHO-DYLIB"
    assert (vendor_dir / "libggml-base.0.dylib").is_symlink()
    assert (vendor_dir / "libggml-base.dylib").is_symlink()
    # Only the real (non-symlink) files get install_name_tool -add_rpath —
    # symlinks share the target's inode and would error as a duplicate.
    assert sorted(install_name_tool_calls) == sorted([
        str(vendor_dir / "whisper-server"),
        str(vendor_dir / "libggml-base.0.13.1.dylib"),
    ])
    # The temp clone/build tree is cleaned up afterward.
    assert not (tmp_path / "tmproot").exists()


def test_detect_cuda_arch_empty_without_nvidia_smi(monkeypatch):
    from scripts import _lib

    def _boom(*a, **k):
        raise FileNotFoundError("nvidia-smi")

    monkeypatch.setattr(_lib.subprocess, "run", _boom)
    assert _lib.detect_cuda_arch() == ""


def test_detect_cuda_arch_reads_nvidia_smi(monkeypatch):
    from scripts import _lib

    class _R:
        returncode = 0
        stdout = "8.9\n"

    monkeypatch.setattr(_lib.subprocess, "run", lambda *a, **k: _R())
    assert _lib.detect_cuda_arch() == "89"


# --------------------------------------------------------------- download/extract hardening (#6)


def test_asset_sha256_parses_digest_field():
    from scripts import _lib

    assert _lib.asset_sha256({"digest": "sha256:ABCDEF0123"}) == "abcdef0123"


def test_asset_sha256_none_when_absent_or_unrecognised():
    from scripts import _lib

    assert _lib.asset_sha256({}) is None
    assert _lib.asset_sha256({"digest": "md5:deadbeef"}) is None


class _FakeResponse:
    def __init__(self, payload: bytes):
        import io
        self._buf = io.BytesIO(payload)
        self.headers = {"Content-Length": str(len(payload))}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, n=-1):
        return self._buf.read(n)


def test_download_writes_bytes_and_returns_matching_sha256(monkeypatch, tmp_path):
    import hashlib

    from scripts import _lib

    payload = b"hello world"
    monkeypatch.setattr(_lib.urllib.request, "urlopen", lambda url, timeout=120: _FakeResponse(payload))

    dest = tmp_path / "out.bin"
    digest = _lib.download("https://github.com/o/r/releases/download/t/asset", dest, expected_sha256=hashlib.sha256(payload).hexdigest())
    assert dest.read_bytes() == payload
    assert digest == hashlib.sha256(payload).hexdigest()


def test_download_rejects_and_removes_file_on_sha_mismatch(monkeypatch, tmp_path):
    import pytest

    from scripts import _lib

    monkeypatch.setattr(_lib.urllib.request, "urlopen", lambda url, timeout=120: _FakeResponse(b"hello world"))

    dest = tmp_path / "out.bin"
    with pytest.raises(_lib.InstallError, match="sha256 mismatch"):
        _lib.download("https://github.com/o/r/releases/download/t/asset", dest, expected_sha256="0" * 64)
    assert not dest.exists()


def test_download_skips_verification_when_no_expected_digest(monkeypatch, tmp_path):
    from scripts import _lib

    monkeypatch.setattr(_lib.urllib.request, "urlopen", lambda url, timeout=120: _FakeResponse(b"hello world"))

    dest = tmp_path / "out.bin"
    _lib.download("https://github.com/o/r/releases/download/t/asset", dest)  # no expected_sha256 -> no raise
    assert dest.read_bytes() == b"hello world"


def test_extract_zip_rejects_path_traversal_member(tmp_path):
    import zipfile

    import pytest

    from scripts import _lib

    archive = tmp_path / "evil.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("../../evil.txt", "pwned")

    dest = tmp_path / "dest"
    with pytest.raises(_lib.InstallError, match="escapes destination"):
        _lib.extract(archive, dest)


def test_extract_tar_rejects_path_traversal_member(tmp_path):
    import io
    import tarfile

    import pytest

    from scripts import _lib

    archive = tmp_path / "evil.tar.gz"
    with tarfile.open(archive, "w:gz") as tf:
        data = b"pwned"
        info = tarfile.TarInfo(name="../../evil.txt")
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))

    dest = tmp_path / "dest"
    with pytest.raises(_lib.InstallError, match="escapes destination"):
        _lib.extract(archive, dest)


def test_extract_zip_normal_member_still_works(tmp_path):
    import zipfile

    from scripts import _lib

    archive = tmp_path / "good.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("llama-server.exe", "binary-contents")

    dest = tmp_path / "dest"
    _lib.extract(archive, dest)
    assert (dest / "llama-server.exe").read_text() == "binary-contents"


def test_install_assets_extracts_flattens_and_removes_archive(monkeypatch, tmp_path):
    import io
    import zipfile

    from scripts import _lib

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("release-dir/llama-server.exe", "binary-contents")
    payload = buf.getvalue()
    monkeypatch.setattr(_lib.urllib.request, "urlopen", lambda url, timeout=120: _FakeResponse(payload))

    vendor = tmp_path / "vendor" / "llama.cpp"
    asset = {"name": "rel.zip", "browser_download_url": "https://github.com/o/r/releases/download/t/rel.zip"}
    _lib.install_assets([asset], vendor)

    assert (vendor / "llama-server.exe").read_text() == "binary-contents"
    assert not (vendor / "rel.zip").exists()
    assert not (vendor / "release-dir").exists()


def test_python_floor_matches_documented_and_ci_version():
    # The doctor's floor must not drift from what CLAUDE.md and the nightly's `[ci.nightly] python` state.
    root = Path(__file__).resolve().parent.parent
    major, minor = install_mod.MIN_PYTHON
    claude_md = (root / "CLAUDE.md").read_text(encoding="utf-8")
    assert f"Python {major}.{minor}+" in claude_md
    import tomllib

    fleet = tomllib.loads((root / ".fleet.toml").read_text(encoding="utf-8"))
    assert fleet["ci"]["nightly"]["python"] == f"{major}.{minor}"


def test_python_check_rejects_below_floor(monkeypatch):
    from collections import namedtuple

    version_info = namedtuple("version_info", "major minor micro releaselevel serial")
    monkeypatch.setattr(install_mod.sys, "version_info", version_info(3, 11, 9, "final", 0))
    check = install_mod._check_python_venv()
    assert check.status == "error"
    assert "3.12" in check.label


@pytest.mark.parametrize("url", [
    "https://github.com/ggml-org/llama.cpp/releases/download/b1/llama.zip",
    "https://objects.githubusercontent.com/github-production-release-asset/1/llama.zip",
])
def test_release_asset_url_on_a_github_host_is_accepted(url):
    from scripts import _lib

    _lib.require_release_asset_url(url)


@pytest.mark.parametrize("url", [
    "http://github.com/ggml-org/llama.cpp/releases/download/b1/llama.zip",
    "https://github.com.evil.example/llama.zip",
    "https://evilgithub.com/llama.zip",
    "https://github.com@evil.example/llama.zip",
    "https://127.0.0.1/llama.zip",
    "file:///etc/passwd",
])
def test_release_asset_url_off_github_is_refused(url):
    from scripts import _lib

    with pytest.raises(_lib.InstallError):
        _lib.require_release_asset_url(url)
