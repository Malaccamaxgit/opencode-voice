# opencode-voice

Local, hands-free voice interface for opencode on the TUI and OpenCode Desktop. The goal is decent local
voice support on CPU, with French as the first language. Speak a prompt, hear the final answer, and keep
talking. Microphone audio and speech stay on this machine. There are no cloud speech keys and no cloud
speech calls. Prompts still go to the model configured for the opencode session.

All speech uses Phonon 40m on CPU with downloaded voices. The default voices are Noémie (French) and
Easton (English). One selected TTS engine runs at a time. There is no fallback engine.

Speech recognition uses Phonon-2.5 on CPU with tinylid language identification by default. It needs no GPU or
VRAM. The installer adds the `phonon` extra and pinned CPU STT assets, including the hash-checked Windows
`tinyasr.dll`, so no Rust toolchain is needed. Whisper large-v3-turbo on CUDA with a CPU fallback remains available
as an explicit engine with the `-WithWhisper` installer option and `sttEngine: "whisper"`. Neither engine is a
fallback for the other. Gradium's Phonon 40m TTS and Fermion Research's Phonon-2.5 STT are separate products.

## Goal and engine choice

The goal is decent local voice support on CPU, with French as the first language. Speech recognition and
speech synthesis run on an ordinary Windows machine with no GPU and no cloud speech keys.

Phonon-2.5 for speech recognition and Phonon 40m for speech synthesis were selected for both directions after
benchmarking against the alternatives that were available with French support as of December 2026. Those
alternatives were similar. The speech recognition evaluation is in
[docs/STT_VALIDATION.md](docs/STT_VALIDATION.md). The measured speech synthesis numbers and the tradeoffs are
in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#why-these-choices).

> **Before you use it**
>
> - **Speech can trigger real work.** `autoSend` is on by default, so anything the microphone hears while
>   voice mode listens can become a prompt, including other people or a video. If opencode also accepts
>   permissions automatically, that prompt can run commands without asking. Set `autoSend` to `false` to
>   review each transcript first, and leave voice mode when you are not using it.
> - **Any voice can answer a permission question.** Voice mode does not know who speaks. While it asks,
>   anyone the microphone hears can approve or deny. Answer on screen when other people are near.
> - **Commercial use is not allowed by the Phonon 40m weights.** The model weights are licensed
>   CC BY-NC 4.0. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Requirements

- Windows 11. A CPU is enough for the default Phonon speech recognition and speech synthesis. An NVIDIA GPU is
  optional and only helps the optional Whisper engine.
- Python 3.12 through `uv`, and Node.js 22.19 or newer for the TUI plugin and checks. Locked
  dependencies require 22.19, and the JS tests import `.ts` files directly without a flag.
- A gated Hugging Face account with the `gradium/phonon-40m-fr`, `gradium/phonon-40m-en` and
  `gradium/phonon-40m-multilingual` licences accepted for the model download.
- opencode 2.6.7 or newer. Desktop targets GUI plugin contract 1.22 (experimental).
- A microphone and an output device visible to Windows. Headphones are recommended for voice stop
  commands while an answer plays.

## Install

Clone the repository and run the installer from the clone:

```powershell
git clone https://github.com/Malaccamaxgit/opencode-voice.git C:\path\to\opencode-voice
powershell -ExecutionPolicy Bypass -File C:\path\to\opencode-voice\scripts\install.ps1 -Test
```

The installer runs `uv sync --locked --extra dev --extra phonon` and `npm ci`, checks `pythonw.exe`, downloads the
local Phonon models and CPU STT assets, and optionally runs the tests. With `-WithWhisper` it adds `--extra whisper`
to the sync. The default download is about 400 MB: the
three Phonon 40m TTS models, the Phonon-2.5 CPU STT model and the pinned tinylid assets. Whisper is not installed
unless `-WithWhisper` is passed. The daemon never downloads a missing asset. It fails with an install instruction.

Installer options:

