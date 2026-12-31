# Architecture

![How opencode-voice fits together: two plugin shells share one core and daemon client, which call a local daemon over loopback HTTP](diagrams/architecture-overview.svg)

*Figure 1. The TUI and Desktop shells share one core and daemon client. Only the local daemon touches audio and the speech engines.*

Interactive versions with verified source citations: [architecture](https://malaccamaxgit.github.io/opencode-voice/diagrams/archify/architecture.html), [one voice turn](https://malaccamaxgit.github.io/opencode-voice/diagrams/archify/turn.html), [voice mode states](https://malaccamaxgit.github.io/opencode-voice/diagrams/archify/states.html), [audio dataflow](https://malaccamaxgit.github.io/opencode-voice/diagrams/archify/audio-flow.html), [engine contracts](https://malaccamaxgit.github.io/opencode-voice/diagrams/archify/contracts.html), and the [100 s narrated tour](https://malaccamaxgit.github.io/opencode-voice/diagrams/archify/voice-turn-narrated.webm).

## Components

| Part | Files | Role |
|---|---|---|
| TUI shell | `tui.tsx`, `tui_support.ts` | Solid/OpenTUI plugin: commands, slot status line, review dialog, daemon transport. Support file: trace log and token reader |
| Desktop shell | `gui/init.ts`, `gui/settings_page.ts`, `gui/plugin.toml`, `gui/tsconfig.json` | OpenCode Desktop window plugin: Voice pill, commands, Settings > Voice page, daemon transport via `Http.FetchAsync` and the `daemon.auth` token helper |
| Shared core | `gui/voice_core.ts` | Host-neutral voice operation and turn state machine: states, run/operation IDs (voice, dictation, setup), event queue, reconciliation, review, drafting (`submitTranscript` keeps every unsent transcript), permission and form prompts, metadata key trace, answer selection |
| Shared pure modules | `gui/voice_constants.ts`, `voice_text.ts`, `voice_events.ts`, `voice_prompts.ts`, `voice_answer.ts` | States and health contract, text helpers, event reduction, prompt wording and form choices, answer selection. No state, no host calls |
| Prompt dialog | `gui/voice_dialog.ts` | Asks one permission or form question by voice, confirms it and replies. State stays in the core |
| Dictation | `gui/voice_dictation.ts` | Records one utterance and hands it to review. State stays in the core |
| Guided setup | `gui/voice_setup.ts` | Voice Setup conversation loop: language, opening, steps, device and voice trials, recap and save. Receives core functions and owns no core state |
| Setup rules and wording | `gui/voice_setup_steps.ts` | French and English wording, navigation and choice aliases, patch validation, value descriptions, device names, pace words and recommendations. No state and no host calls |
| Setup interpretation | `gui/voice_setup_interpret.ts` | Turns one heard reply into a `SetupReply`: navigation, pace, choices, confirmation, then the session model as the last resort |
| Shared daemon client | `gui/voice_client.ts` | Everything both shells do over HTTP: health and protocol check, daemon spawn and model-load wait, token retry, `/listen`, `/speak`, `/match`, `/claim`, `/hush`, `/release`, answer paging, output test, doctor lines, plus shared config, devices, voices and engine catalogue reads |
| Shared shell adapter | `gui/voice_adapter.ts` | Pass-through voice adapter functions shared by both shells, built from the daemon client and `generateText`: session ID, auto-send and lock queries, speech rewrite, setup host reads and saves, beep, listen, speak, match, turn helpers, daemon claim, hush and release. No host API and no state |
| Daemon entry | `daemon/__main__.py` | `pythonw -m daemon [--port N] [--config-dir DIR] [--debug] [--log FILE]`; binds the port first, then starts model loading |
| Voice service | `daemon/service.py`, `daemon/config_store.py`, `daemon/errors.py`, `daemon/logs.py` | Ownership leases, idle exit, engine loading, listening and speaking pipeline, speakers settle delay and echo guard, rotating log. `config_store.py` handles config saves and transactions through the `ConfigHost` interface while the service keeps ownership of the live config |
| Session lock | `daemon/session_lock.py` | Windows `WTSQuerySessionInformationW` session flags for the lock state. Unavailable returns `None` |
| HTTP API | `daemon/http_api.py` | Loopback server, request guards, routes, status codes |
| Engine catalogue | `daemon/catalog/` | Static engine data with standard library imports only: engine IDs, voices and pinned hashes, setting specs, localised texts, `STT_ENGINES`, `TTS_ENGINES`, `SUPPORTED_LANGUAGES`, `DEFAULT_STT` and `DEFAULT_TTS` |
| STT engines | `daemon/stt/` | `SttRuntime` facade, `RecognizerEntry` registry (`factory`, `installed`, `isolate`), `SpeechRecognizer` contract, shared language policy and confidence gate, default `PhononRecognizer` and `TinylidNative` in an isolated CPU sidecar, optional `WhisperRecognizer` in a killable child process (CUDA float16 with CPU int8 fallback). The service consumes one result shape and capabilities |
| TTS engines | `daemon/tts/` | `TtsRuntime` facade, `SynthesizerEntry` registry (`factory`, `installed`), `SpeechSynthesizer` contract, and the default `PhononSynthesizer` (Phonon 40m on CPU, dedicated or multilingual). `daemon/tts/phonon.py` is the only module that imports `ptts` |
| Inference worker | `daemon/inference_worker.py`, `daemon/cuda.py` | Generic killable child process for Whisper STT and Phonon TTS with load and request deadlines, live config reconfigure, snapshots and worker error types. `daemon/cuda.py` holds the CUDA DLL path helper used only by Whisper |
| VAD | `daemon/vad.py`, `daemon/assets/silero_vad_v6.onnx` | `SpeechDetector` contract and `create_detector`. Each detector carries its `speech_start` and `speech_continue` thresholds, which capture reads. The streaming Silero detector uses the bundled v6 model through onnxruntime with one cached CPU session per process and separate detector state for each capture |
| Audio | `daemon/audio_io.py` | Device enumeration and resolution, PortAudio rescan, VAD endpointing capture, in-memory playback |
| Languages | `daemon/languages.py` | One parser for `languages` and `spokenLanguages` lists |
| Echo cancellation | `daemon/windows_aec.py`, `daemon/windows_aec_helper.cs`, `daemon/bin/windows-aec-helper.exe` | Windows communications AEC helper for stop commands while an answer plays on supported speakers. The key and pill stop path stays available |
| Text | `daemon/speech_text.py` (import point), `speech_cleanup.py`, `speech_split.py`, `transcripts.py`, `answers.py`, `navigation.py`, `text_normalize.py` | Markdown cleanup, spoken units, symbols, fractions and clock times, sentence splitting, transcript guard, echo guard and stop command, fail-closed permission/option parsing, setup navigation matching, phrase normalization and language-code helper |
| Config, auth, wake, paths | `daemon/config.py`, `daemon/paths.py`, `daemon/auth.py`, `daemon/win_acl.py`, `daemon/audio_setup.py`, `daemon/wake_word.py`, `daemon/wake_gate.py` | Config persistence and normalization built from the catalogue, paths for config, models and logs, per-install client token with an owner-only ACL, rotation and replay refusal, Windows Core Audio form-factor detection for `audioSetup: auto`, wake phrase matching and the early command capture. `daemon/config_store.py` runs the save and transaction operations through `ConfigHost` while the service owns the live config |
| Scripts | `scripts/install.ps1`, `scripts/check.ps1`, `scripts/download_assets.py`, `scripts/install-phonon-stt.ps1`, `scripts/audition_tts.py`, `scripts/bench_echo.py`, `scripts/bench_stt.py` | Install with language and model choices, checks, pinned downloads with SHA-256, default Phonon STT assets and opt-in Whisper assets, voice audition without files, in-memory echo and STT benchmarks |

The two shells embed no copy of the core. `tui.tsx` and `gui/init.ts` import `gui/voice_core.ts`,
`gui/voice_client.ts` and `gui/voice_adapter.ts` directly; the Desktop loader resolves `./` modules (confirmed
on Desktop 1.1.1 / contract 1.22). The shells supply only host calls, dialogs, drafts, toasts, trace,
permission and form replies, and state, while `gui/voice_adapter.ts` forwards shared calls to the client.
Host APIs are typed by the `@opencode/plugin` dev dependency. Only the TUI host modules `@opentui/solid` and
`solid-js` keep small ambient declarations in `types/host.d.ts`.

## STT engine architecture

![STT engine architecture: the voice service uses the STT runtime with shared language and confidence policy, a default Phonon adapter backed by a CPU sidecar with tinylid, and an optional Whisper adapter in a killable child process](diagrams/stt-architecture.svg)

*Figure 2. The voice service uses one STT contract. Shared policy owns language choice and confidence thresholds. Phonon runs in an isolated CPU sidecar with tinylid for Both language mode by default. Optional Whisper runs in a separate killable child process with CUDA or CPU fallback.*

## One voice turn

![One voice turn: the core claims voice, listens, sends the transcript to the session, speaks the final answer, and listens again](diagrams/voice-turn.svg)

*Figure 3. One voice turn. The daemon handles audio and speech. The session holds the prompt, events and final answer.*

1. The TUI toggle key (`F9` by default, set by the TUI option `toggleKey`), `/voice`, the pill or `mod+shift+space` calls `core.toggleVoice` / `core.startVoice`. The core
   assigns a run ID and enters `starting`.
2. `ensureSession` uses the routed session or creates a `Voice` session and opens it.
3. `ensureDaemon` (client) checks `/health` for protocol 7, spawns `pythonw -m daemon` if needed, waits
   for `ready`, and reports model errors without waiting further.
4. `claimDaemon` (`POST /claim`) gives voice to this window. The previous owner is cancelled and hushed.
5. `isSessionBusy` is checked before capture. A busy session waits without capturing.
6. `listen` (`POST /listen`) waits for the recognizer in short steps, so another window's `/claim` can take
   voice while models load. `audioSetup` resolves to headphones or speakers before every listen and
   speak: explicit `headphones` or `speakers` wins, and `auto` (default) reads the Windows render endpoint
   form factor through Core Audio (`PKEY_Device_FormFactor`). Headphones and headsets resolve to
   headphones. Speakers, line level, display audio, digital outputs, unknown forms and detection failures
   resolve to speakers. A pinned output device is matched by endpoint friendly name. In effective
   speakers mode `listen` first waits until 400 ms have passed since playback ended, through
   `cancel_event`, so a stop or take-over ends the wait at once. It opens the
   microphone at 16 kHz (native rate plus a low-pass filter when refused), classifies every 32 ms window
   with Silero VAD (speech starts at a probability of 0.5 or more, and a window below 0.35 counts as silence),
   records until `silenceMs` (default 1200 ms) of silence, and takes the speech start time
   (now minus `duration_ms`) before transcribing with the active STT engine using only the configured languages.
   `guard_transcript` drops empty, weak, stock-phrase and impossible-rate results. `is_echo` then drops the
   daemon's own voice (`dropped: "echo"`) when the transcript has four words or more, at least 80 percent
   of its words occur in order in the last spoken text, and the speech began less than 1.5 s after playback
   ended. Short replies are never treated as echo. `match_stop_command` flags a spoken stop command; the
   core then confirms aloud and stops before any review or send. The shared confidence gate marks `uncertain`
   from the active engine's calibrated per-language threshold; with auto-send on, the core reads the transcript
   back and sends it only after a clear yes. Inside a permission or form question only an explicit phrase stops,
   and the question stays unanswered on screen.
7. `shouldAutoSend` reads `/config`. Unknown or unreadable means review. TUI review shows an editable
   dialog (Esc keeps the draft in a per-session map). Desktop review inserts into the composer and stops.
   `submitTranscript` wraps the path from a heard transcript to an accepted prompt. A transcript that
   reaches neither the session nor the composer is kept as a draft in one `finally`: route change, stop or
   lock during review (with the edited text), busy session, failed send, and failed dictation review or
   send. A review result of `inserted` or `done` counts as delivered, so a draft is stored once.
8. After re-checking route and session busy state, `beginTurn` stores the IDs of the newest message page
   as the baseline and `sendPrompt` returns the prompt ID. The prompt counts as delivered once `sendPrompt`
   resolves, even if voice mode stopped while it was on its way.
9. `waitTurn` consumes queued events: `session.execution.succeeded`, `.failed`, `.interrupted`,
   `session.idle`, `permission.asked`, `form.created`. While the session is busy it polls
   `pendingPrompts` every 5 s and asks any prompt not yet handled. A permission is asked only when the host
   window still shows it after a grace period (`permissionGraceMs`, 800 ms; the shell answers
   `isPermissionPending` from its own prompt list). Requests the window answered itself, in auto-accept mode or
   by a permission rule, are skipped silently. Permission and form IDs are marked before asking, so a prompt
   left for the screen is never asked twice. The dialog offers approval only when `permissionRequest` kept the
   whole request and `/speak` answered `verbatim: true`; otherwise it offers Deny only. `permissionRequest`
   reads short single-line scalar fields of `metadata` aloud with the same symbol names, skips a value that
   the request already names, and marks the request not whole when metadata is long, multiline, nested or
   malformed (the question says "More details on screen"). The core traces only the metadata key names.
   When the session is idle, `reconcileTurn` fetches the answer; only an idle session with no answer for 60 s times out.
10. `fetchAnswer` joins up to 10 message pages (cursor `next`) until the prompt or a baseline message is
    found, then `selectTurnAnswer` picks the final assistant message after the prompt. Ambiguous,
    failed, empty or incomplete answers return nothing to speak.
11. Before speaking a final answer, the core checks `speechRewrite` (default on) and `needsSpeechRewrite`.
    Only an answer with inline code, a code block or a path and at most 1,000 characters goes through the
    session generate route (`context.client.session.generate` in the TUI,
    `POST /api/session/{id}/generate` in Desktop). Plain answers and longer answers skip the extra model
    call, and a long answer traces `speech-rewrite-skip` with its character count. The prompt preserves
    every fact and language and asks for paths and code to be explained in natural words. The call times
    out after 15 s. A failed, empty or timed-out rewrite falls back to the original answer. Permission and
    confirmation questions never use the rewrite.
    `speak` (`POST /speak`) then cleans Markdown with one language for the whole answer, caps at
    `maxSpeakChars`, splits into chunks, synthesizes one chunk ahead on one worker while the previous
    chunk plays, and aborts the stream on hush. Cleanup speaks common units and math symbols (`°C`, `km/h`,
    `m²`, `m³`, `s`, `≈`, `±`) and fractions and mixed numbers in words, while leaving paths, URLs and
    identifiers alone. `TtsRuntime.synthesize` applies the `speed` setting to the synthesized audio with a
    pitch-preserving WSOLA time stretch (`audio_io.time_stretch`). It checks the synthesized audio for a
    near-silence stall (more than 2.0 s of near-silence in 20 ms frames below RMS 0.005) and retries
    synthesis once; a second stall is an error and nothing is played. A partly spoken answer is not
    replayed; a speech failure before any audio is retried up to 3 times.
    `verbatim` is true only when every chunk played, with no error and no interruption, and nothing was
    truncated or replaced. With `watch_stop` on `headphones`, a second thread runs the same capture and
    recognition during playback. On `speakers` the same watch runs on the Windows communications
    echo-cancellation helper when it is available. Without it no capture opens during an answer: the TUI
    status line shows the configured toggle key and the Desktop pill shows `mod+shift+space`. A stop
    command hushes the answer; an explicit one also leaves voice mode. Only final answers are watched,
    never questions. The thread ends and closes the microphone before `/speak` returns. PortAudio
    streams open and close under one lock. The cleaned text that played is kept in daemon memory only,
    for the echo guard, and cleared on claim, release and close. Changing `audioSetup` takes effect on
    the next listen or speak.
12. Voice returns to listening. A spoken answer never includes typed prompts or `/dictate` prompts. While the
    core waits for the next utterance, it arms one timer from `voiceModeTimeoutMinutes` (default 15 minutes,
    `0` disables). A no-speech result keeps the same deadline. An accepted utterance clears it. Expiry stops
    voice mode, releases the daemon and shows a notice.
13. While voice mode is active, the core polls the lock state every `lockPollMs` (5 s). The client reads
    `stopOnLock` from `/config` and `workstation_locked` from `/health`. With `stopOnLock` true (default), a
    locked Windows session stops voice mode with reason `workstation-locked` and releases the daemon. A failed
    health query or unknown lock state returns false and never stops voice mode. An unreadable `stopOnLock`
    setting keeps the default on.
14. `ensureDaemon` waits for `health.ready`, which requires both STT and TTS models loaded. After `claimDaemon`,
    the core calls `POST /beep`; the daemon also waits for the STT and TTS readiness events before playing. With
    `beepOnStart` true (default), the daemon plays one 140 ms 880 Hz tone in memory on the configured output
    device before capture starts. A Phonon or Whisper cold load therefore delays the beep until it is ready. The
    answer reports the device, fallback and warning. A beep failure is traced and never stops voice mode.

## Inference worker isolation

Phonon STT, Whisper STT, and Phonon TTS do not run native inference in the daemon process. Phonon STT uses its
length-prefixed sidecar with a 120 s request deadline. Its audio payload limit is 16 MiB, enough for the 180 s
maximum utterance; an oversized payload is refused with `ValueError` and leaves a healthy sidecar running.
Whisper and Phonon TTS use killable child processes with load and inference deadlines
(`OPENCODE_VOICE_INFERENCE_TIMEOUT_S` overrides the default deadline for tests and diagnostics). A timeout, an
exited sidecar, or a lost worker kills that worker and stops the core as a fatal worker error. A request-level
error from a live worker keeps the worker running and is not fatal. The next operation starts a fresh worker.
No audio or transcript is written by these workers.

## Ownership and lifecycle

- `/claim {clientId, generation}` makes the caller the owner. If another operation is listening or
  speaking, the daemon sets the cancel and hush events, waits up to 3 s for it to stop, and returns
  `{claimed: true, took_over}`. A request from a non-owner gets HTTP 409 with `code: "not_owner"`; a
  cancelled listen reports `taken_over: true` so the window that lost voice can show "Voice moved to another window."
  and stop.
- `/release` stops the owner's capture and playback and clears the owner. The core sends one release
  on stop, fail or dispose.
- `/hush` stops playback only (used by a second key press while an answer is speaking).
- A listen cancelled after STT returns never returns the transcript.
- A stop, hush or takeover does not wait for a slow engine. `/speak` stops waiting for synthesis and
  `/listen` stops waiting for transcription. A cancelled listen returns `cancelled`, plus `taken_over` after
  a takeover. The late result or error is never played, logged, stored or returned.
- The engine still finishes the dropped request in the background. The next request to that engine waits
  for it, so the next answer can wait on a slow engine. The request deadline (60 s for TTS, 120 s for STT)
  kills a worker that does not finish. `VoiceService.close()` kills the workers without waiting.
- `/claim` cancels a listen that is still waiting for the recognizer models, so a second window takes
  voice without the 3 s conflict. A claim, a release and `VoiceService.close()` clear the stored last
  spoken text.
- An owner expires after 30 minutes without activity.
- A released run cannot listen or speak again (HTTP 409, `code: "released"`), even when the daemon did not
  know that run as its owner, for example after a daemon restart. A late request therefore never
  reopens the microphone. A new `/claim` starts again.
- The daemon exits after `idleExitMinutes` without meaningful audio activity. Health polling does not
  extend it; starting capture or speech does. The core calls `ensureDaemon` again before speaking an
  answer, so an idle exit during a long turn restarts the daemon. `voiceModeTimeoutMinutes` is separate: it
  stops voice mode in the core, not the daemon process.
- `VoiceService.close()` sets the stop events, wakes waiters, and waits briefly for active work.
- The daemon binds the port exclusively (`SO_REUSEADDR` off on Windows); a second daemon exits with
  code 1 before loading any model.

## HTTP API (127.0.0.1:port, protocol 7)

The client token is never sent. Each call is two requests:

1. `GET /hello` with a new `X-Voice-Nonce`. The daemon answers with its protocol and `instance`, and signs them.
   A plugin that cannot verify this sends nothing more.
2. The real request, with `X-Voice-Proof` over the port, instance, nonce, method, path and body. The daemon
   signs its answer over the port, instance, nonce, status and body.

![One signed daemon call: the client verifies the signed hello, sends a signed request, and verifies the signed answer](diagrams/http-proof.svg)

*Figure 4. One signed daemon call. The client verifies the daemon before it sends the request, and verifies the answer before it uses it.*

Proofs are HMAC-SHA256 with the token as key (`daemon/auth.py`, `gui/voice_secure.ts`). `instance` is random for
each daemon run, so a request captured by another program is useless later. The daemon keeps each accepted
request nonce for 15 minutes and refuses a replay with 401. The daemon rotates the token when it starts, and
`python -m daemon.auth --rotate` rotates it on demand. Both shells refresh the token on a 401 and retry once.
The token file and its folder carry an owner-only ACL on Windows (`daemon/win_acl.py`, current user and
LocalSystem) and mode `0600` or `0700` on POSIX. The ACL is read back after the write and the check fails
closed. If the daemon exits between the two requests and another program takes the port in that moment, it can
read that one request body. It still cannot answer it.

The `Host` must be
`127.0.0.1:port` or `localhost:port`, an `Origin` header must match one of those, and POST bodies must
be `application/json`.

| Method and route | Body | Result |
|---|---|---|
| `GET /hello` | `X-Voice-Nonce` header | `{protocol, instance}`. The only route without a request proof |
| `GET /health` | | Protocol, readiness flags, model errors, engine names, STT device and warning, `tts_device` (empty when the engine reports none), `tts_warning` (`null` when none), devices, owner state, log path and size, version |
| `GET /config` | | Effective config |
| `POST /config` | Patch of live settings | Updated config; startup-only keys are rejected with 400 |
| `POST /config/startup` | Patch of startup-only keys | Persisted config and `restart_required`; running process keeps its current startup values |
| `POST /config/transaction` | `{live, startup}` patches from an approved setup recap | One atomic persisted config, live values applied now, startup values on restart, and `restart_required` |
| `GET /devices` | | Inputs and outputs on the default host API (rescans when idle), and `effectiveSetup` (`headphones` or `speakers`) |
| `GET /voices` | | `engine`, `voicesByLanguage` (`[{value, label, name, gender, wakeAliases}]`), `configKeysByLanguage`, `defaults`, `languages` |
| `GET /engines` | | Static engine catalogue without waiting for models: `stt` and `tts` each with `active` (running engine), `configured` (engine in `config.json`), and `engines` (`id`, `label`, `licence`, `installed`, `languages`, `ask`, `help`, `recap`, `option`, `aliases`); `settings` with `key`, `component`, `engine`, `default`, `startupOnly`, `language`, `choices`, `label` and `hint`. No file path or hash |
| `POST /claim` | owner | `{claimed, took_over}` |
| `POST /listen` | owner, optional `wake_gate` (`false` skips the wake phrase), `overrides` (trial settings), `start_timeout_ms` (5000 to 60000) | Transcript, language, audio metrics, devices, `command` (`stop` or empty), `command_explicit`, `uncertain`, `dropped` (`echo` for the daemon's own voice); or `cancelled` / `reason` / `error` |
| `POST /speak` | `text`, optional `language`, optional `watch_stop`, optional `overrides` (trial settings), owner | Spoken text summary (counts, engine, devices, `interrupted`, optional `error`); `verbatim`, true when nothing was cut or replaced and every chunk played without error or interruption; `command`, `command_explicit`, `command_language` after a spoken stop |
| `POST /beep` | owner | `{played, beep_ms, output_device, output_fallback}` or `{played: false, skipped: true}` when `beepOnStart` is false; optional `output_warning`, or `error` on a beep failure |
| `POST /match` | `mode` (`option`, `confirm` or `exact`), `transcript`, `options` | `{matched}` or `{answer}` |
| `POST /hush` | owner | `{hushed}` or `{ignored: true}` |
| `POST /release` | owner | `{released}` or `{ignored: true}` |

The three config routes reject a language that the engine lacks with 400.

Status codes: 400 invalid input, 401 missing, wrong or replayed proof, 403 unexpected Host or Origin, 404 unknown
route, 405 OPTIONS, 409 conflict (`code` is `not_owner`, `released` or `busy`), 415 non-JSON POST, 500 other errors,
503 daemon stopping or `too many requests` when the nonce cache is full of live nonces.

A 500 also writes one log line with the method, the route and the exception type. The exception message
stays out of the log.

`overrides` accepts only `inputDevice`, `outputDevice`, `audioSetup`, the preview voice keys of the active
engine from the catalogue (for example `phononVoiceFr` and `phononVoiceEn`), `speed`, `silenceMs`, `languages`
and `spokenLanguages`. A value that normalization would change gives HTTP 400. The settings apply to that
request only and are never saved.

## Voice Setup

`/voice-setup` (TUI command, Desktop command and **Start guided setup**) calls `core.startSetup`, an
operation of kind `setup`. `gui/voice_setup.ts` receives core functions the way dictation does. It reads the
saved config, devices and voices from the shell host (`adapter.setup`), asks the language, the opening and
the steps, and ends every path through `finishOperation`, which releases the daemon and clears the operation.

Every `speak` sends pending output device, audio setup, voices and speed as request `overrides`. Every
`listen` sends `wake_gate: false`, `start_timeout_ms: 20000`, the pending input device, and `languages` and
`spokenLanguages: [language]` once the language is known. These overrides never write the config. During steps the status detail starts
with `setup` (`setup 2/6`, `setup recap`) and the TUI status line shows the preview.

`gui/voice_setup_steps.ts` holds the wording, choices, validation, value descriptions, device names, pace
words and recommendations. `gui/voice_setup_interpret.ts` turns one heard reply into a `SetupReply`:
navigation words by exact matching, pace words, offered choices by option matching (never `once` or
`always`), yes or no confirmation, then the session model with an 8 s limit. The model may propose settings
or answer a question and cannot save. At the recap a model yes is unclear. Only a clear, certain spoken yes
at the save question makes one save step, and only when the whole recap was read out: live settings go through
one `POST /config/transaction` carrying both live and startup patches. An ambiguous response is
reconciled by reading the effective config before setup reports the outcome. After an interrupted
or cut recap, a yes reads it again. The trace records the stage, the intent and the setting
key names, never the reply text or values.

The lock monitor runs for voice mode and setup, not dictation. During setup the toggle key hushes a question
that is playing and setup listens again. In any other state it ends setup without saving. A takeover by
another window, a Windows lock, two silences or `annule` also end setup without saving. After a successful
save, only a clear, certain spoken yes to start talking now starts voice mode on the same session. A setting
asked for at that question goes through a new recap and needs its own yes.

## Core states

`off`, `starting` (loading session, daemon or models), `listening` (detail may name a busy session,
dictation or a dropped reason), `reviewing`, `thinking`, `speaking` (detail `prompt` while asking a
permission or form question, `setup ...` during Voice Setup), `paused` (a prompt was left on screen), `error`.

![Core states of voice mode: off, starting, listening, thinking, speaking, reviewing, paused and error](diagrams/core-states.svg)

*Figure 5. Voice mode states. The spoken answer returns to listening; a prompt left on screen pauses the loop until it is answered.*

## Why these choices

- **Goal: decent local voice on CPU, French first.** Speech runs on an ordinary Windows machine with no GPU
  and no cloud speech keys. Phonon-2.5 for recognition and Phonon 40m for synthesis were selected for both
  directions after benchmarking against the alternatives available with French support as of December 2026.
  Those alternatives were similar. The recognition evaluation is in `docs/STT_VALIDATION.md`.
- **One selected TTS engine, no fallback.** `daemon/tts/` holds the `SpeechSynthesizer` contract and a
  static registry. One selected engine runs at a time and there is no fallback engine, so a missing model
  is a clear error instead of a silent switch. The default adapter is Phonon 40m on CPU: three local model
  folders of about 75 MB each (`fr`, `en`, `multilingual`) and the downloaded voice files, with no PyTorch
  and no GPU. Measured steady-state time to first audio is about 20 ms and RTF about 0.04 to 0.05 on this
  CPU. Dedicated mode loads one model per configured language. Multilingual mode loads one model for both
  languages. `phononModel` is live and a change loads the needed model on the next synthesis. Models load
  only from local folders with `lang="none"`. Text cleanup stays in `daemon/speech_cleanup.py`, which
  speaks parentheticals as "entre parenthèses, ..." or "in parentheses, ...".
- **Bundled Silero VAD.** `daemon/assets/silero_vad_v6.onnx` is the Silero v6 model from faster-whisper
  1.2.1, loaded with onnxruntime using the same CPU session options as that package. It does not need
  faster-whisper installed and runs at about 0.06 ms per 32 ms window. One ONNX session is cached for the
  process, while each detector keeps its own recurrent state and context for one capture. A loudness
  threshold lost short replies ("Oui", "Non", "D'accord", "Yes") and counted steady fan noise as speech
  for the full 60 s.
- **Contract-based STT engines.** `daemon/stt/types.py` defines one result shape, capabilities and the
  recognizer and language-identifier protocols. `daemon/stt/language.py` owns language choice for every engine:
  one spoken language is asserted without detection, both use engine scores or an external identifier, and a near
  tie goes to the primary TTS language in `languages[0]` when the top allowed score is at least 0.12. Below that
  low-confidence floor the top detected language is kept. `daemon/stt/confidence.py` is the core confidence gate:
  it resolves the default threshold, per-language thresholds from capabilities, and forced readback from one
  place, so the service carries no engine threshold logic. `daemon/stt/__init__.py` holds a static registry with
  Phonon as the default and optional Whisper. Health lists Phonon when its runtime packages and assets are ready
  and Whisper only when its local model folder exists. The service still owns capture, echo, stop commands,
  permissions and review. Phonon uses the fast C encoder and TDT loop for text and rescores only the emitted
  tokens with dequantized decoder and joint weights in `daemon/stt/phonon_worker.py`, pinned to
  `fermion-research` 0.3.46. The fp32 torch path remains available with `OPENCODE_VOICE_PHONON_SCORE_MODE=fp32`.
  The worker is a sidecar process so its PyTorch stack and native DLL aborts are isolated from the daemon. Both
  engines supply language-specific calibrated lowest-word thresholds through the contract. On 400 real FLEURS
  clips, with 200 held out for validation, the default CPU engine uses 0.35 for French and 0.50 for English, and
  optional Whisper uses 0.45 for French and 0.40 for English.
- **Lowest word probability.** On synthetic French and English speech with background talk it caught 55% of
  the wrong transcripts and held 4 of 485 good ones, all in noise. The average segment score caught 38%
  at a similar error rate. It adds about 8 ms on the GPU.
- **Headphones first, Windows communications echo cancellation on supported open speakers.** On
  headphones the microphone stays open during an answer for stop commands only and no canceller starts.
  On speakers, `daemon/windows_aec.py` starts `daemon/bin/windows-aec-helper.exe` for one answer. The helper
  opens the selected capture endpoint in shared Windows communications mode, sets the selected render
  endpoint as the echo-cancellation reference, verifies that the Windows AEC effect is active, and streams
  cleaned mono float32 PCM over stdout. The daemon feeds that stream through the existing VAD, guarded
  transcription and stop-command match. No third-party canceller library is used. If the helper is
  unavailable, unsupported or fails, the stop watch closes and the key path still stops playback. The
  microphone stays closed during the answer in that fallback. Two WebRTC-based cancellers (`pywebrtc-audio`
  0.2.0 and `aec-audio-processing` 1.0.1) do not pass `scripts/bench_echo.py` because they suppress near-end
  commands, so they are not used. The Windows path supports the Logitech BRIO microphone and the LG HDR
  WQHD+ monitor. The Steam virtual microphone advertises no AEC effect and stays key-only.
- **Optional wake word gate.** `wakeWordEnabled` defaults off. When on, the daemon checks whether each
  guarded transcript starts with the wake phrase. `wakeWord: auto` resolves to the primary configured voice
  name through `daemon/wake_word.py`; a custom phrase overrides it. A phrase followed by words in the same
  utterance returns only the remainder as the command: “Noémie, ouvre le fichier” returns “ouvre le
  fichier”. A phrase alone returns an empty transcript with `dropped: wake` and `wake: true`, then the core
  listens for one command within 15 seconds. The daemon starts a precapture thread immediately after the
  wake-gated capture ends, before transcription and response return, so the next command does not lose its
  opening words while the status updates. A combined phrase and command cancels that precapture. The wake
  phrase is never returned as prompt text or logged. Non-matching speech uses the existing local VAD and
  active STT path and is dropped locally. Claim, release and a completed command clear the armed-command
  deadline. `speed` (0.5 to 2.0, default 1.2) time-stretches
  the synthesized audio with WSOLA in numpy: duration changes and pitch stays the same. 1.0 skips the step.
- **Python daemon.** faster-whisper, CTranslate2, onnxruntime and the ptts Python bindings are Python; the
  daemon keeps one process owning the microphone, models and playback for both surfaces.
- **TypeScript shells with a shared core and client.** The plugin hosts are TypeScript/JavaScript. The
  state machine and the daemon client are host-neutral modules with Node tests; the shells keep only
  host calls, dialogs, settings UI and rendering.

## Tests

The standard gate (`.\scripts\check.ps1`) runs the Python unit tests and prints a line coverage report for
`daemon/`, the Ruff check and format check, both TypeScript projects, the JavaScript tests and
`git diff --check`, with no model files, microphone or speaker. Test areas:

- **Speech text and parsing**: cleanup, spoken units, symbols, fractions and clock times, code and path
  cues, transcript and echo guards, stop commands, fail-closed permission and option parsing, language
  choice.
- **Config, catalogue and audio setup**: normalization, engine settings from the catalogue, numeric limits,
  wake words, form-factor detection and devices.
- **Engine contracts and registries**: STT and TTS conformance for each registry entry, the fake-engine swap
  test, architecture layer, import, engine-name, setting-key and `config_store.py` private-access rules,
  Phonon STT sidecar and Whisper capability thresholds.
- **TTS and STT engines**: voice mapping, dedicated and multilingual modes, live mode changes, missing
  models and voices, no fallback, near-silence stall retry, speed stretch, Whisper CUDA fallback, shared
  language policy and confidence gate.
- **Capture, playback and privacy**: VAD capture with fake streams, resampling, time stretch, device
  resolution, output fallback and hush, Windows echo cancellation, and the in-memory privacy audit hook.
- **Service, HTTP and auth**: ownership, claim and release, engine failures, config transactions, idle
  exit, HTTP routes and guards, nonce cache, token ACL and rotation, log content and port exclusivity.
- **Core, shells and Voice Setup**: the core state machine with scripted events, drafts, permissions,
  speech rewrite, idle timeout and lock stop; Voice Setup wording, interpretation and scripted
  conversations; client transport, HMAC proofs and TypeScript shape rules.
- **Documentation**: the route table in this file lists exactly the routes of `daemon/http_api.py`, the
  engine guide lists the real engine contracts, `config.example.json` has the default config keys, and the
  third-party notices name each runtime dependency.

Integration tests (`tests/test_audio_privacy.py`, `tests/test_listen_pipeline.py`, `tests/test_tts_engine.py`,
`tests/test_whisper_gate.py`, `tests/test_stt_boundary.py`) need local models and are opt-in. The paid
`tests/test_opencode_contract.py` runs only with `check.ps1 -Integration`. `scripts/bench_echo.py` and
`scripts/bench_stt.py` are in-memory benchmarks outside the standard gate and write no audio or transcripts.

## Manual gates

TUI:

- Say "Arrête le mode vocal", then in a new run "Stop voice mode". Voice confirms aloud and leaves.
- Say "Stop the server". It is sent as a prompt.
- During a long answer, say "Arrête". Speech ends and listening resumes. Then "Arrête la voix" leaves voice mode.
- During a long answer, talk about something else. The answer continues and nothing is sent.
- During a harmless permission question, say "stop voice mode". Voice leaves and the question stays on screen.
- Press `F9`, speak French, hear the answer, and listening resumes.
- Say only "oui" and "non" to a harmless permission request. Both are understood.
- Say "autorise pas" to a harmless permission request. It is not approved.
- Trigger a harmless permission request that contains a link. Voice says it could not read all of it, "oui" does
  not approve it, and "refuser" denies it.
- Press `F9` while listening, thinking and speaking. The Windows microphone icon goes away within a second.
- Start voice in the TUI, then in Desktop. Voice moves, and the TUI shows the notice.
- Plug in a headset while the daemon runs. It appears after Refresh.
- A long answer has no obvious gaps between sentences.
- `/voice-doctor` shows both voice names.
- Start voice mode, lock Windows, wait 5 seconds, then unlock. Voice mode is off and the microphone icon is
  gone. Set `stopOnLock` to `false`, lock and unlock, and voice mode stays on.
- Set **Settings > Voice > End-of-turn pause** to a longer value, pause mid-sentence for less than that value,
  and the turn continues. Set it back to 1.2 seconds.
- Start voice mode and do not speak for 15 minutes. Voice mode stops and shows the inactivity notice.
- Start voice mode. One short beep plays on the selected output device before the microphone opens. Set
  `beepOnStart` to `false`, start voice mode, and no beep plays.
- Set `audioSetup` to `speakers`. Start voice mode, ask for a long answer, and confirm the microphone icon
  is absent while the answer plays, the TUI status shows the toggle key, and the Desktop pill shows
  `mod+shift+space`. Press the key or pill to stop the answer. After an answer, speak a phrase from the end
  of the answer within 1.5 s: it is dropped as echo. Say "Deny", "Oui" or "Allow once" as a permission
  answer and confirm it is not dropped. Set `audioSetup` back to `headphones`.
- Trigger a harmless edit permission. Voice says "More details on screen", "oui" does not approve it, and
  "refuser" denies it. A short read permission shows "Details" and can still be approved by voice.
- Optional and paid: `.\scripts\check.ps1 -Integration`.
