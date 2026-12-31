# Contributing to opencode-voice

Thanks for your interest. This page explains how to set up a development copy, run the checks and send a
change.

## Requirements

- Windows 11. The daemon uses the Windows audio stack and the windowless `pythonw.exe`.
- Python 3.12 through [uv](https://docs.astral.sh/uv/), and Node.js 22.19 or newer for the plugin and checks. Locked dependencies require 22.19, and the JS tests import `.ts` files directly without a flag.
- opencode 2.6.7 or newer for a live run.
- Optional: a gated Hugging Face account with the `gradium/phonon-40m-fr`, `gradium/phonon-40m-en` and `gradium/phonon-40m-multilingual` licenses accepted. Model tests need the downloaded Phonon 40m TTS models and the default Phonon-2.5 CPU STT assets. Whisper is optional for its own tests. The unit gate needs no models.

## Development setup

```powershell
git clone https://github.com/Malaccamaxgit/opencode-voice.git C:\path\to\opencode-voice
Set-Location C:\path\to\opencode-voice
uv sync --locked --extra dev --extra phonon
npm ci --no-audit --no-fund
.\scripts\check.ps1
```

`.\scripts\check.ps1` is the standard gate. It runs the Python unit tests, `ruff check .`,
`ruff format --check .`, both TypeScript projects, the JavaScript tests and `git diff --check`, and prints a
line coverage report for `daemon/`. It needs no model files, microphone or speaker.
The default sync does not install Whisper. For Whisper work add `--extra whisper`:
`uv sync --locked --extra dev --extra phonon --extra whisper`. A sync without `--extra whisper` removes the
`faster-whisper` package. `scripts\download_assets.py --whisper` downloads only the model.

Optional local model tests use real models and synthetic audio, with no microphone or speaker:

```powershell
.\.venv\Scripts\python.exe -m pytest -q -m integration tests\test_listen_pipeline.py tests\test_audio_privacy.py tests\test_tts_engine.py
```

With Whisper installed, run its explicit real-model gate separately:

```powershell
.\.venv\Scripts\python.exe -m pytest -q -m integration tests\test_whisper_gate.py --require-whisper
```

The option makes missing Whisper assets fail instead of skip.

`.\scripts\check.ps1 -Integration` also runs `tests\test_opencode_contract.py`. That test sends a real
prompt to the configured opencode model and costs money. Run it only when you accept that cost.

![Which check should I run: the standard gate always, local model tests for audio or model changes, and the paid integration check only when the author accepts the cost](docs/diagrams/check-gate.svg)

*Figure 1. The standard gate is required on every change. Local model tests are recommended when a change touches the audio pipeline or the speech models. The paid integration check is opt-in and costs money.*

To run the plugin itself, register the repository in your opencode configs. See [README.md](README.md#install).
`repoDir` in the plugin options must point to your clone.

## Project rules

These rules protect the core guarantees of the project:

- Never write audio or transcripts to disk. Capture, synthesis and playback stay in memory. Logs record
  counts, devices, durations, states and the type of an unexpected error.
- One selected TTS engine runs at a time. There is no fallback engine. A failure is an error.
- To add a TTS or STT engine, or one voice, follow [docs/ADDING_AN_ENGINE.md](docs/ADDING_AN_ENGINE.md).
- Permission and confirmation parsing fails closed. An unclear answer never approves anything.
- Tests never open a real microphone or speaker. Use fake streams, fake engines and fake hosts.
- The daemon binds `127.0.0.1` only, with proof authentication, Host and Origin checks, and JSON-only POST
  bodies. Never log the client token.
- Keep the TypeScript sources free of `any`. Add the shape to `types/voice.d.ts` instead.
- Read [AGENTS.md](AGENTS.md) before changing the daemon, the core or the shells.

## Sending a change

1. Fork the repository and create a branch from `main`.
2. Keep one change focused. Add or update tests for the behaviour you change.
3. Run `.\scripts\check.ps1` and make sure it passes.
4. Open a pull request and describe the user-visible effect and how you tested it. Note any deviation from
   the project rules.

By contributing, you agree that your contribution is licensed under the [MIT License](LICENSE).

## Reporting bugs and security issues

Open a GitHub issue for a bug, with the version from `/voice-doctor`, the steps and the expected result. Do
not include transcripts or personal audio in a report. Report vulnerabilities privately as described in
[SECURITY.md](SECURITY.md), not in a public issue.