- `-WithWhisper` adds the `whisper` extra (`faster-whisper`), the Whisper `large-v3-turbo` model, about 1.6 GB,
  and the CUDA 12 runtime DLLs when an NVIDIA GPU is present. It is required to select `sttEngine: "whisper"`.
  A `uv sync` without `--extra whisper` removes the package.
- `-SkipModels` skips all model downloads.
- `-SkipCuda` skips the CUDA runtime DLLs for `-WithWhisper`. They are also skipped when `nvidia-smi` is not found.
- `-Languages both|fr|en` (default `both`) chooses the spoken languages and voices to install.
- `-PhononModel both|dedicated|multilingual` (default `both`) chooses the Phonon model set.
- `-Test` runs the unit and local model tests after installing.

The Phonon 40m models are gated under CC BY-NC 4.0. Accept the terms for `gradium/phonon-40m-fr`,
`gradium/phonon-40m-en` and `gradium/phonon-40m-multilingual`, run `hf auth login`, then
`scripts\download_assets.py --phonon`. Run `scripts\install-phonon-stt.ps1` to install the pinned Phonon-2.5 CPU
STT model, tinylid files and bundled `tinyasr.dll` separately. For a language choice other than `both`, set
`languages` in the config to match the installed voices, for example `["en"]` for an English-only install. The
models and voices load only from local folders. Downloads are checked against a pinned SHA-256 and revision, and
CUDA archives are removed after extraction. `scripts\download_assets.py --whisper` downloads only the Whisper
model. It does not install the `faster-whisper` package; use `scripts\install.ps1 -WithWhisper` or add
`--extra whisper` to `uv sync`.

Register the plugin once in both configs. Replace `C:/path/to/opencode-voice` with the folder where you
cloned this repository. `repoDir` is required in both places. Do not add a trailing slash.

```jsonc
// ~/.config/opencode/cli.json  (TUI)
{ "plugins": [ { "package": "C:/path/to/opencode-voice",
  "options": { "repoDir": "C:/path/to/opencode-voice", "port": 8765, "toggleKey": "f9" } } ] }
// ~/.config/opencode/opencode.jsonc  (Desktop GUI part)
{ "plugins": [ { "package": "C:/path/to/opencode-voice",
  "options": { "repoDir": "C:/path/to/opencode-voice" } } ] }
```

The TUI options `toggleKey` (default `f9`, for example `f8`, `a`, `ctrl+alt+v` or `mod+shift+space`) and
`tracePath` (default `%TEMP%\opencode\voice-plugin-trace.log`) are optional. Reload or reopen opencode
after changing plugin registration. All options and config keys are in
[docs/CONFIGURATION.md](docs/CONFIGURATION.md).

## First use

TUI: `F9` or `/voice` toggles voice mode on the current session. `/dictate` records one utterance for
review. `/voice-mic`, `/voice-output`, `/voice-voice`, `/voice-speed`, `/voice-audio`, `/voice-wake`,
`/voice-test-output` and `/voice-doctor` set devices, voice, speed, audio setup, wake word and diagnostics.
`/voice-setup` starts the guided Voice Setup conversation in French or English.

Voice Setup asks which language you speak: French, English or Both. One language makes STT assert that language
and skip detection. Both keeps detection with a tie bias toward the primary TTS language. When both engines are
installed, setup offers the STT engine choice with Phonon on CPU first. Whisper is offered only when its model
folder exists.

