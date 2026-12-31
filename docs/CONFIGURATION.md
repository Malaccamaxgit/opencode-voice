# Configuration

Runtime config: `~/.config/opencode/voice/config.json` (see `config.example.json`).
`OPENCODE_VOICE_CONFIG_DIR` overrides the directory.

## Config keys

| Key | Default | Live | Meaning |
|---|---|---|---|
| `port` | `8765` | Startup only | Direct daemon port. The plugin option `port` controls the shells |
| `languages` | `["fr", "en"]` | Yes | TTS and reply language order. The first entry is the primary TTS language. The installed models and voices must cover every configured language |
| `spokenLanguages` | `["fr", "en"]` | Yes | Languages the user speaks. One entry makes STT assert that language and skip detection. Both entries enable per-utterance detection with a near-tie bias toward the primary TTS language |
| `inputDevice` | `default` | Yes | `default`, or exact or unique device name substring |
| `outputDevice` | `default` | Yes | `default`, or exact or unique device name substring |
| `audioSetup` | `auto` | Yes | `auto` detects the Windows output device type: headphones and headsets use headphones mode, everything else uses speakers mode. `headphones` hears a stop command by voice while an answer plays. `speakers` waits after playback and drops the daemon's own voice. It uses Windows communications echo cancellation for voice stop when the endpoint supports active AEC with the selected output as reference. Otherwise the microphone stays closed during an answer. Any other value means `auto` |
| `wakeWordEnabled` | `false` | Yes | Boolean, off unless explicitly true. Wait for the wake phrase before accepting a command. The wake phrase never becomes a prompt |
| `wakeWord` | `auto` | Yes | `auto` follows the primary selected voice name, for example Noémie. A custom phrase is trimmed and limited to 64 characters. Empty or invalid means `auto` |
| `speed` | `1.2` | Yes | Speech speed, 0.5 to 2.0, pitch preserved. 1.0 is unchanged; 1.2 is the default |
| `sttEngine` | `phonon` | Startup only | Selected speech-recognition engine: `phonon` (default CPU engine) or `whisper` when installed with `-WithWhisper` |
| `ttsEngine` | `phonon` | Startup only | Selected speech-synthesis engine: `phonon` |
| `phononModel` | `dedicated` | Yes | `phonon` engine setting. `dedicated` loads one model per configured language. `multilingual` uses one model for French and English |
| `phononVoiceFr` | `noemie` | Yes | `phonon` engine setting. One of the French voices below |
| `phononVoiceEn` | `easton` | Yes | `phonon` engine setting. One of the English voices below |
| `sttModel` | `large-v3-turbo` | Startup only | `whisper` engine setting. Local faster-whisper model for the optional Whisper engine |
| `sttDevice` | `auto` | Startup only | `whisper` engine setting. `auto`, `cuda` or `cpu` for the optional Whisper engine |
| `autoSend` | `true` | Yes | Boolean. Unknown or unreadable means review |
| `speechRewrite` | `true` | Yes | Boolean. Ask the session model for a spoken rewrite of answers that contain code or a path and are 1,000 characters or fewer |
| `stopWhileSpeaking` | `true` | Yes | Boolean. Hear a stop command while an answer is spoken on headphones, and on speakers when Windows communications AEC is available. On unsupported speakers the microphone stays closed during an answer |
| `stopOnLock` | `true` | Yes | Boolean. Stop voice mode when the Windows session locks |
| `beepOnStart` | `true` | Yes | Boolean. Play a short tone on the output device once STT and TTS models are loaded and ready, including after a cold STT load |
| `voiceModeTimeoutMinutes` | `15` | Yes | Stop voice mode after this long without speech, `0` disables (0 to 240) |
| `maxSpeakChars` | `1200` | Yes | Strict spoken answer cap (200 to 4000) |
| `silenceMs` | `1200` | Yes | Pause in ms after speech that ends the turn (250 to 5000) |
| `minVoiceMs` | `160` | Yes | Minimum detected speech (64 to 1000) |
| `maxUtteranceMs` | `60000` | Yes | Maximum utterance length (5000 to 180000) |
| `idleExitMinutes` | `15` | Yes | Daemon idle exit, `0` disables (0 to 240) |

Startup-only keys are rejected by `POST /config` with HTTP 400. Malformed JSON is rejected and never
overwritten. Recognized keys are normalized on save, and unknown keys already on disk are preserved.

## Engines and their settings

One selected TTS engine runs at a time. There is no fallback engine. A failure is an error.

