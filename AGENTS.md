# opencode-voice rules for coding agents

Project: local voice for opencode TUI and Desktop (this repository). See `README.md` and
`docs/ARCHITECTURE.md`.

## Checks

- Standard gate: `.\scripts\check.ps1` (pytest unit with a line coverage report for `daemon/`, `ruff check`,
  `ruff format --check`, both `tsc -p`, JS tests, `git diff --check`).
- Model gate: `.\.venv\Scripts\python.exe -m pytest -q -m integration tests\test_listen_pipeline.py tests\test_audio_privacy.py tests\test_tts_engine.py`.
- After changing `daemon/` code, restart the live daemon with `.\scripts\restart-daemon.ps1` before reporting
  done. Do not ask the owner. Verify the new daemon PID started after the edit. A daemon keeps the code it
  loaded at startup.
- `.\scripts\check.ps1 -Integration` also runs `tests\test_opencode_contract.py`, which sends a real
  prompt to the configured model and costs money. Run it only when the user asks.
- `tests\test_audio_privacy.py` and `tests\test_listen_pipeline.py` are integration tests and need the local
  models. The owner allows the model gate to run without asking, after a change to the listen or speak
  pipeline. The paid `tests\test_opencode_contract.py` test still needs an explicit request.
- Tests use a temporary config directory (set by `tests/conftest.py`). Never write to the user's live
  `~/.config/opencode/voice` from a test or check.

## Hard rules

- Never write audio or transcripts to disk. Capture, synthesis and playback stay in memory; logs record
  counts, devices, durations, states and the type of an unexpected error. Do not add voice cloning.
- One selected TTS engine runs at a time. There is no fallback engine. A failure is an error.
- Models load only from local folders. Do not call ptts normalization or the voice catalog at
  runtime. Text cleanup stays in `daemon/speech_cleanup.py`.
- Permission parsing fails closed. Any unclear, negated or contradictory answer must never approve,
  and must never select "Always allow". Every word of an approval must be a known answer word or filler.
- A permission can be approved by voice only when all of it was read out: `permissionRequest().whole` and
  `verbatim: true` from `/speak`. Otherwise offer Deny only. A missing `verbatim` counts as false.
- Never send a permission or confirmation prompt through the speech rewrite. Only final answers are
  rewritten.
- A spoken stop command must be the whole utterance. It is never sent as a prompt and never answers a
  permission, except that a bare "stop" or "arrête" there still means Deny.
- A transcript that was not sent is kept as a draft, never dropped.
- While an answer plays, the microphone hears stop commands only. Other speech is never sent, stored or logged.
  Never pass `watch_stop` for a question or a confirmation.
- An uncertain transcript is sent only after a clear spoken yes.
- Voice Setup saves only after a deterministic spoken yes to a recap that was read out in full. The model may propose settings and never saves.
  Trial values travel as request overrides and are never written to the config.
- Ask a permission aloud only while the host window shows it (`isPermissionPending`). A request the
  window answers itself, by auto-accept or a permission rule, is never asked by voice.
- English speech spells clock times in 24-hour words (`22:44` becomes `22 hours 44`). The English voice
  must never read a numeric time as AM or PM.
- Tests never open a real microphone or speaker. Use fake streams, fake engines and fake hosts.
- Never send the client token. Both sides send proofs (`daemon/auth.py`, `gui/voice_secure.ts`); change them together.
- The daemon binds `127.0.0.1` only with proof auth, Host/Origin checks and JSON-only POST bodies. Never
  log the client token.
- Runtime files (config, token, models, logs, `node_modules`, `.venv`) stay outside git.
- Keep the daemon windowless (`pythonw.exe`); never fall back to a console python.
- Voice defaults stay `noemie` (French), `easton` (English) and `speed` 1.2.

## Structure

- `gui/voice_core.ts`: host-neutral state machine and turn logic. Shared by both shells; no host imports.
- `gui/voice_constants.ts`, `voice_text.ts`, `voice_events.ts`, `voice_prompts.ts`, `voice_answer.ts`: pure
  functions and constants. No state and no host calls. Never copy a helper from `voice_text.ts` into a shell.
- `gui/voice_secure.ts`: signs requests and verifies the daemon. No host imports.
- `gui/voice_client.ts`: shared daemon HTTP client and doctor lines. Host supplies transport, token,
  spawn, message pages, toasts and trace.
- `gui/voice_adapter.ts`: shared pass-through voice adapter functions for both shells. It receives the
  client and `generateText`, imports no host API and owns no state.
- `gui/voice_dialog.ts`, `gui/voice_dictation.ts`: parts of the core. They receive core functions and own no state.
- `tui.tsx`, `gui/init.ts`: shells only (host calls, dialogs, rendering). `tui_support.ts` holds the TUI trace
  and token, `gui/settings_page.ts` the Desktop Settings page.
- `daemon/`: `service.py` (ownership, listen, speak), `http_api.py` (routes, guards), `catalog/` (static
  engine data: IDs, voices, pins, settings, texts), `stt/` (recognition contract, registry, adapters),
  `tts/` (speech synthesis contract, registry, adapters), `inference_worker.py` (generic killable child
  process), `vad.py` (speech detector contract), `audio_io.py`, `languages.py` (language list parsing),
  `config.py`, `config_store.py` (config save and transactions through `ConfigHost`, while the service keeps
  the live config), `paths.py`, `auth.py`, `wake_word.py`, `wake_gate.py`, `speech_split.py`, `cuda.py`,
  `logs.py`, `errors.py`.
- `daemon/speech_text.py` only re-exports. Edit `speech_cleanup.py`, `transcripts.py` or `answers.py`.
- Dependency rule: `http_api -> service -> stt, tts, vad, audio_io -> catalog, paths, errors`.
- `tests/test_architecture.py` enforces exactly these rules:
  - `catalog/` imports only the standard library and `catalog/`.
  - `paths.py` and `errors.py` import no other `daemon` module.
  - `stt/`, `tts/`, `vad.py` and `audio_io.py` never import `service`, `http_api`, `config` or `config_store`.
  - `config.py` imports only `catalog`, `paths`, `errors`, `text_normalize` and `languages`.
  - `config_store.py` reads no private member of its host.
  - Only `http_api.py` and `__main__.py` import `service`. Only `__main__.py` imports `http_api`.
  - Only `tts/phonon.py` imports `ptts`, only `stt/whisper.py` imports `faster_whisper`, and only `stt/`
    imports `fermion`.
  - No engine ID appears in a string literal (docstrings excluded) in `daemon/` outside `catalog/`, `stt/`
    and `tts/`, or outside comments in `gui/`, `types/` and the TUI files. `scripts/` is not checked.
  - No engine setting key appears as a string or an identifier in that shared daemon code, or outside
    comments in those UI files.
- `types/voice.d.ts`: every shared shape. Never use `any`; take `unknown` and check it, or add the shape here.
- After changing `daemon/`, run the standard gate; after changing `gui/voice_core.ts` or
  `gui/voice_client.ts`, run the JS tests and both typechecks.
