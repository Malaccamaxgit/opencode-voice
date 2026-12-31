# Troubleshooting and uninstall

Start with `/voice-doctor` in the TUI or **Settings > Voice > Diagnostics** in Desktop. It shows the daemon
version, protocol, model and device state, owner, last error and log sizes. Never include transcripts,
audio or the client token in a report.

## Runtime folders

Runtime files stay outside git.

| Path | Contents |
|---|---|
| `~/.config/opencode/voice` | `config.json` and `client-token` |
| `~/.cache/opencode/voice` | `models` (Phonon TTS models and voices, `phonon-stt` tinylid assets, and optional Whisper assets) and `cuda/bin` (CUDA 12 DLLs and `.cuda-extracted.json` for the optional Whisper engine) |
| `%TEMP%\opencode` | `voice.log` and its backups, `voice-crash.log` (native crash stack frames, written only after a crash), `voice-plugin-trace.log` and its backups, `voice-downloads` during an install, and `tinyasr-<revision>.zip` after an explicit native rebuild |
| `%LOCALAPPDATA%\opencode\voice\tinyasr-build` | Temporary source tree from an explicit `-BuildTinyasr` rebuild |
| Fermion cache | The Phonon-2.5 model profile. The default follows the Hugging Face cache under the user profile. `FERMION_CACHE_DIR` overrides it |

`%TEMP%\opencode` is shared with other tools and sessions. It may hold files that are not voice files.
Delete only the voice files by name.

## Common problems

### The daemon version or proof does not match

The shell reports that the daemon on the voice port runs another version, or could not prove itself, or
that the process uses another client token or is another program. Each daemon start rotates the client
token, and the shells refresh it on a 401 and retry once. If the message persists, stop the running
`pythonw` process, then start voice mode again. In a source checkout, `.\scripts\restart-daemon.ps1` stops
the running daemon, and voice mode spawns a fresh one with the current code. A daemon keeps the code it
loaded at start, so restart it to load changes. `/voice-doctor` shows its version.

### A model or voice is missing

The daemon never downloads assets. It fails with the missing path and an install instruction.

- Run `scripts\download_assets.py --phonon` for Phonon models and voices, `--whisper` for the optional Whisper
  model, `--cuda` for the CUDA runtime, or `--phonon-stt` for the tinylid assets. `scripts\install.ps1` installs
  the Phonon assets by default. Use `-WithWhisper` to add Whisper and CUDA.
- The three Phonon models are gated. Accept the terms for the model on Hugging Face, run `hf auth login`,
  then run the download again.
- Check that `languages` and `phononModel` in the config match the installed set. An English-only install
  needs `"languages": ["en"]`. A multilingual-only install needs `"phononModel": "multilingual"` and the
  voices for every configured language. See [CONFIGURATION.md](CONFIGURATION.md).
- To repair a truncated or damaged file, delete that file or rerun the downloader. It checks every file
  against its pinned size and SHA-256 and downloads it again when the check fails.

### The optional Whisper engine and CUDA

The default Phonon engine uses CPU only. `sttEngine: "whisper"` selects the optional Whisper engine, which needs
the `whisper` extra and its local model folder. Add the package and model with `scripts\install.ps1 -WithWhisper`,
or run `uv sync --locked --extra dev --extra phonon --extra whisper` and
`scripts\download_assets.py --whisper` for the model only. A `uv sync` without `--extra whisper` removes the
`faster-whisper` package. Present Whisper users updating from v0.8.1 must add `--extra whisper` or rerun
`scripts\install.ps1 -WithWhisper`. When CUDA cannot load, Whisper logs a warning and uses CPU int8. `sttDevice`
accepts `auto`, `cuda` or `cpu`. The CUDA runtime DLLs are
skipped during install when `nvidia-smi` is not found or `-SkipCuda` is passed. With an NVIDIA GPU present, rerun
the installer with `-WithWhisper` and without `-SkipCuda`, or run `scripts\download_assets.py --cuda`. CUDA
archives are removed after extraction, and a second run reads the recorded DLL names and sizes instead of
downloading cuDNN again.

### The default Phonon STT engine fails or needs assets

`sttEngine: "phonon"` is the default and requires the `phonon` extra and pinned assets. A failure is explicit and
never falls back to Whisper.

- Install the packages with `uv sync --locked --extra dev --extra phonon`, or point `OPENCODE_VOICE_PHONON_PYTHON` at a Python
  environment that has `fermion-research[speech]==0.3.46` and its dependencies.
- Run `scripts\install-phonon-stt.ps1` to copy the bundled, hash-checked Windows `tinyasr.dll`, download the
  pinned tinylid files into `~/.cache/opencode/voice/models/phonon-stt`, and fetch the pinned Phonon-2.5 model.
  Use `-BuildTinyasr` only when you want to rebuild the native library from the pinned tinyasr source, which needs
  Rust and the MSVC build tools. `scripts\download_assets.py --phonon-stt` downloads and verifies the model files.
- Validate microphone behavior with `scripts\validate_phonon_mic.py --engine phonon --language both --count 5`.
  The script prints each transcript and readback decision without writing audio or transcript files.