| Engine | Type | Settings |
|---|---|---|
| `phonon` (default) | STT | No engine-specific setting. Uses `spokenLanguages` and `languages` and the local Phonon-2.5 and tinylid assets |
| `whisper` | STT | `sttModel` and `sttDevice`, both startup-only |
| `phonon` (default) | TTS | `phononModel`, `phononVoiceFr` and `phononVoiceEn` |

`sttEngine` selects the STT engine. `ttsEngine` selects the TTS engine. `GET /engines` lists the active
engine, the configured engine, and every setting with its engine, component and language. Settings of an
engine that is not active are kept in the config, so switching back keeps them.

An unknown `sttEngine` or `ttsEngine` in `config.json` is rejected at startup with a `ConfigError` that names
the value, lists the registered engines and says to edit `config.json`. The daemon exits with code 2.
Removed engine names `lfm3`, `neutts`, `piper` and `sapi` still map to the default engine.

## Changing settings

- TUI: `/voice-mic`, `/voice-output`, `/voice-voice`, `/voice-speed`, `/voice-audio` and `/voice-wake`, or
  the guided `/voice-setup` conversation.
- Desktop: **Settings > Voice**.
- API: `POST /config` with a JSON object of the keys to change.
- File: edit `config.json` and restart the daemon. The daemon reads the file at startup.