The optional wake word is off by default. `/voice-wake` turns it on or off and edits the phrase. `auto`
uses the selected voice name, for example Noémie. The command can follow in the same phrase, for example
“Noémie, ouvre le fichier”. See [docs/USAGE.md](docs/USAGE.md#wake-word).

Desktop: click the **Voice** pill above the composer or press `mod+shift+space`. **Settings > Voice**
holds the devices, voices, speed, audio setup, wake word, sending and timeouts, and has a
**Start guided setup** button. `/voice`, `/dictate`, `/voice-setup`, `/voice-settings`, `/voice-test-output` and `/voice-doctor`
are slash commands.

Speak. About 1.2 s of silence ends the turn. The transcript goes to the current session, or into review
when auto-send is off. The final answer is spoken and the microphone reopens. The full voice loop,
spoken stop commands, permission rules, answer cleanup and limits are in
[docs/USAGE.md](docs/USAGE.md).

## Headphones or speakers

- **Automatic (default).** The daemon reads the Windows output device type through Core Audio. Speakers,
  monitor speakers, line level, S/PDIF and unknown outputs use speakers mode. Headphones and headsets use
  headphones mode. An explicit setting overrides detection.
- **Headphones.** During an answer the microphone stays open for stop commands only. Other speech is
  ignored and never sent, stored or logged. Set `stopWhileSpeaking` to `false` to keep it closed.
- **Speakers.** On supported Windows endpoints, the daemon uses Windows communications echo cancellation
  while an answer plays. It keeps the microphone open for stop commands only. A voice command stops the
  answer, and other speech is ignored and never sent, stored or logged. If the endpoint does not expose
  active echo cancellation with the selected output as reference, the microphone stays closed during an
  answer, so stop it with the key, the pill or the shortcut. The status line in the TUI shows the key,
  and the Desktop pill shows `mod+shift+space`. Listening waits 400 ms after playback ends. A transcript
  of four words or more that mostly repeats the just spoken answer and starts within 1.5 s of playback
  is dropped as echo. Short replies such as "Deny", "Oui" and "Allow once" are never treated as echo.
  Headphones and headsets never start the echo-cancellation helper.

Set this with `audioSetup` (`auto`, `headphones` or `speakers`) in the config, `/voice-audio` in the TUI or
**Settings > Voice** in Desktop.
Details and the limits of each mode are in [docs/USAGE.md](docs/USAGE.md#headphones-or-speakers).

## Privacy and local boundary

- Microphone audio and synthesized speech exist only in memory. `tests/test_audio_privacy.py` records
  every file opened for writing in the parent, the Phonon STT child, and the isolated Phonon TTS child
  during a real capture, transcription and synthesis, and asserts none. Whisper and Phonon TTS run in
  killable child processes with request deadlines, so a stuck native call cannot leave the microphone open.
- Whisper loads a local model folder with `local_files_only=True`. Phonon 40m loads its models and voices
  from local folders on CPU with normalization disabled (`lang="none"`). The default Phonon-2.5 STT sidecar
  receives PCM over stdin and returns text over stdout, with no audio file. Text cleanup stays in
  `daemon/speech_cleanup.py`. There is no cloud TTS path and no runtime model download.
- Transcripts become normal messages in the opencode session. Logs record counts, device names,
  durations, states and the type of an unexpected error, never transcript or answer text. The daemon log
  is `%TEMP%\opencode\voice.log`, 1 MB with two backups. The TUI trace is
  `%TEMP%\opencode\voice-plugin-trace.log`, same limits.
- With `speechRewrite` on, a final answer of 1,000 characters or fewer that contains code or a path goes
  to the session's selected model for a spoken rewrite. It uses the same provider and model as the
  answer. Permission and confirmation prompts are never rewritten.
- In Voice Setup, a reply that local matching cannot understand goes to the session's model, like a
  prompt. Trial settings and device choices travel as per-request overrides and are never saved before
  the final spoken yes.
- The daemon listens on `127.0.0.1` only (protocol 7). Every route except `/hello` needs a proof made with
  the per-install token at `~/.config/opencode/voice/client-token`, shared by TUI and Desktop, never sent
  and never logged. The token file and its folder get an owner-only ACL on Windows and mode `0600` on
  POSIX. The daemon replaces the token when it starts. A used request nonce is refused for 15 minutes, so a
  captured request cannot be replayed. It rejects unexpected `Host` and `Origin` headers, non-JSON POST
  bodies, missing proofs and wrong protocol responses. The daemon and the plugins prove to each other that
  they know the token before anything private is sent. Another program that takes the port first receives
  no token, prompt or answer, and cannot return a false transcript. It can only block voice mode. A process
  running as the same Windows user, or as an administrator, can read the token file and is not stopped.

Architecture, routes, ownership and manual gates: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Development

```powershell
uv sync --locked --extra dev --extra phonon
npm ci
.\scripts\check.ps1                  # pytest with coverage report, ruff, both typechecks, JS tests, whitespace check
.\scripts\check.ps1 -Integration     # adds local model tests and the paid OpenCode contract test
.\scripts\restart-daemon.ps1         # restart the running daemon so it loads new daemon code
```

The default sync does not install Whisper. For Whisper work add `--extra whisper`:
`uv sync --locked --extra dev --extra phonon --extra whisper`. A sync without `--extra whisper` removes the
`faster-whisper` package.

`npm test`, `npm run test:integration` and `npm run typecheck` run the same commands. GitHub Actions runs
the standard gate on every push to `main` and every pull request (`.github/workflows/check.yml`, Windows
runner, no models needed). `check.ps1 -Integration` sends a real prompt to the configured model and costs
money. Run it only when you accept that cost.

To update, leave voice mode and stop the daemon before replacing its environment. Preserve local changes,
update the clone, and rerun `scripts\install.ps1` with the original options. If you use Whisper, pass
`-WithWhisper`; the default sync removes the `faster-whisper` package. Run the checks, restart with
`.\scripts\restart-daemon.ps1`, and verify `/voice-doctor` and the new PID. A daemon keeps the code it
loaded at start, so restart it to load changes.

## Known limits

- Desktop GUI plugin API contract 1.22 is experimental and may change between Desktop releases.
- `mod+shift+space` can conflict with a Desktop binding. Rebind it in Settings > Shortcuts.
- The TUI has no public composer-insert API. Review uses an editable dialog.
- No live partial transcript and no voice interruption while the model works. Voice languages are French
  and English only.
- Phonon 40m runs on CPU with no fallback engine. If a model fails to load or synthesize, speech fails
  with an error until the model is repaired.
- Whisper is optional and is not installed by the default installer. Install the package and model with
  `-WithWhisper`, or add `--extra whisper` to `uv sync` and run `scripts\download_assets.py --whisper` for the
  model only. Then set `sttEngine` to `"whisper"`. A sync without `--extra whisper` removes the package.
- Voice stop commands while an answer plays work on headphones. On speakers they work when Windows echo
  cancellation is available. Otherwise stop the answer with the key or the pill.
- Complex multi-field forms and sub-agent prompts fall back to the screen.
- The speech rewrite adds one model call only when an answer contains code or a path and is 1,000
  characters or fewer.

## Project documents

Project page: https://malaccamaxgit.github.io/opencode-voice/ (served from the `docs/` folder).

- [docs/USAGE.md](docs/USAGE.md): voice loop, commands, stop commands, permissions, answer cleanup and limits.
- [docs/CONFIGURATION.md](docs/CONFIGURATION.md): every config key, voices, plugin options and environment variables.
- [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md): common failures, runtime folders and uninstall.
- [docs/STT_VALIDATION.md](docs/STT_VALIDATION.md): reproducible FLEURS evaluation and validation limits.
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): components, routes, ownership, state machine and manual gates.
- [Interactive diagrams and narrated tour](https://malaccamaxgit.github.io/opencode-voice/#diagrams-and-narrated-tour): six Archify pages (architecture, voice turn, permission approval, voice states, audio dataflow, engine contracts) and a 100 s narrated video.
- [docs/ADDING_AN_ENGINE.md](docs/ADDING_AN_ENGINE.md): how to add a TTS or STT engine, or one voice.
- [CONTRIBUTING.md](CONTRIBUTING.md): how to set up a development copy, run the checks and send a change.
- [SECURITY.md](SECURITY.md): how to report a vulnerability privately.
- [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md): expected behaviour in this community.
- [CHANGELOG.md](CHANGELOG.md): release notes.
- [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md): licenses of the dependencies and model assets.

## License

The code in this repository is released under the [MIT License](LICENSE). The Phonon 40m model weights are
licensed CC BY-NC 4.0 and do not allow commercial use. Phonon voices are Apache-2.0 and the ptts runtime is
MIT or Apache-2.0. Model weights and the CUDA runtime are not in this repository. They keep their own
licenses and are downloaded by `scripts/download_assets.py` after you accept their terms. See
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
