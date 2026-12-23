"""``python -m src.audio.bench kit``: a fully offline benchmark, split into base64 text parts.

The kit carries the code, the sample clips, a trimmed whisper.cpp, cuBLAS 12,
the P1000 profile's models and every Python wheel, so the other PC downloads
nothing. Each component is its own zip and its own set of parts, so one can be
left behind. ``rejoin.bat`` (assets/asr-bench-kit/) rebuilds and verifies them there.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Callable, Dict, List, Optional, Sequence, Union

from src.process.runtime_files import checked_write_path

from ...no_window import NO_WINDOW
from .artifacts import Artifact, artifacts
from .candidates import BENCH_MODELS, FASTER_WHISPER_DIR, PROJECT_ROOT, WHISPER_WEIGHTS
from .download import ArtifactError
from .fetch import FAILURES, cached

logger = logging.getLogger(__name__)

KIT_FILES = PROJECT_ROOT / "assets" / "asr-bench-kit"
PYTHONS = ("3.12", "3.13", "3.14")
PART_MB = 15.0
APP, WHISPER_CPP, CUDA_LIBS = "app", "whisper-cpp", "cuda-libs"
Q8, Q5, FASTER = "whisper-q8_0", "whisper-q5_0", "faster-whisper"
DROPPABLE = (Q8, Q5, FASTER)

_WHISPER_DEST = "app/vendor/whisper.cpp"
# What whisper-server loads from its release archive; the rest of it is other tools.
_WHISPER_FILES = ("whisper-server.exe", "whisper.dll", "ggml.dll", "ggml-base.dll", "ggml-cpu.dll",
                  "ggml-cuda.dll", "cudart64_12.dll")
# The one CUDA library both engines need. CTranslate2 failed on the cuBLAS 12.4
# the whisper.cpp archive ships (CUBLAS_STATUS_NOT_SUPPORTED on a newer GPU), so
# the pinned 12.9 wheel supplies it to both.
_CUBLAS_FILES = ("cublas64_12.dll", "cublasLt64_12.dll")
# The Visual C++ runtime the engines import, carried so the other PC installs nothing.
_VC_RUNTIME = ("msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll", "vcomp140.dll")
# 57 bytes make one 76-character base64 line, 77 bytes of text with its newline.
_LINE_RAW, _LINE_TEXT = 57, 77
_PIP_TIMEOUT_S = 900.0  # about 100 MB of wheels per Python version on a slow link
_CHUNK = 1 << 20

# A file to pack: its bytes, a path, or a member of a zip archive.
Source = Union[bytes, Path, "tuple[Path, str]"]


class KitError(RuntimeError):
    """The kit cannot be built; the message says what is missing."""


@dataclass(frozen=True)
class Component:
    name: str
    files: int
    unpacked: int
    zipped: int
    text: int
    parts: int


def raw_bytes_per_part(part_mb: float) -> int:
    """How many bytes of zip one text part of at most ``part_mb`` million bytes holds."""
    lines = int(part_mb * 1_000_000) // _LINE_TEXT
    if lines < 1:
        raise KitError(f"--part-mb {part_mb} is too small for one line of text")
    return lines * _LINE_RAW


def _pinned(item: str, cache: Path, names: Optional[Sequence[str]] = None) -> List[tuple[Artifact, Path]]:
    """The item's pinned files in the cache, downloading and verifying what is missing."""
    found = []
    for artifact in artifacts(item):
        if names is None or artifact.name in names:
            try:
                found.append((artifact, cached(cache, artifact)))
            except FAILURES as exc:
                raise KitError(f"{artifact.name}: {exc}") from exc
    return found


def _members(archive: Path, wanted: Sequence[str], dest: str) -> Dict[str, Source]:
    """``dest/<file name>`` for each wanted file of a zip, wherever it sits inside it."""
    with zipfile.ZipFile(archive) as zf:
        by_name = {PurePosixPath(member).name: member for member in zf.namelist()}
    missing = [name for name in wanted if name not in by_name]
    if missing:
        raise KitError(f"{archive.name} does not hold {', '.join(missing)}")
    return {f"{dest}/{name}": (archive, by_name[name]) for name in wanted}


def download_wheels(requirements: Path, python: str, dest: Path) -> None:
    """pip's own download of exactly the pinned wheels for one Python on 64-bit Windows."""
    cmd = [sys.executable, "-m", "pip", "download", "--no-deps", "--only-binary=:all:",
           "--platform", "win_amd64", "--implementation", "cp", "--python-version", python,
           "-r", str(requirements), "-d", str(dest)]
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, errors="replace",  # noqa: S603
                              timeout=_PIP_TIMEOUT_S, creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired as exc:
        raise KitError(f"pip download for Python {python} ran past {_PIP_TIMEOUT_S:.0f} s") from exc
    if done.returncode != 0:
        raise KitError(f"pip download for Python {python} failed: {done.stderr.strip()[-600:]}")


