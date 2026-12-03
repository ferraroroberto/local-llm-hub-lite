"""Named candidate sets for one kind of GPU, with the free VRAM each CUDA row needs.

``p1000`` is a Quadro P1000 (Pascal, 4 GB): no float16 rows, because Pascal has
no fast fp16 path, and no sherpa-onnx rows, which cost far more to carry than
the others (docs/asr-benchmark.md).
"""

from __future__ import annotations

from typing import Dict, Optional

# candidate id -> free VRAM in MiB the row needs before it starts (None: a CPU row).
# Each floor is the VRAM rise measured for that engine on this model, plus about 300 MiB.
PROFILES: Dict[str, Dict[str, Optional[int]]] = {
    "p1000": {
        "whisper-turbo-q8_0-cuda": 1600,
        "whisper-turbo-q8_0-cpu": None,
        "whisper-turbo-q5_0-cuda": 1300,
        "whisper-turbo-q5_0-cpu": None,
        "faster-whisper-turbo-int8-cuda": 1700,
        "faster-whisper-turbo-int8-cpu": None,
    },
}