- The Phonon worker requires `fermion-research` 0.3.46. Another version is refused so that the reviewed decoder
  boundary cannot change silently.
- Cold load is about 2 seconds with a warm page cache and up to about 6 seconds on first load. The daemon keeps
  its 15 minute idle exit by default, so the next voice start pays that load again. The activation beep waits
  until the models are ready. Set `idleExitMinutes: 0` to keep the daemon warm for frequent Phonon use.
- Confidence uses language-specific lowest-word thresholds tuned on 400 real FLEURS clips. Whisper uses 0.45
  for French and 0.40 for English. Phonon uses 0.35 for French and 0.50 for English. A transcript below its
  language threshold requires spoken readback. Known synthetic Phonon errors include `Non.` becoming `No.` and
  `voix` becoming `voient`.
- Phonon-2.5 is from Fermion Research and is unrelated to Gradium's Phonon 40m TTS. Both names appear in logs.

### A microphone or output device fails

A missing or ambiguous pinned device produces a visible error. Pick the device again with `/voice-mic` or
`/voice-output` in the TUI, or with **Settings > Voice** in Desktop. If a pinned output fails to open,
playback falls back to the Windows default before any audio is written and reports the real device and a
warning. After plugging in a device while the daemon runs, use Refresh in **Settings > Voice** or pick
again. Keep the default selected to follow the Windows default device.

### No sound or no reaction to the microphone

- Run `/voice-test-output` or **Settings > Voice > Test output**.
- Check the output device and the volume. With `beepOnStart` on, a short tone plays before listening.
- Check that the session is not busy. A busy session pauses capture until idle.
- Wait for the end-of-turn pause (`silenceMs`, default 1.2 s) before expecting the turn to end.
- Voice mode leaves `off` only on the session it started in. Navigating away stops it.

### A permission or edit cannot be approved by voice

This is expected when the voice did not read the whole request. A request that is long, multiline,
contains a link or code cue, holds a symbol the voice cannot name, or carries metadata that is long,
multiline or nested (such as the changed files and diff of an edit) allows Deny only. Answer it on
screen. See [USAGE.md](USAGE.md#permission-and-form-questions).

### The client token is empty or invalid

Stop the daemon. Delete only `client-token` in `~/.config/opencode/voice`, then start the daemon again.
It creates a new token that both shells share. Do not delete `config.json`. To replace a valid token,
run `.\.venv\Scripts\python.exe -m daemon.auth --rotate`. The daemon reads the new token on the next
request, and the shells refresh it on the next 401.

### The config file is invalid

Malformed JSON is rejected and never overwritten. The daemon fails to start and logs
`stage=config_error`. Fix `config.json` and start again. Startup-only keys sent to `POST /config` are
rejected with HTTP 400. Recognized keys are normalized on save, and unknown keys already on disk are preserved.

### The port is in use

The daemon binds its port exclusively. A second daemon exits before loading models. Stop the running
`pythonw` process. To use another port, change the plugin option `port` in both shells, change `port` in
`config.json`, stop the daemon and reload or reopen opencode.

### The speech rewrite adds a model call

With `speechRewrite` on, an answer that contains code or a path and is 1,000 characters or fewer gets one
extra model call before it is spoken. Set `speechRewrite` to `false` to speak the original answer
directly. Plain answers and longer answers skip the call. Permission and confirmation questions never
use it.

### The checks fail

- Run `.\scripts\check.ps1` after `uv sync --locked --extra dev --extra phonon` and `npm ci`. The `phonon`
  extra provides `huggingface-hub`, which the tests import.
- Node.js 22.19 or newer is required by the locked dependencies. The JS tests import `.ts` files
  directly. Node versions below 22.19 fail dependency engine checks or `ERR_UNKNOWN_FILE_EXTENSION`.
- `.\scripts\check.ps1 -Integration` sends a real prompt to the configured opencode model and costs
  money. Run it only when you accept that cost.

## Uninstall

1. Leave voice mode in the TUI and Desktop. Stop the running `pythonw` daemon, or wait for
   `idleExitMinutes` to let it exit.
2. Remove the plugin registration from `~/.config/opencode/cli.json` and
   `~/.config/opencode/opencode.jsonc`, then reload opencode.
3. Delete the clone folder.
4. Delete the voice runtime folders and files:
   - `~/.config/opencode/voice` (config and client token)
   - `~/.cache/opencode/voice` (models and CUDA DLLs)
   - The Phonon-2.5 profile in `FERMION_CACHE_DIR` when set, otherwise only its model directory in the
     shared Hugging Face cache. Never delete the whole Hugging Face cache.
   - `%LOCALAPPDATA%\opencode\voice\tinyasr-build` only when an explicit rebuild created it.
   - In `%TEMP%\opencode`, delete only `voice.log`, its backups, `voice-crash.log`, `voice-plugin-trace.log`,
     its backups, `voice-downloads`, and the exact `tinyasr-<revision>.zip` if present. This folder may hold
     files of other tools. Do not delete the folder.
5. Optional: uninstall `uv` and Node.js if nothing else uses them.