def _wheels(group: str, pythons: Sequence[str], work: Path) -> Dict[str, Source]:
    requirements = f"requirements-{group}.txt"
    dest = checked_write_path(work / "wheels" / group)
    for python in pythons:
        logger.info("ℹ️ %s wheels for Python %s", group, python)
        download_wheels(KIT_FILES / requirements, python, dest)
    files: Dict[str, Source] = {f"wheels/{wheel.name}": wheel for wheel in sorted(dest.glob("*.whl"))}
    files[requirements] = KIT_FILES / requirements
    return files


def _batch(name: str, pythons: Sequence[str] = ()) -> bytes:
    """A kit script with the Windows line ends cmd needs, and the kit's Python versions filled in."""
    text = (KIT_FILES / name).read_text(encoding="utf-8")
    if pythons:
        newest_first = sorted(pythons, key=lambda v: tuple(map(int, v.split("."))), reverse=True)
        pairs = ",".join("(" + v.replace(".", ",") + ")" for v in newest_first)
        text = text.replace("@PYTHONS@", " ".join(newest_first)).replace("@PYTHON_TUPLES@", pairs)
    return text.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8")


def _app(pythons: Sequence[str], work: Path) -> Dict[str, Source]:
    files: Dict[str, Source] = {"run-bench.bat": _batch("run-bench.bat", pythons)}
    for path in sorted((PROJECT_ROOT / "src").rglob("*.py")):
        files[f"app/{path.relative_to(PROJECT_ROOT).as_posix()}"] = path
    files["app/config/models.yaml"] = PROJECT_ROOT / "config" / "models.yaml"
    for path in sorted((PROJECT_ROOT / "assets" / "asr-bench-clips").iterdir()):
        files[f"app/assets/asr-bench-clips/{path.name}"] = path
    files.update(_wheels("core", pythons, work))
    return files


def _whisper_cpp(cache: Path, system_dir: Path) -> Dict[str, Source]:
    (_, archive), = _pinned("whisper-cpp", cache)
    files = _members(archive, _WHISPER_FILES, _WHISPER_DEST)
    for name in _VC_RUNTIME:
        if not (system_dir / name).is_file():
            raise KitError(f"Visual C++ runtime file not found: {system_dir / name}")
        files[f"{_WHISPER_DEST}/{name}"] = system_dir / name
    return files


def _cuda_libs(cache: Path) -> Dict[str, Source]:
    wheel = next(a.name for a in artifacts("cuda-runtime") if a.name.startswith("nvidia_cublas"))
    (_, archive), = _pinned("cuda-runtime", cache, [wheel])
    return _members(archive, _CUBLAS_FILES, _WHISPER_DEST)


def _whisper_weights(quant: str, cache: Path) -> Dict[str, Source]:
    (_, weights), = _pinned("whisper", cache, [WHISPER_WEIGHTS[quant]])
    return {f"app/models/{weights.name}": weights}


def _faster_whisper(cache: Path, model_dir: Optional[Path], pythons: Sequence[str],
                    work: Path) -> Dict[str, Source]:
    dest = f"app/{(BENCH_MODELS / FASTER_WHISPER_DIR).as_posix()}"
    if model_dir is None:
        files: Dict[str, Source] = {f"{dest}/{path.name}": path for _, path in _pinned("faster-whisper", cache)}
    else:
        missing = [n for n in ("model.bin", "config.json", "tokenizer.json") if not (model_dir / n).is_file()]
        if missing:
            raise KitError(f"{model_dir} is not a CTranslate2 Whisper model: no {', '.join(missing)}")
        files = {f"{dest}/{path.name}": path for path in sorted(model_dir.iterdir()) if path.is_file()}
    files.update(_wheels(FASTER, pythons, work))
    return files


def _zip(target: Path, files: Dict[str, Source]) -> int:
    """Write the component's zip and return the size of what is in it."""
    total = 0
    with zipfile.ZipFile(checked_write_path(target), "w", zipfile.ZIP_DEFLATED) as zf:
        for name, source in files.items():
            if isinstance(source, bytes):
                zf.writestr(name, source)
            elif isinstance(source, Path):
                zf.write(source, name)
            else:
                with zipfile.ZipFile(source[0]) as archive, archive.open(source[1]) as src, \
                        zf.open(name, "w", force_zip64=True) as dst:
                    shutil.copyfileobj(src, dst, _CHUNK)
            total += zf.getinfo(name).file_size
    return total


