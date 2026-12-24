"""Get the benchmark's files: ``fetch`` downloads them, ``bundle`` carries them to another PC.

``python -m src.audio.bench fetch [item ...]`` puts each item under the root's
``models/`` (whisper.cpp weights, beside the shipped one), ``models/bench/`` or
``vendor/``. ``bundle --out DIR`` downloads the same pinned files into one folder
to copy to a PC that cannot download, where ``fetch --from DIR`` installs them.
An item already there is skipped, and no installed file is deleted or
overwritten. Python packages are not installed here: docs/asr-benchmark.md.
"""

from __future__ import annotations

import logging
import shutil
import tarfile
import zipfile
from pathlib import Path
from typing import List, Optional

import httpx

from src.process.runtime_files import checked_write_path

from .artifacts import (
    ALL_ITEMS,
    BENCH_MODELS,
    MODEL_ITEMS,
    WHEEL_ITEMS,
    Artifact,
    artifacts,
    python_versions,
    this_python,
)
from .download import ArtifactError, WrongSize, download, verify

logger = logging.getLogger(__name__)

FAILURES = (ArtifactError, httpx.HTTPError, OSError, tarfile.TarError, zipfile.BadZipFile)


def items() -> List[str]:
    return list(ALL_ITEMS)


def _installed(root: Path, artifact: Artifact) -> bool:
    """Whether the file is in place; :class:`WrongSize` for one that is there but cut short."""
    target = root / artifact.target
    if artifact.unpacks:
        return all((target / name).is_file() for name in artifact.unpacks)
    if not target.is_file():
        return False
    size = target.stat().st_size
    if size != artifact.size:
        raise WrongSize(f"wrong size: {target} is {size:,} bytes, expected {artifact.size:,}; "
                        f"move it aside and run this again")
    return True


def _unpack(archive: Path, target: Path, artifact: Artifact) -> None:
    """Extract beside ``target`` and rename into place, so an interrupted run leaves no half folder."""
    if target.is_dir() and any(target.iterdir()):
        raise ArtifactError(f"{target} is there but incomplete; move it aside and run this again")
    staging = checked_write_path(target.with_name(target.name + ".unpack"))
    shutil.rmtree(staging, ignore_errors=True)  # left by an interrupted unpack
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as zf:
            # security-exempt: the archive passed its pinned SHA-256 check before it is unpacked
            zf.extractall(staging)
    else:
        with tarfile.open(archive, "r:bz2") as tar:
            # security-exempt: the archive passed its pinned SHA-256 check before it is unpacked
            tar.extractall(staging, filter="data")
    # The wanted files sit in the archive's own folder, whatever it is called.
    found = next(staging.rglob(artifact.unpacks[0]), None)
    if found is None:
        raise ArtifactError(f"{archive.name} does not hold {artifact.unpacks[0]}")
    if target.is_dir():
        target.rmdir()
    found.parent.rename(checked_write_path(target))
    shutil.rmtree(staging, ignore_errors=True)


def _from_bundle(root: Path, artifact: Artifact, source: Path) -> None:
    file = source / artifact.name
    if not file.is_file():
        raise ArtifactError(f"not in the bundle folder: {file}")
    verify(file, artifact, str(file))
    target = checked_write_path(root / artifact.target)
    target.parent.mkdir(parents=True, exist_ok=True)
    if artifact.unpacks:
        _unpack(file, target, artifact)
        return
    partial = checked_write_path(target.with_name(target.name + ".part"))
    shutil.copyfile(file, partial)
    partial.replace(target)


def _have(file: Path, artifact: Artifact) -> bool:
    """Whether a file an earlier run left behind passes; a bad one is downloaded again."""
    if not file.is_file():
        return False
    try:
        verify(file, artifact, str(file))
    except ArtifactError as exc:
        logger.warning("⚠️ %s; downloading it again", exc)
        return False
    return True


def cached(folder: Path, artifact: Artifact) -> Path:
    """The pinned file inside ``folder``, downloaded unless one there already passes."""
    file = checked_write_path(folder / artifact.name)
    if not _have(file, artifact):
        download(artifact, file)
    return file


def _from_network(root: Path, artifact: Artifact) -> None:
    target = checked_write_path(root / artifact.target)
    if not artifact.unpacks:
        download(artifact, target)
        return
    archive = checked_write_path(root / BENCH_MODELS / artifact.name)
    if not _have(archive, artifact):
        download(artifact, archive)
    target.parent.mkdir(parents=True, exist_ok=True)
    _unpack(archive, target, artifact)
    archive.unlink()


def _selection(names: Optional[List[str]], default: tuple[str, ...],
               python: Optional[str]) -> Optional[List[str]]:
    """The items to act on, or None (already logged) when the request cannot be met."""
    unknown = [n for n in names or [] if n not in ALL_ITEMS]
    if unknown:
        logger.error("❌ unknown item(s) %s; choose from %s", unknown, ", ".join(ALL_ITEMS))
        return None
    selected = list(names or default)
    if "sherpa-wheel" in selected and not artifacts("sherpa-wheel", python):
        logger.error("❌ no pinned CUDA wheel for Python %s; pinned: %s",
                     python or this_python(), ", ".join(python_versions()))
        return None
    return selected


def fetch(root: Path, names: Optional[List[str]] = None, *, source: Optional[Path] = None,
          python: Optional[str] = None) -> int:
    """Install ``names``; 0 when every one is there afterwards.

    Without ``source`` the files are downloaded and the default is the models.
    With ``source`` (a bundle folder) nothing is downloaded and the default is everything.
    """
    if source is not None and not source.is_dir():
        logger.error("❌ bundle folder not found: %s", source)
        return 2
    selected = _selection(names, MODEL_ITEMS if source is None else ALL_ITEMS, python)
    if selected is None:
        return 2
    failed = 0
    wheels: List[Path] = []
    for name in selected:
        try:
            for artifact in artifacts(name, python):
                if name in WHEEL_ITEMS:
                    wheels.append(root / artifact.target)
                if _installed(root, artifact):
                    logger.info("ℹ️ %s already there", artifact.target)
                    continue
                if source is None:
                    _from_network(root, artifact)
                else:
                    _from_bundle(root, artifact, source)
                logger.info("✅ %s", artifact.target)
        except FAILURES as exc:
            logger.error("❌ %s: %s", name, exc)
            failed += 1
    if wheels and not failed:
        logger.info("ℹ️ install the wheels with: python -m pip install --no-index %s",
                    " ".join(f'"{wheel}"' for wheel in wheels))
    return 1 if failed else 0


def bundle(out: Path, names: Optional[List[str]] = None, *, python: Optional[str] = None) -> int:
    """Download everything (or ``names``) into ``out`` for ``fetch --from``; 0 when all of it is there."""
    selected = _selection(names, ALL_ITEMS, python)
    if selected is None:
        return 2
    failed = 0
    for name in selected:
        try:
            for artifact in artifacts(name, python):
                logger.info("✅ %s", cached(out, artifact))
        except FAILURES as exc:
            logger.error("❌ %s: %s", name, exc)
            failed += 1
    if not failed:
        logger.info("ℹ️ copy %s to the other PC, then: python -m src.audio.bench fetch --from <that folder>", out)
    return 1 if failed else 0