The **Live** column under [Config keys](#config-keys) shows which settings apply without a restart. For
example, changing `speed` does not need one. Use `/voice-speed` in the TUI, **Settings > Voice > Speech speed**
in Desktop, `POST /config`, or edit `config.json` and restart the daemon.

With `audioSetup` set to `auto`, the daemon detects the output device type each time it listens or speaks.
Changing the Windows default output device takes effect on the next listen or speak. An explicit
`headphones` or `speakers` setting skips detection.

`port`, `sttEngine`, `ttsEngine`, `sttModel` and `sttDevice` are startup-only. Change them in `config.json`, stop the daemon and
start it again. The TUI and Desktop shells use the plugin option `port`, not this config key. Voice Setup saves an
engine choice through the same approved `POST /config/transaction` as live changes. It says that the
engine change applies at the next daemon start. It does not
present a startup-only engine change as live.

## Voices

French voices: `noemie` Noémie (default), `coralie` Coralie, `tiphaine` Tiphaine, `maelys` Maëlys,
`orianne` Orianne, `solene` Solène, `ninon` Ninon, `lilou` Lilou, `helene` Hélène, `augustin` Augustin,
`arnaud` Arnaud, `jules` Jules, `baptiste` Baptiste, `lucien` Lucien and `marius` Marius.

English voices: `easton` Easton (default), `zoey` Zoey, `juniper` Juniper, `everly` Everly, `micah`
Micah and `trevor` Trevor.

Audition the voices with `.venv\Scripts\python.exe scripts\audition_tts.py --play` (add `--language en`
for English). It writes no audio files.

## Languages and downloaded models

`install.ps1` accepts `-Languages both|fr|en` (default `both`) and
`-PhononModel both|dedicated|multilingual` (default `both`). The same choices exist in
`scripts/download_assets.py` as `--languages` and `--phonon-model`. The default installs the Phonon TTS models
and voices for the chosen languages, the Phonon-2.5 CPU STT model, and the pinned tinylid assets. Whisper and
CUDA are installed only with `-WithWhisper`.

- `-Languages en` installs the English voices, the `phonon-en` model and, unless `-PhononModel dedicated`
  is given, the multilingual model. It does not install French voices or `phonon-fr`.
- `-PhononModel multilingual` installs only the multilingual model, plus the voices of the chosen
  languages.
- `-PhononModel dedicated` installs only the per-language models and voices of the chosen languages.

The daemon loads the files for every language in `languages` and for the selected `phononModel`. Set the
config to match the install. An English-only install needs `"languages": ["en"]`. A multilingual-only
install needs `"phononModel": "multilingual"` and the voices for every language in `languages`. The
installer prints the lines to add to `~/.config/opencode/voice/config.json` when a choice is not `both`.
The daemon never downloads a missing model or voice. It fails with the path and the install instruction.

## Spoken language and STT engines

`spokenLanguages` is separate from `languages`. The `languages` setting controls TTS voices and reply language and
is not changed by the spoken-language answer. `spokenLanguages` controls STT only.

- `["fr"]` or `["en"]`: STT asserts that language and skips language detection. Phonon also skips tinylid.
- `["fr", "en"]` or `["en", "fr"]`: STT detects the spoken language per utterance. A near tie goes to the primary
  TTS language, the first entry in `languages`.

`sttEngine: "phonon"` is the default engine. It uses Phonon-2.5 on CPU for text, tinylid for language when both
languages are spoken, and per-token softmax scores for confidence. It runs in a separate worker process and holds
no GPU memory. The default installer adds the `phonon` extra and installs the pinned CPU STT assets:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install.ps1
```

To install or repair only the Phonon-2.5 assets in an existing checkout:

```powershell
uv sync --locked --extra dev --extra phonon
powershell -ExecutionPolicy Bypass -File scripts\install-phonon-stt.ps1
```

On Windows x64 the installer copies the bundled `daemon/bin/tinyasr.dll`, built from the pinned tinyasr source
revision, and checks its size and SHA-256. No Rust toolchain is needed for the normal install. `-BuildTinyasr`
explicitly recompiles tinyasr and needs Rust and the MSVC build tools. `scripts/download_assets.py --phonon-stt`
downloads the pinned tinylid model and Silero VAD files and verifies their SHA-256. The install script also fetches
the pinned Phonon-2.5 model into the fermion cache when the `phonon` extra is installed. The daemon never fetches it
at runtime. tinylid assets are required for Both spoken-language mode. A single spoken language uses Phonon text
and confidence without tinylid, so Phonon can still be offered when only the runtime packages are installed.

`sttEngine: "whisper"` selects the optional engine. It uses faster-whisper with local files only, supplies word
probabilities and language detection itself, and uses CUDA float16 or CPU int8. It is not installed by default.
Add the package with the `whisper` extra: `uv sync --locked --extra dev --extra phonon --extra whisper`, or run
`scripts\install.ps1 -WithWhisper`. A `uv sync` without `--extra whisper` removes the `faster-whisper` package.
`scripts\download_assets.py --whisper` installs only the model, and optionally `--cuda` when an NVIDIA GPU is
present. Present Whisper users updating from v0.8.1 must add `--extra whisper` or rerun
`scripts\install.ps1 -WithWhisper`. Voice Setup and health list Whisper only when its package and local model
folder exist.

Decision: Phonon-2.5 on CPU is the default installed and configured STT engine because a user has a CPU but not
necessarily a capable GPU. Whisper remains available as an explicit option. The daemon keeps its on-demand idle
exit of 15 minutes. For frequent use, set `idleExitMinutes: 0` in config to keep the daemon warm. The beep waits
for models, so a cold load delays the ready cue instead of sounding early.

Manual microphone validation for either engine:

```powershell
.venv\Scripts\python.exe scripts\validate_phonon_mic.py --engine phonon --language both --count 5
.venv\Scripts\python.exe scripts\validate_phonon_mic.py --engine whisper --language fr --count 5
```

The script reads the configured microphone, prints the expected phrase, transcript, language, threshold and
readback decision, and writes no audio or transcript files. Automated tests never open a microphone.

Physical microphone observations with the Logitech BRIO and Phonon in both-language mode on 2026-12-30:

- 5-phrase pass: 5 of 5 exact transcripts and 0 readbacks.
- 16-phrase pass (French and English short replies, names, times, stop commands and permission-style sentences):
  14 exact or near-exact, one with extra room speech, and one wrong low-confidence transcript flagged for
  readback as intended.
- 8-phrase short-reply pass: 7 exact transcripts. `Hello.` became `Helu!` and was flagged for readback.
  `Yes.` and `Hello.` kept English. `Oui.`, `Non.`, `Bonjour.` and `Merci.` kept French. `No.` transcribed
  correctly, while tinylid scored fr 0.027 above en 0.017 on that short accented reply.

The primary-language bias applies only when the top allowed language score is at least 0.12. Below that floor
the detected top language is kept.

Known limitations of the default Phonon engine:

- Cold load is about 2 seconds with a warm page cache and up to about 6 seconds on the first load in a fresh
  environment. `sttEngine` is startup-only, and the daemon exits on idle, so an on-demand start pays the load
  again. The startup beep waits until models are ready.
- Phonon uses the fast C encoder and TDT loop for text, then rescores only the emitted tokens with dequantized
  decoder and joint weights. The fp32 torch graph path remains available with
  `OPENCODE_VOICE_PHONON_SCORE_MODE=fp32` for comparison.
- Confidence thresholds for both engines are calibrated on 400 real FLEURS development clips, 200 French and
  200 English. Each language uses a 100-clip calibration half and a 100-clip held-out validation half. For
  each engine and language, the threshold is the highest calibration catch rate with false readback on correct
  clips at 5 percent or less, checked on the validation half. See [STT_VALIDATION.md](STT_VALIDATION.md) and
  `docs/validation/fleurs-validation.json` for the reproducible aggregate validation run.
  - Whisper French 0.45: validation catches 8 of 53 wrong clips and flags 2 of 47 correct clips.
  - Whisper English 0.40: validation catches 8 of 60 wrong clips and flags 0 of 40 correct clips.
  - Phonon fast-path French 0.35: validation catches 7 of 53 wrong clips and flags 0 of 47 correct clips.
  - Phonon fast-path English 0.50: validation catches 17 of 61 wrong clips and flags 0 of 39 correct clips.
- On the first 200 validation clips per language (400 clips total) from the public `google/fleurs` datasets
  server, as recorded in `docs/validation/fleurs-validation.json`, Phonon fast-path WER is 6.16 percent
  against Whisper at 5.33 percent, and both engines choose the right language for 400 of 400 clips. A
  transcript whose lowest word probability is below its language threshold requires spoken readback. This
  evaluation uses read-only public data in memory and does not replace a microphone test in the user's room.
- The engine uses `fermion-research` 0.3.46 and a pinned internal decoder boundary. A version mismatch fails
  with an instruction to review `daemon/stt/phonon_worker.py`.
- On the 400 real clips, Phonon fast-path mean latency is 170 ms and median 165 ms. Whisper on CUDA measures
  467 ms mean and 452 ms median on the same set.
- On the 15-phrase synthetic set the production Phonon fast path has a median of 34 ms and mean of 51.5 ms per
  utterance, against 227 ms median and 270 ms mean for Whisper on CUDA; the Phonon load is 1.8 s against
  1.6 s. VAD silence trimming runs before decode. Short-reply hotwords are not enabled. Known synthetic errors
  are in the troubleshooting guide.

`OPENCODE_VOICE_PHONON_PYTHON` can point the sidecar at another Python environment that has the optional packages.

## Devices

A missing or ambiguous pinned microphone or output produces a visible error. If a pinned output fails to
open, playback falls back to the Windows default before any audio is written and reports the real device
and a warning. Plug in a device while the daemon runs, then use Refresh in **Settings > Voice** or pick
again with `/voice-mic` or `/voice-output`.

## Plugin options

TUI `~/.config/opencode/cli.json` and Desktop `~/.config/opencode/opencode.jsonc` both register the plugin
with `"package": "C:/path/to/opencode-voice"`. `repoDir` is required in both and must not end with a
slash. Reload or reopen opencode after changing plugin registration.

| Option | Shell | Default | Meaning |
|---|---|---|---|
| `repoDir` | TUI, Desktop | none (required) | Folder of the clone. The TUI also accepts the `OPENCODE_VOICE_HOME` environment variable as a fallback |
| `port` | TUI, Desktop | `8765` | Daemon port used by the shells |
| `toggleKey` | TUI | `f9` | Key or chord for voice mode. The key is `f1` to `f24`, `a` to `z`, `0` to `9` or a named key such as `space` or `tab`. Modifiers are `ctrl`, `alt`, `shift`, `mod` and `meta`. An invalid value stops the TUI plugin with an error |
| `tracePath` | TUI | `%TEMP%\opencode\voice-plugin-trace.log` | Plugin trace file |

## Environment variables

| Variable | Meaning |
|---|---|
| `OPENCODE_VOICE_CONFIG_DIR` | Directory for `config.json` and `client-token` instead of `~/.config/opencode/voice` |
| `OPENCODE_VOICE_MODELS_DIR` | Model directory instead of `~/.cache/opencode/voice/models` |
| `OPENCODE_VOICE_CUDA_DIR` | CUDA 12 DLL directory instead of `~/.cache/opencode/voice/cuda/bin` |
| `OPENCODE_VOICE_LOG` | Daemon log file instead of `%TEMP%\opencode\voice.log` |
| `OPENCODE_VOICE_HOME` | TUI fallback for `repoDir` when the plugin option is absent |
| `OPENCODE_VOICE_PHONON_PYTHON` | Python interpreter for the Phonon-2.5 STT sidecar |
| `OPENCODE_VOICE_PHONON_SCORE_MODE` | `fast` (default) or `fp32` token scoring mode for the Phonon worker |
| `OPENCODE_VOICE_PHONON_TRIM` | `1` (default) trims silence with tinylid before Phonon decoding. `0` disables trimming |
| `OPENCODE_VOICE_INFERENCE_TIMEOUT_S` | Overrides the per-request timeout for isolated Whisper and Phonon TTS workers. Mainly for tests and diagnostics |
| `FERMION_CACHE_DIR` | Optional cache directory for the Phonon-2.5 model files |

## Client token

The per-install client token is at `~/.config/opencode/voice/client-token`, shared by the TUI and Desktop,
never sent and never logged. If the client token is empty or invalid, stop the daemon, delete only
`client-token` in the voice config folder, and restart the daemon. Do not delete `config.json`.