def split(archive: Path, name: str, parts_dir: Path, part_mb: float) -> dict:
    """Write ``archive`` as text parts; the manifest entry that rebuilds and verifies it.

    The hashes are of the decoded bytes, so a transfer that changes line ends
    does not make a good part look damaged.
    """
    size, per_part = archive.stat().st_size, raw_bytes_per_part(part_mb)
    count = max(1, -(-size // per_part))
    whole, parts = hashlib.sha256(), []
    with archive.open("rb") as fh:
        for index in range(1, count + 1):
            chunk = fh.read(per_part)
            whole.update(chunk)
            file = f"{name}.part{index:04d}-of-{count:04d}.txt"
            checked_write_path(parts_dir / file).write_bytes(base64.encodebytes(chunk))
            parts.append({"file": file, "size": len(chunk), "sha256": hashlib.sha256(chunk).hexdigest()})
    return {"name": name, "droppable": name in DROPPABLE, "size": size,
            "sha256": whole.hexdigest(), "parts": parts}


def _mb(size: int) -> str:
    return f"{size / 1e6:,.1f}"


def size_table(components: Sequence[Component]) -> str:
    """Each component's size and part count, then the totals (MB = 1,000,000 bytes)."""
    head = f"{'component':16} {'unpacked MB':>12} {'zip MB':>10} {'text MB':>10} {'parts':>6}  can be left out"
    lines = [head]
    for c in components:
        lines.append(f"{c.name:16} {_mb(c.unpacked):>12} {_mb(c.zipped):>10} {_mb(c.text):>10} "
                     f"{c.parts:>6}  {'yes' if c.name in DROPPABLE else 'no'}")
    lines.append(f"{'TOTAL':16} {_mb(sum(c.unpacked for c in components)):>12} "
                 f"{_mb(sum(c.zipped for c in components)):>10} {_mb(sum(c.text for c in components)):>10} "
                 f"{sum(c.parts for c in components):>6}")
    return "\n".join(lines) + "\n"


def _readme(components: Sequence[Component], pythons: Sequence[str]) -> str:
    text = sum(c.text for c in components)
    # Parts, one zip at a time, the unpacked kit and the venv pip fills from the wheels.
    free_gb = (text + max(c.zipped for c in components) + sum(c.unpacked for c in components)) / 1e9 + 1.5
    return (_batch("README.txt").decode("utf-8")
            .replace("@PYTHONS@", ", ".join(pythons))
            .replace("@FREE_GB@", f"{free_gb:.0f}")
            .replace("@SIZES@", size_table(components).replace("\n", "\r\n")))


def _recipes(cache: Path, system_dir: Path, pythons: Sequence[str], work: Path,
             faster_whisper_dir: Optional[Path]) -> Dict[str, Callable[[], Dict[str, Source]]]:
    return {
        APP: lambda: _app(pythons, work),
        WHISPER_CPP: lambda: _whisper_cpp(cache, system_dir),
        CUDA_LIBS: lambda: _cuda_libs(cache),
        Q8: lambda: _whisper_weights("q8_0", cache),
        Q5: lambda: _whisper_weights("q5_0", cache),
        FASTER: lambda: _faster_whisper(cache, faster_whisper_dir, pythons, work),
    }


def build(out: Path, *, cache: Path, part_mb: float = PART_MB, drop: Sequence[str] = (),
          pythons: Sequence[str] = PYTHONS, faster_whisper_dir: Optional[Path] = None,
          system_dir: Optional[Path] = None) -> List[Component]:
    """Build the kit into ``out``, which must be new or empty, and report each component."""
    if out.exists() and any(out.iterdir()):
        raise KitError(f"{out} is not empty; old parts would mix with new ones. Choose a new folder.")
    raw_bytes_per_part(part_mb)  # refuse a useless size before any download
    system_dir = system_dir or Path(os.environ.get("SystemRoot", "")) / "System32"
    work = checked_write_path(out / ".build")
    parts_dir = checked_write_path(out / "parts")
    parts_dir.mkdir(parents=True, exist_ok=True)
    work.mkdir(exist_ok=True)
    done: List[Component] = []
    manifest = []
    try:
        for name, files_of in _recipes(cache, system_dir, pythons, work, faster_whisper_dir).items():
            if name in drop:
                continue
            files = files_of()
            archive = work / f"{name}.zip"
            logger.info("ℹ️ packing %s (%d files)", name, len(files))
            unpacked = _zip(archive, files)
            entry = split(archive, name, parts_dir, part_mb)
            manifest.append(entry)
            text = sum((parts_dir / p["file"]).stat().st_size for p in entry["parts"])
            done.append(Component(name, len(files), unpacked, entry["size"], text, len(entry["parts"])))
            archive.unlink()
    except (OSError, ArtifactError, zipfile.BadZipFile) as exc:
        raise KitError(str(exc)) from exc
    finally:
        shutil.rmtree(work, ignore_errors=True)
    checked_write_path(out / "manifest.json").write_text(json.dumps({"components": manifest}, indent=1), encoding="utf-8")
    checked_write_path(out / "rejoin.bat").write_bytes(_batch("rejoin.bat"))
    checked_write_path(out / "rejoin.ps1").write_bytes(_batch("rejoin.ps1"))
    checked_write_path(out / "README.txt").write_bytes(_readme(done, pythons).encode("utf-8"))
    sys.stdout.write(size_table(done))
    logger.info("✅ kit in %s: %s MB of text in %d parts", out, _mb(sum(c.text for c in done)),
                sum(c.parts for c in done))
    return done
