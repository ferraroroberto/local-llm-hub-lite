"""Shared helpers for the vendor-binary install scripts.

``install_llama_cpp.py`` and ``install_whisper_cpp.py`` both download a
GitHub release archive, extract it into a ``vendor/`` directory, and
collapse a single-subdir extraction, sharing this module so a fix to the
download/extract/flatten logic lands once for both scripts.

Not a package ``__init__`` — a plain sibling module. Each install script
inserts its own directory onto ``sys.path`` before importing this (works
whether the script runs directly as ``python scripts/install_*.py`` or is
imported as ``scripts.install_*`` from ``src/install.py``'s admin "Fix"
dispatch).
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path
from typing import List, Optional
from urllib.parse import urlsplit

_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from src.no_window import NO_WINDOW  # noqa: E402
from src.process.runtime_files import checked_write_path  # noqa: E402

log = logging.getLogger(__name__)


class InstallError(RuntimeError):
    pass


def detect_cuda_arch() -> str:
    """The host GPU's CUDA compute capability as a bare arch (e.g. ``61`` for a
    GTX 1070's sm_61), from ``nvidia-smi --query-gpu=compute_cap``. Empty string
    if nvidia-smi is absent/unreadable — the caller supplies a default. Used by
    the Linux from-source build hints, where the vendored-release path
    upstream ships for Windows/macOS has no Linux equivalent.
    """
    try:
        r = subprocess.run(
            ["nvidia-smi", "--query-gpu=compute_cap", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=10, creationflags=NO_WINDOW,
        )
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip().splitlines()[0].strip().replace(".", "")
    except Exception:  # noqa: BLE001 — best-effort probe
        pass
    return ""


def asset_sha256(asset: dict) -> Optional[str]:
    """Extract the expected sha256 from a GitHub release asset's ``digest``
    field (``"sha256:<hex>"``), if the API returned one. Older assets (or a
    GitHub Enterprise instance that hasn't backfilled digests) omit it —
    callers treat ``None`` as "nothing to verify against" rather than an
    error, since this is a hardening check, not a hard requirement."""
    digest = (asset or {}).get("digest") or ""
    prefix = "sha256:"
    if digest.lower().startswith(prefix):
        return digest[len(prefix):].strip().lower()
    return None


def _sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


# Hosts a GitHub release asset is served from; the API names the URL, so it is checked before fetching.
_RELEASE_ASSET_HOSTS = ("github.com", "githubusercontent.com")


def require_release_asset_url(url: str) -> None:
    """Raise unless ``url`` is an https link on a GitHub release-asset host."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    on_github = any(host == h or host.endswith("." + h) for h in _RELEASE_ASSET_HOSTS)
    if parts.scheme != "https" or parts.username is not None or not on_github:
        raise InstallError(f"refusing to download from a non-GitHub release URL: {parts.scheme}://{host}")


def download(url: str, dest: Path, *, expected_sha256: Optional[str] = None) -> str:
    """Download ``url`` to ``dest``, returning the sha256 of the bytes written.

    When ``expected_sha256`` is given (from :func:`asset_sha256`), the
    downloaded file is verified against it and removed + rejected on a
    mismatch — a corrupted or tampered download must never reach ``extract()``.
    """
    require_release_asset_url(url)
    out = checked_write_path(dest)
    out.parent.mkdir(parents=True, exist_ok=True)
    log.info("downloading %s", url)
    log.info("       -> %s", out)
    # security-exempt: `url` passed require_release_asset_url above (https on a GitHub release host) and the bytes are checked against the release digest below when the release lists one; urllib keeps the user's proxy settings, which safe_outbound ignores
    with urllib.request.urlopen(url, timeout=120) as r:
        total = int(r.headers.get("Content-Length", 0))
        seen = 0
        next_report = 0
        with out.open("wb") as f:
            while True:
                chunk = r.read(1024 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                seen += len(chunk)
                if total and seen >= next_report:
                    pct = 100 * seen / total
                    log.info("  %6.1f / %6.1f MB (%5.1f%%)", seen/1_048_576, total/1_048_576, pct)
                    next_report = seen + total // 20
    log.info("  done: %.1f MB", seen/1_048_576)

    digest = _sha256_of(out)
    log.info("  sha256: %s", digest)
    if expected_sha256 is not None and not hmac.compare_digest(digest, expected_sha256):
        out.unlink(missing_ok=True)
        raise InstallError(
            f"sha256 mismatch for {out.name}: expected {expected_sha256}, got {digest}"
        )
    return digest


def _reject_unsafe_members(names: List[str], dest_dir: Path) -> None:
    """Raise if any archive member would extract outside ``dest_dir``.

    Belt-and-suspenders on top of the stdlib's own member-path handling
    (``zipfile`` sanitises ``..``/drive components; ``tarfile``'s
    ``filter="data"`` does likewise for tar) — resolves each member's
    target path and confirms it stays under ``dest_dir``.
    """
    dest_resolved = dest_dir.resolve()
    for name in names:
        target = (dest_dir / name).resolve()
        if target != dest_resolved and dest_resolved not in target.parents:
            raise InstallError(f"archive member escapes destination: {name!r}")


def extract(archive: Path, dest_dir: Path) -> None:
    out_dir = checked_write_path(dest_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    log.info("extracting %s -> %s", archive.name, out_dir)
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as zf:
            _reject_unsafe_members(zf.namelist(), out_dir)
            # security-exempt: a release file whose SHA-256 was checked, and every member is checked one line up
            zf.extractall(out_dir)
    elif archive.name.endswith(".tar.gz"):
        with tarfile.open(archive, "r:gz") as tf:
            _reject_unsafe_members(tf.getnames(), out_dir)
            # filter="data": rejects absolute paths, `..` traversal, device
            # files, and symlinks/hardlinks that escape dest_dir. Required
            # explicitly on 3.12/3.13 (unfiltered extraction warns); becomes
            # the stdlib default in 3.14.
            # security-exempt: a release file whose SHA-256 was checked, and every member is checked above
            tf.extractall(out_dir, filter="data")
    else:
        raise InstallError(f"unknown archive type: {archive}")


def flatten_if_nested(target: Path) -> None:
    """Some releases extract into a single subdir; collapse it into target."""
    out_dir = checked_write_path(target)
    entries = [p for p in out_dir.iterdir() if not p.name.startswith(".")]
    if len(entries) == 1 and entries[0].is_dir():
        inner = entries[0]
        for child in inner.iterdir():
            shutil.move(str(child), str(out_dir / child.name))
        inner.rmdir()


def install_assets(assets: List[dict], vendor_dir: Path) -> None:
    """Download each release asset into ``vendor_dir``, extract it, delete the
    archive, then collapse a single-subdir extraction."""
    out_dir = checked_write_path(vendor_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for a in assets:
        archive = out_dir / a["name"]
        if not archive.exists():
            download(a["browser_download_url"], archive, expected_sha256=asset_sha256(a))
        extract(archive, out_dir)
        archive.unlink(missing_ok=True)
    flatten_if_nested(out_dir)


def flatten_nested_bin(vendor_dir: Path, binary_name: str) -> None:
    """Lift a nested ``bin/``-style directory holding ``binary_name`` up into
    ``vendor_dir``, so sibling files (DLLs, configs) travel with it.

    Some release archives put the server binary a level or two down (e.g.
    ``build/bin/``) instead of at the archive root. Finds the binary via
    ``rglob``, then moves every sibling in its parent directory up into
    ``vendor_dir``, overwriting an existing file/dir of the same name.
    """
    out_dir = checked_write_path(vendor_dir)
    for candidate in out_dir.rglob(binary_name):
        src_dir = candidate.parent
        if src_dir == out_dir:
            return
        log.info("flattening %s -> %s", src_dir, out_dir)
        for child in list(src_dir.iterdir()):
            target = out_dir / child.name
            if target.exists():
                if target.is_dir():
                    shutil.rmtree(target)
                else:
                    target.unlink()
            shutil.move(str(child), str(target))
        return
