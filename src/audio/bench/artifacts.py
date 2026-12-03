"""Every file the benchmark downloads or carries to another PC: its URL, size and SHA-256.

The pins let a block page, a truncated copy or a changed upload fail by name
instead of being saved as a model. ``fetch``, ``bundle`` and ``fetch --from``
read the same list, so what a bundle holds is what a download would have got.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

from .candidates import (
    BENCH_MODELS,
    FASTER_WHISPER_DIR,
    SHERPA_DIR,
    SHERPA_LATENCIES,
    WHISPER_WEIGHTS,
)

_HF = "https://huggingface.co/{repo}/resolve/{revision}/{path}"
_WHISPER_REPO = ("ggerganov/whisper.cpp", "5359861c739e955e79d9a303bcbc70fb988958b1")
_FASTER_WHISPER_REPO = ("mobiuslabsgmbh/faster-whisper-large-v3-turbo", "0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf")
_WHEEL_REPO = ("csukuangfj2/sherpa-onnx-wheels", "c9f5ed2cf4b2663d23f4e93ab7f642b176dc62e3")
_SHERPA_RELEASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/{name}"

# The release scripts/install_whisper_cpp.py pins; a test keeps the two equal.
WHISPER_CPP_URL = ("https://github.com/ggml-org/whisper.cpp/releases/download/v1.8.6/"
                   "whisper-cublas-12.4.0-bin-x64.zip")
WHISPER_CPP_DIR = Path("vendor") / "whisper.cpp"
WHEELS_DIR = BENCH_MODELS / "wheels"

# size, sha256
_WHISPER_PINS = {
    "f16": (1624555275, "1fc70f774d38eb169993ac391eea357ef47c88757ef72ee5943879b7e8e2bc69"),
    "q8_0": (874188075, "317eb69c11673c9de1e1f0d459b253999804ec71ac4c23c17ecf5fbe24e259a1"),
    "q5_0": (574041195, "394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2"),
}
_SHERPA_PINS = {
    "560ms": (501360769, "dd2c2698f102eafbf0ee54bdfd7cd842ec00fa6cf2475cbbb048887f794ff52e"),
    "240ms": (501358456, "dead05a9149f6f02d373f3eb4553c74af4f189ff74889b5e210b35ca102655da"),
    "1120ms": (501356335, "4788229a6dd03be33f8243ccee48e33a8d15df7b448cb99150b0ccddd1b02d74"),
}
_FASTER_WHISPER_PINS: Dict[str, tuple[int, str]] = {
    "config.json": (2263, "b0253ea6c0d3bea6b1e19e91a02acfd3b53f4467362efcb5a3e6b16c9b3a9b7e"),
    "model.bin": (1617884929, "e76620f83d5f5b69efd3d87e3dc180c1bd21df9fbebacfd4335e5e1efcc018da"),
    "preprocessor_config.json": (340, "7ccc62c6f2765af1f3b46c00c9b5894426835a05021c8b9c01eecb6dfb542711"),
    "tokenizer.json": (2710337, "297b13372ac43916285644fb9687add3cc62ee2a1adb60da3dc25cc94c1871fd"),
    "vocabulary.json": (1068114, "c69260f2ab26d659b7c398f9a2b2b48ed0df16c3b47d7326782fd9cba71690c1"),
}
# sherpa-onnx 2.0.1+cuda12.cudnn9 for 64-bit Windows, one wheel per Python version.
_WHEEL_PINS = {
    "3.12": (201645092, "054018f0f9faba420d7be1f3cc6278ab5d0c7c767ae597775fbdd9a6a62a9fed"),
    "3.13": (201645175, "21b5bd9166b225f6e8209451fba6d058ff5a74220bb09b992a214a6742a000bc"),
    "3.14": (204604702, "9f2e2582986477748cb2ae3ebe58a9859563f00d12ccd907c321621de864f28f"),
}

# The CUDA 12 runtime and cuDNN 9 libraries both CUDA engines load, from NVIDIA's PyPI wheels.
# cuDNN stays on 9.10: 9.11 removed Pascal, the target's GPU architecture.
# file, folder on files.pythonhosted.org, size, sha256
_CUDA_RUNTIME_PINS = (
    ("nvidia_cudnn_cu12-9.10.2.21-py3-none-win_amd64.whl",
     "3d/90/0bd6e586701b3a890fd38aa71c387dab4883d619d6e5ad912ccbd05bfd67/",
     692992268, "c6288de7d63e6cf62988f0923f96dc339cea362decb1bf5b3141883392a7d65e"),
    ("nvidia_cublas_cu12-12.9.2.10-py3-none-win_amd64.whl",
     "20/e2/fc9a0e985249d873150276d5afb02e39a66817fedbf1a385724393e505ed/",
     553162896, "623f43027d40d44ceadf0043f002bd25cf353e8f13ce90b9a87057019f560661"),
    ("nvidia_cufft_cu12-11.4.1.4-py3-none-win_amd64.whl",
     "20/ee/29955203338515b940bd4f60ffdbc073428f25ef9bfbce44c9a066aedc5c/",
     200067309, "8e5bfaac795e93f80611f807d42844e8e27e340e0cde270dcb6c65386d795b80"),
    ("nvidia_cuda_runtime_cu12-12.9.79-py3-none-win_amd64.whl",
     "59/df/e7c3a360be4f7b93cee39271b792669baeb3846c58a4df6dfcf187a7ffab/",
     3591604, "8e018af8fa02363876860388bd10ccb89eb9ab8fb0aa749aaf58430a9f7c4891"),
    ("nvidia_cuda_nvrtc_cu12-12.9.86-py3-none-win_amd64.whl",
     "52/de/823919be3b9d0ccbf1f784035423c5f18f4267fb0123558d58b813c6ec86/",
     76408187, "72972ebdcf504d69462d3bcd67e7b81edd25d0fb85a2c46d3ea3517666636349"),
    ("nvidia_nvjitlink_cu12-12.9.86-py3-none-win_amd64.whl",
     "dd/7e/2eecb277d8a98184d881fb98a738363fd4f14577a4d2d7f8264266e82623/",
     35584936, "cc6fcec260ca843c10e34c936921a1c426b351753587fdd638e8cff7b16bb9db"),
)

# What the download-only `fetch` gets by default. The other three are what a PC
# normally installs itself (pip, scripts/install_whisper_cpp.py) and a bundle carries.
MODEL_ITEMS = ("whisper", *(f"sherpa-{latency}" for latency in SHERPA_LATENCIES), "faster-whisper")
WHEEL_ITEMS = ("sherpa-wheel", "cuda-runtime")
ALL_ITEMS = (*MODEL_ITEMS, "whisper-cpp", *WHEEL_ITEMS)


@dataclass(frozen=True)
class Artifact:
    name: str                  # path inside a bundle folder
    url: str
    size: int
    sha256: str
    target: Path               # relative to the root: the file, or the folder an archive fills
    unpacks: tuple[str, ...] = ()   # for an archive: the files that prove it is unpacked


def wheel_name(python: str) -> str:
    tag = "cp" + python.replace(".", "")
    return f"sherpa_onnx-2.0.1+cuda12.cudnn9-{tag}-{tag}-win_amd64.whl"


def python_versions() -> List[str]:
    return list(_WHEEL_PINS)


def this_python() -> str:
    return f"{sys.version_info.major}.{sys.version_info.minor}"


def _hf(repo: tuple[str, str], path: str) -> str:
    return _HF.format(repo=repo[0], revision=repo[1], path=path)


def _whisper() -> List[Artifact]:
    return [Artifact(name, _hf(_WHISPER_REPO, name), *_WHISPER_PINS[quant], Path("models") / name)
            for quant, name in WHISPER_WEIGHTS.items()]


def _sherpa(latency: str) -> List[Artifact]:
    folder = SHERPA_DIR.format(latency=latency)
    archive = f"{folder}.tar.bz2"
    return [Artifact(archive, _SHERPA_RELEASE.format(name=archive), *_SHERPA_PINS[latency],
                     BENCH_MODELS / folder,
                     ("tokens.txt", "encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx"))]


def _faster_whisper() -> List[Artifact]:
    return [Artifact(f"{FASTER_WHISPER_DIR}/{name}", _hf(_FASTER_WHISPER_REPO, name), size, sha256,
                     BENCH_MODELS / FASTER_WHISPER_DIR / name)
            for name, (size, sha256) in _FASTER_WHISPER_PINS.items()]


def _wheel(python: str) -> List[Artifact]:
    if python not in _WHEEL_PINS:
        return []
    name = wheel_name(python)
    url = _hf(_WHEEL_REPO, "cuda/2.0.1/" + name.replace("+", "%2B"))
    return [Artifact(name, url, *_WHEEL_PINS[python], WHEELS_DIR / name)]


def _cuda_runtime() -> List[Artifact]:
    return [Artifact(name, f"https://files.pythonhosted.org/packages/{folder}{name}", size, sha256,
                     WHEELS_DIR / name)
            for name, folder, size, sha256 in _CUDA_RUNTIME_PINS]


def artifacts(item: str, python: Optional[str] = None) -> List[Artifact]:
    """The files of one item; ``python`` picks the wheel (default: this interpreter's version).

    An empty list means there is no pinned CUDA wheel for that Python.
    """
    if item == "whisper":
        return _whisper()
    if item.startswith("sherpa-") and item.removeprefix("sherpa-") in SHERPA_LATENCIES:
        return _sherpa(item.removeprefix("sherpa-"))
    if item == "faster-whisper":
        return _faster_whisper()
    if item == "whisper-cpp":
        return [Artifact(WHISPER_CPP_URL.rsplit("/", 1)[1], WHISPER_CPP_URL, 459828315,
                         "63b70c91fe2fd7449865c45f6422ab628439eacc6985d8309c77bfb65cc68a19",
                         WHISPER_CPP_DIR, ("whisper-server.exe",))]
    if item == "sherpa-wheel":
        return _wheel(python or this_python())
    if item == "cuda-runtime":
        return _cuda_runtime()
    raise KeyError(item)
