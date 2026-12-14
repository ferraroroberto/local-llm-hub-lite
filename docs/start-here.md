# Start here: install and run Local LLM Hub Lite

This page takes Local LLM Hub Lite from a fresh clone to a hub that answers a chat request and transcribes a clip, one step at a time. Each step has a command, a check that it worked, and what to do if it did not. Commands run in PowerShell, from the repo folder once step 2 has cloned it. How the app works once it runs: [quick-reference.md](quick-reference.md). Updating, moving and uninstalling: [install.md](install.md).

## 1. Check the prerequisites

You need Windows 10 or 11, `git`, Python 3.12 or newer, several GB of free disk and the bandwidth to download it. A GPU is optional; the checks in step 3 report what they find. On an NVIDIA GPU the two default models take about 4 GB of VRAM. Node.js is needed only for the gate, never to run the hub.

```powershell
git --version
py -3 --version
```

- **Check:** both print a version, and Python is 3.12 or newer.
- **If it fails:** install `git` from <https://git-scm.com/> or Python from <https://www.python.org/downloads/>, open a new terminal and run the check again. Without the `py` launcher, `python --version` must answer instead.

## 2. Clone and set up

```powershell
git clone https://github.com/ferraroroberto/local-llm-hub-lite
cd local-llm-hub-lite
.\setup.bat
```

`setup.bat` creates `.venv`, installs the requirements and creates the settings file from its sample. It never overwrites what is already there; [install.md](install.md#install) lists what it does.

- **Check:** the run ends with `Setup complete: every required item is ok.` and exits 0. Optional features read `off` at this point.
- **If it fails:** the report names the failing item (`missing` or `unknown`) or the step that failed. Fix that and run `.\setup.bat` again; a second run leaves alone what is already done.

## 3. Download the backends and model weights

```powershell
& .\.venv\Scripts\python.exe -m src.install --fix
```

This downloads the llama.cpp and whisper.cpp binaries into `vendor/` and the default model weights into `models/`. It takes a while. The weights of the default models (Qwen: Apache 2.0; Whisper: MIT) download without a sign-in or a licence click-through.

- **Check:** `& .\.venv\Scripts\python.exe -m src.install` exits 0 and ends with `overall: ok` or `overall: warn`. A `warn` row is advisory, such as the Foundry Local runtime this PC has not opted into.
- **If it fails:** the report ends with `overall: missing` or `overall: error`, and the rows marked `missing` or `error` say what is wrong. Read the `fix failed:` line above the report, check the disk space and the network, and run `--fix` again. Once the hub runs, the same checks, with **Fix** buttons, are in the admin Settings under Health & install.

## 4. Start the tray and the hub

```powershell
.\tray.bat
```

A tray icon appears and starts the hub, which starts the two default model servers. On the first boot the tray also writes a bearer token into `config/webapp_config.json`; callers on this PC do not need it.

- **Check:** `Invoke-RestMethod http://127.0.0.1:8020/health` answers `status: ok`, and <http://127.0.0.1:8020/admin/> opens. Allow the hub a few seconds to come up.
- **If it fails:** a `tray-crash.log` in the repo folder names a tray crash. Otherwise another program may hold port 8020 (`Get-NetTCPConnection -LocalPort 8020 -State Listen`); the port is `hub.port` in `config/models.yaml`. To read the hub's own startup output, quit the tray icon and run `.\run_hub.bat` in a console.

## 5. Send a first chat request

```powershell
$body = '{"model":"qwen3.5-4b-nothink","max_tokens":32,"messages":[{"role":"user","content":"Say pong."}]}'
(Invoke-RestMethod http://127.0.0.1:8020/v1/chat/completions -Method Post -ContentType application/json -Body $body).choices[0].message.content
```

- **Check:** it prints a short reply, such as `Pong`.
- **If it fails:** the model may still be loading: wait until its tile on the admin Models tab reads `ready`, then run it again. A tile reading `failed` or `unknown` gives its reason ([serving-state.md](serving-state.md)); the model server's log is `data/logs/backend-qwen35_4b.log`.

## 6. Transcribe a sample clip

```powershell
curl.exe -F "file=@assets/asr-bench-clips/jfk.wav" http://127.0.0.1:8020/v1/audio/transcriptions
```

- **Check:** the answer is JSON with a `text` field holding the words of the clip.
- **If it fails:** `curl.exe -i http://127.0.0.1:8020/v1/audio/health` answers 200 only when the transcription backend is reachable, and its body says why otherwise. The default server's log is `data/logs/backend-whisper.log`.

## 7. Optional: sign in from another device (human)

Skip this if only programs on this PC call the hub. The owner sets the password on this PC, in the admin page under **Settings › Security › Password**; it is stored as a salted hash in `config/app_password.json`. If the page cannot be reached, the terminal does the same and prompts for it:

```powershell
& .\.venv\Scripts\python.exe -m src.password set
```

The tray menu's **Copy LAN URL** gives the address to open on the other device. A program on another device sends the bearer token from `config/webapp_config.json`; the owner copies it, and it is never pasted into a chat, a log or a commit. Keep the hub on a trusted network and do not port-forward it to the internet.

- **Check:** `& .\.venv\Scripts\python.exe -m src.password status` prints `Password hash stored` and exits 0.
- **If it fails:** `The two entries differ` or `The password must not be empty` means nothing changed; run `set` again. If the status is fine but the other device cannot connect, check that both are on the same network and that the Windows firewall allows the hub.

## 8. Optional: start at log on (human)

The app has no autostart of its own. The owner decides whether the PC starts it, by putting a shortcut to `tray.bat` in the Startup folder this command opens.

```powershell
explorer shell:startup
```

- **Check:** `Get-ChildItem ([Environment]::GetFolderPath('Startup'))` lists the shortcut, and after the next log on the tray icon is there.
- **If it fails:** make sure the shortcut targets `tray.bat` in this repo folder, not a copy of the file.

## Next

- How the app works behind the screens: [quick-reference.md](quick-reference.md).
- Update, migrate, uninstall: [install.md](install.md).
- Optional Nemotron chat and transcription models: [foundry-local.md](foundry-local.md). Their weights carry NVIDIA's own licence, which the owner reads and accepts before opting in.
- Calling the hub from an SDK: [README](../README.md#calling-it).

## For an agent

Work the steps in this order and run each success check before the next step: 1 prerequisites, 2 clone and set up, 3 download, 4 start, 5 chat, 6 transcription. Steps 7 and 8 are optional and marked **human**.

Stop and ask the owner at:

- **Step 7 (human):** the admin password is typed by the owner, in Settings or at a prompt, and the bearer token is theirs to copy.
- **Step 8 (human):** whether this PC starts the hub at log on, and making the shortcut.
- **The Nemotron opt-in (human):** accepting NVIDIA's model licence.

There is no `.env` file and no secret to type for steps 1 to 6, and the default weights need no licence acceptance on a download page. Never invent a password or a token, never print the contents of `config/webapp_config.json` or `config/app_password.json`, and never delete a file to get past a failed step.
