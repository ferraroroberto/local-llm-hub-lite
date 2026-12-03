SPEECH-TO-TEXT BENCHMARK KIT (works with no internet)

This folder rebuilds, on another Windows PC, a benchmark that measures speech-to-text
engines on its graphics card and processor. Nothing is downloaded there and nothing is
installed outside the folder.

WHAT THE OTHER PC NEEDS
- 64-bit Windows 10 or 11
- An NVIDIA driver, version 551.61 or newer (older ones cannot run these CUDA libraries)
- 64-bit Python, already installed, one of these versions: @PYTHONS@
  (to check, open a command window and type:  py --list )
- About @FREE_GB@ GB of free disk space

STEPS
1. Copy everything in this folder to the other PC, into one folder with a short path,
   for example C:\asr. Keep the "parts" folder as it is (part files placed beside
   rejoin.bat work too).
   If the way you send files blocks .bat, .ps1 or .json files, rename them to end in
   .txt for the trip and rename them back on the other side.
2. Double-click rejoin.bat. It checks every part. If a part is missing or damaged it
   lists the file names: send just those again and double-click rejoin.bat again.
   When it says OK it has made a folder called "bench".
3. Open "bench" and double-click run-bench.bat. It takes several minutes; the processor
   rows are the slow ones. Close other programs that use the graphics card first.
   The first graphics-card start can be slow while the driver prepares the engine.
4. The result is bench\table.md. That is the file to send back.
   bench\transcripts.md holds the text each engine heard; keep it if your recordings
   are private.

YOUR OWN RECORDINGS (optional)
The kit includes four short public-domain clips, enough to check that everything works.
To measure your own, put WAV files (16 kHz, mono, 16-bit) into
bench\app\assets\asr-bench-clips, each with a .txt file of the same name holding the
exact words, then run run-bench.bat again.

IF THE TABLE SAYS
- "skipped (vram)": the graphics card did not have enough free memory. Close the programs
  using it and run again.
- "not installed": that part of the kit was left out.
- "failed": the note beside it says why. Send the table back as it is.

SIZE, AND WHAT CAN BE LEFT OUT (MB = 1,000,000 bytes)
@SIZES@
To leave a component out, do not copy its part files, and run for example:
    rejoin.bat -Skip faster-whisper
Several are separated by commas:  rejoin.bat -Skip faster-whisper,whisper-q8_0
