# Speech-to-text benchmark for a 4 GB Pascal GPU

`python -m src.audio.bench` measures every speech-to-text candidate installed on a PC, on the same clips, and writes one Markdown table. It exists to pick the transcription engine for a PC whose only GPU is a Quadro P1000 (4 GB, Pascal, compute capability 6.1). Numbers mean something only for the machine they were measured on, so the table names that machine's CPU, RAM and GPU. The committed roster keeps Nemotron ASR as the transcription role's target; the P1000 PC sets its own pick in its machine-local overlay ([Results](#results)).

## Candidates

| Id | Engine | Device | Kind | Files under the root |
| --- | --- | --- | --- | --- |
| `nemotron-asr` | Foundry Local, the registry's `nemotron_asr` row | CPU | streaming | the Foundry model cache (docs/foundry-local.md) |
| `parakeet-asr` | Foundry Local, the registry's `parakeet_asr` row | CPU | offline | the Foundry model cache |
| `parakeet-unified-{240,560,1120}ms-{cpu,cuda}` | sherpa-onnx, `nvidia/parakeet-unified-en-0.6b` int8 streaming exports | CPU or CUDA | streaming | `models/bench/sherpa-onnx-nemo-parakeet-unified-en-0.6b-int8-streaming-<chunk>/` |
| `whisper-turbo-{f16,q8_0,q5_0}-{cuda,cpu}` | whisper.cpp `whisper-server`, large-v3-turbo | CUDA or CPU (`-ng`) | offline | `vendor/whisper.cpp/`, `models/ggml-large-v3-turbo*.bin` |
| `faster-whisper-turbo-int8-{cuda,cpu}` | faster-whisper (CTranslate2), large-v3-turbo int8 | CUDA or CPU | offline | `models/bench/faster-whisper-large-v3-turbo/` |

What is known about each before any measurement:

- **Foundry rows.** Both registry variants are CPU builds (`-generic-cpu`), so they never touch the GPU. Nemotron is today's default.
- **Parakeet Unified (sherpa-onnx).** The model card is [nvidia/parakeet-unified-en-0.6b](https://huggingface.co/nvidia/parakeet-unified-en-0.6b). sherpa-onnx exports it at three chunk sizes ([export scripts](https://github.com/k2-fsa/sherpa-onnx/blob/master/scripts/nemo/parakeet-unified-en-0.6b/README.md)), published as about 500 MB archives in its [`asr-models` release](https://github.com/k2-fsa/sherpa-onnx/releases/tag/asr-models). `OnlineRecognizer` recognises the export from the decoder's `streaming_model_type` metadata, so it loads with the ordinary transducer call. sherpa-onnx 2.0.2 is the first release with the fix to its buffered streaming (its changelog). The CPU wheel on PyPI is newer than that. The newest Windows CUDA wheel, `2.0.1+cuda12.cudnn9` ([wheel index](https://k2-fsa.github.io/sherpa/onnx/cuda.html)), is older, and installing it replaces the CPU wheel, so every sherpa-onnx row runs without that fix: a 240 ms row with a high word error rate or an empty transcript may be the build rather than the model. Its documentation does not say whether its ONNX Runtime has Pascal kernels. The run shows it: sherpa-onnx only logs a CUDA failure and carries on with the CPU, so a row whose log says so reads `failed` with the missing library, and a CUDA row whose GPU memory does not rise is marked `no VRAM rise: ran on the CPU`. On the P1000 these exports fail on CUDA ([Results](#results)). The streaming variants trade accuracy for delay: 240 ms is the most responsive, 1120 ms the most accurate. The run starts with 560 ms.
- **whisper.cpp.** The hub installs whisper.cpp's CUDA 12 Windows build (`scripts/install_whisper_cpp.py`). CUDA 12 still supports Pascal (CUDA 13 dropped it). The quantized `q5_0` and `q8_0` weights come from [ggerganov/whisper.cpp](https://huggingface.co/ggerganov/whisper.cpp). All three weight files fit in 4 GB with room to spare. The server runs with the registry's `whisper` row arguments, so the measured decoder carries the same anti-hallucination settings the hub serves.
- **faster-whisper.** CTranslate2 runs int8 on compute capability 6.1, but float16 needs 7.0 or newer ([CTranslate2 quantization](https://opennmt.net/CTranslate2/quantization.html)), so int8 is the only GPU type the benchmark uses. The benchmark hands it the clip's samples rather than the file, because faster-whisper's own decoding fails with the current PyAV release. The weights are [mobiuslabsgmbh/faster-whisper-large-v3-turbo](https://huggingface.co/mobiuslabsgmbh/faster-whisper-large-v3-turbo), the repo faster-whisper itself maps `large-v3-turbo` to.

## The P1000 profile

`run --profile p1000` keeps the rows that suit a Pascal GPU with 4 GB: whisper.cpp turbo `q8_0` and `q5_0`, and faster-whisper turbo int8, each on CUDA and on the CPU. It leaves out the float16 weights (Pascal has no fast fp16 path) and the sherpa-onnx rows. Before a CUDA row starts, the free VRAM is read from `nvidia-smi`; a row that needs more than is free reads `skipped (vram)` with both numbers and no measurement. A free amount that cannot be read does not skip the row: it runs, and its note says the check did not happen. The floor for each row is in `src/audio/bench/profiles.py`.

## CUDA libraries

Both CUDA engines in Python (sherpa-onnx and faster-whisper) need the CUDA 12 runtime and cuDNN 9, which a CUDA 13 toolkit or a bare driver does not provide. They come from NVIDIA's PyPI wheels, and the benchmark puts those, then `vendor/whisper.cpp/`, on the `PATH` of the engine it starts, so nothing is installed system-wide. cuDNN stays on 9.10: [9.11 removed Pascal](https://docs.nvidia.com/deeplearning/cudnn/backend/latest/release-notes.html), the P1000's architecture. The whisper.cpp rows use the libraries shipped beside `whisper-server`.

faster-whisper on its own needs less: with CTranslate2 4.9.1, int8 Whisper loads cuBLAS and neither cuDNN nor cuFFT. Its Windows library holds native Pascal code (`sm_60`, `sm_61`). whisper.cpp 1.8.6's holds `sm_52` code and PTX, which the driver compiles for Pascal at the first start, so that cold load can be slower than later ones.

## What the table reports

A table measured on a machine without a P1000 starts with a line calling it a smoke test.

| Column | Meaning |
| --- | --- |
| Cold load (s) | From spawning the engine to its first ready answer (`/health` 200, or the runner's ready line). Includes reading the weights from disk. |
| Warm RTF | Processing time over audio time, summed over every clip, after one warm-up transcription that is not counted. Below 1 is faster than real time. |
| EOU finalize (s) | Streaming engines run in-process only (sherpa-onnx): the mean time from the end of the audio to the final text, which is the compute part of the end-of-utterance delay. A live stream adds the export's chunk latency on top. `n/a` for offline engines; `—` for the Foundry streaming row, which is measured through its HTTP worker, which does not expose that point. |
| WER | Word error rate against the clips' reference transcripts, after lowercasing and dropping punctuation. Numbers written as digits and as words count as different, so write references the way the engines tend to. |
| CPU (cores) | Mean CPU use of the engine's process tree during transcription, in cores (2.00 is two cores busy). |
| Peak RAM (MB) | Peak resident memory of the engine's process tree, load included. |
| GPU util (%) | Mean whole-GPU utilisation during transcription. |
| VRAM rise (MB) | Peak GPU memory in use minus a reading taken just before the engine started. Windows does not report per-process GPU memory, so anything else using the GPU at the time moves it. |

A candidate that is not installed reads `not installed` with the reason, and one that fails reads `failed` with the error. Neither has a number in any column.

## How it runs

Each candidate runs alone, one after another, so no two engines compete for the CPU or the GPU. Each is a process the benchmark spawns itself on a free loopback port that no registry row uses: `whisper-server`, the Foundry worker (on a scratch copy of this PC's merged registry with only its row enabled, in a temporary folder), or `python -m src.audio.bench.runner` for sherpa-onnx and faster-whisper. The benchmark stops only the processes it started; the hub and its backends keep running. When a live backend holds the GPU, its memory is part of the baseline, and its load can slow the candidate, so stop the hub first for clean GPU numbers.

## Clips

Clips are 16 kHz mono 16-bit PCM WAV files in one folder, each with an optional reference transcript beside it (`call.wav`, `call.txt`). Other formats are refused, with the ffmpeg command that converts them. `run` without a folder, or with one that is missing or empty, says so.

`assets/asr-bench-clips/` holds four public-domain clips with their transcripts, about 26 seconds in all, so a first run works with no recordings of your own:

- `jfk.wav`: from John F. Kennedy's 1961 inaugural address, a US government work, as [whisper.cpp ships it](https://github.com/ggml-org/whisper.cpp/tree/v1.8.6/samples).
- `lj005-0133.wav`, `lj007-0048.wav`, `lj036-0043.wav`: from the [LJ Speech dataset](https://keithito.com/LJ-Speech-Dataset/), which is in the public domain, resampled to 16 kHz.

They check that the engines work; they are too few and too clean to choose one. To measure your own, put recordings and their transcripts in a folder such as `data\asr-bench\clips` (`data/` is gitignored) and point `--clips` at it. To convert one: `ffmpeg -i in.m4a -ar 16000 -ac 1 -c:a pcm_s16le data\asr-bench\clips\in.wav`.

## Run it on the P1000 PC

From the repo root in PowerShell:

```powershell
# The hub's own requirements, then whisper-server if `src.install --fix` has not put it there already.
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts\install_whisper_cpp.py
# Python packages the hub itself never imports: sherpa-onnx's CUDA build, faster-whisper, and the CUDA libraries.
.\.venv\Scripts\python.exe -m pip install "sherpa-onnx==2.0.1+cuda12.cudnn9" -f https://k2-fsa.github.io/sherpa/onnx/cuda.html
.\.venv\Scripts\python.exe -m pip install faster-whisper
.\.venv\Scripts\python.exe -m pip install nvidia-cudnn-cu12==9.10.2.21 nvidia-cublas-cu12==12.9.2.10 nvidia-cufft-cu12==11.4.1.4 nvidia-cuda-runtime-cu12==12.9.79
# The benchmark models: whisper f16/q8_0/q5_0, the three Parakeet Unified exports, faster-whisper turbo.
.\.venv\Scripts\python.exe -m src.audio.bench fetch
# What is installed here, and why the rest is not.
.\.venv\Scripts\python.exe -m src.audio.bench list
# A first run on the shipped samples, then your own recordings.
.\.venv\Scripts\python.exe -m src.audio.bench run --clips assets\asr-bench-clips --out data\asr-bench\table.md --transcripts data\asr-bench\transcripts.md
```

`fetch` takes item names (`whisper`, `sherpa-560ms`, `sherpa-240ms`, `sherpa-1120ms`, `faster-whisper`) to fetch only some; an item already there is skipped, and no installed file is deleted or overwritten. `run --only "parakeet-unified-560ms-*" "whisper-turbo-q5_0-*"` measures a subset; ids accept `*` wildcards. `--root <checkout>` reads `vendor/` and `models/` from another checkout of this repo. The table goes to stdout and `--out`; `--transcripts` keeps each engine's text per clip, which may hold what the recordings said, so it stays on the PC (`data/` is gitignored). The Foundry rows need the optional Foundry Local setup ([foundry-local.md](foundry-local.md)); without it they read `not installed`.

Every download is pinned by size and SHA-256 (`src/audio/bench/artifacts.py`) and verified against the operating system's certificate store, so a network that re-signs TLS with its own root works once that root is installed in Windows. `pip` 24.2 or newer reads the same store. A proxy's block page saved in place of a file fails with `wrong size`, naming the URL, and is not kept. Certificate verification is never turned off.

## When that PC cannot download

On a PC with normal internet, fill one folder with the pinned files, then copy it over. It holds about 8.5 GB: the sherpa-onnx CUDA wheel, the CUDA library wheels, the whisper.cpp CUDA build and every model.

```powershell
# On the PC with internet. --python is the other PC's version (`.\.venv\Scripts\python.exe --version`).
.\.venv\Scripts\python.exe -m src.audio.bench bundle --out data\asr-bench-bundle --python 3.12
```

```powershell
# On the P1000 PC, with the folder copied to, say, data\asr-bench-bundle. Nothing is downloaded.
.\.venv\Scripts\python.exe -m src.audio.bench fetch --from data\asr-bench-bundle
.\.venv\Scripts\python.exe -m pip install --no-index (Get-Item models\bench\wheels\*.whl).FullName
```

`fetch --from` checks each file's size and hash before it installs it, and unpacks the models into `models/` and `whisper-server` into `vendor/whisper.cpp/`. `bundle` takes the same item names as `fetch`, plus `whisper-cpp`, `sherpa-wheel` and `cuda-runtime`; run it again to finish an interrupted one. The wheels are pinned for Python 3.12, 3.13 and 3.14 on 64-bit Windows.

The bundle carries no Python package from PyPI other than the CUDA libraries: install `requirements.txt` and `faster-whisper` the usual way on that PC. The clips need nothing, as they are in the repo.

## The offline kit, sent as text parts

For a PC that takes no USB drive and cannot download, `kit` builds the P1000 run into a folder of base64 text files. Nothing on the other PC reaches the network.

```powershell
# On the PC with internet. --bundle is the download cache; files already there are reused.
.\.venv\Scripts\python.exe -m src.audio.bench kit --out data\asr-bench-kit --bundle data\asr-bench-bundle --faster-whisper-model data\asr-bench-int8
```

The folder holds `parts\`, `manifest.json`, `rejoin.bat`, `rejoin.ps1` and a `README.txt` with the steps for the other PC. `--out` must be new or empty. `--part-mb` sets the size of one part (default 15, MB meaning 1,000,000 bytes). `--python` limits the wheels to some of 3.12, 3.13 and 3.14; all three are carried by default, and each one past the first adds about 55 MB. `--drop` leaves out `whisper-q8_0`, `whisper-q5_0` or `faster-whisper`. The build prints each component's size and part count.

| Component | Holds | About, as text |
| --- | --- | --- |
| `app` | this repo's code, the sample clips, `run-bench.bat`, the benchmark's own wheels | 3 MB |
| `whisper-cpp` | `whisper-server`, its libraries and the Visual C++ runtime | 52 MB |
| `cuda-libs` | cuBLAS 12.9, used by both engines | 750 MB |
| `whisper-q8_0` | the `q8_0` weights | 1,095 MB |
| `whisper-q5_0` | the `q5_0` weights | 720 MB |
| `faster-whisper` | its wheels and the int8-stored model | 1,180 MB |

That is 3.8 GB in 256 parts of 15 MB. sherpa-onnx is not carried: it would add its CUDA wheel (200 MB), one 500 MB model per chunk size, cuDNN (690 MB) and cuFFT (200 MB), before the text encoding adds a third.

**The int8-stored model.** The pinned faster-whisper weights are float16 (1.6 GB) and the benchmark always runs them as int8. Storing them as int8 halves the file and gives the same transcripts on the sample clips at the same speed. Make it once, in a throwaway environment, from OpenAI's own weights:

```powershell
py -m venv data\convert-venv
.\data\convert-venv\Scripts\python.exe -m pip install torch transformers ctranslate2==4.9.1
.\data\convert-venv\Scripts\ct2-transformers-converter.exe --model openai/whisper-large-v3-turbo --revision 41f01f3fe87f28c78e2fbf8b568835947dd65ed9 --output_dir data\asr-bench-int8 --copy_files tokenizer.json preprocessor_config.json --quantization int8_float16
```

Without `--faster-whisper-model`, the kit carries the pinned float16 download, which is 800 MB larger before the encoding.

On the other PC: `rejoin.bat` checks every part's SHA-256 before writing anything, names each missing or corrupted file, then rebuilds each component's zip, checks it and unpacks it into `bench\`. It uses only Windows PowerShell 5.1. A component whose parts were not sent is left out with `rejoin.bat -Skip <name>`. Then `bench\run-bench.bat` makes a fresh `.venv`, installs from `wheels\` with `--no-index`, runs the P1000 profile and writes `table.md` beside itself. That PC needs 64-bit Python (one of the carried versions) and an NVIDIA driver 551.61 or newer. The scripts and wheel pins the kit is built from are in `assets/asr-bench-kit/`.

## Results

Measured on a PC with a Quadro P1000 (4 GB, compute capability 6.1), four clips. The numbers hold for that machine only.

| Candidate | WER | Warm RTF | × realtime |
| --- | ---: | ---: | ---: |
| Foundry Parakeet TDT, CPU, 8 threads | 1.6% | 0.198 | 5.05× |
| Foundry Parakeet TDT, CPU, default threads | 1.6% | 0.255 | 3.92× |
| faster-whisper int8, CUDA | 0.0% | 0.310 | 3.23× |
| whisper.cpp q5_0, CUDA | 0.0% | 0.463 | 2.16× |
| whisper.cpp q8_0, CUDA | 0.0% | 0.530 | 1.89× |
| whisper.cpp f16, CUDA | 0.0% | 0.548 | 1.82× |
| Foundry Nemotron ASR, CPU | 3.3% | 0.525 | 1.90× |
| sherpa-onnx Parakeet Unified 1120 ms, CPU | 1.6% | 1.198 | 0.83× |
| faster-whisper int8, CPU | 0.0% | 1.801 | 0.55× |
| sherpa-onnx Parakeet Unified 560 / 240 ms, CPU | 1.6% | 4.42 / 7.79 | 0.23× / 0.13× |
| whisper.cpp, CPU (f16, q8_0, q5_0) | 0.0% | 4.8–8.3 | ≤0.21× |
| sherpa-onnx Parakeet Unified 240 / 560 / 1120 ms, CUDA | — | failed | — |

**Pick: Foundry Parakeet TDT on the CPU with 8 native threads.** It is the fastest row, and the thread count matters: 4 threads measure RTF 0.241 and 16 threads 0.218. Its 1.6% WER against Whisper's 0.0% rests on four clips, too few to rank accuracy. Live, an 11 s clip comes back with exact text: 1.77 s warm through the hub, and 1.72 s and 3.20 s through two client apps.

That PC applies the pick in its machine-local overlay, not in a committed default: the `audio_transcribe` role points at Parakeet ([how](foundry-local.md#parakeet-tdt-offline-not-streaming)), on demand, with Nemotron and Whisper as on-demand fallbacks, [`foundry.cpu_threads`](foundry-local.md#cpu-threads) is 8, and clients send no concrete model. Parakeet is offline: it answers once, after the whole file, so the pick needs no streaming worker.

**sherpa-onnx CUDA does not run on Pascal.** All three Parakeet Unified exports fail with `CUDA failure 209: no kernel image is available for execution on the device` at `/pre_encode/conv/Range`, with wheel `2.0.1+cuda12.cudnn9` verified by size and SHA-256. It is not a download, VRAM or cuDNN problem.
