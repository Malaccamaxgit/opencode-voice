# Security Policy

## Supported versions

Security fixes apply to the 0.9.x release line.

## Reporting a vulnerability

Report vulnerabilities privately through GitHub Security Advisories:

https://github.com/Malaccamaxgit/opencode-voice/security/advisories/new

Do not open a public issue for a vulnerability. Include the affected version (shown by `/voice-doctor`), the
steps to reproduce, the impact and any suggested fix. We aim to acknowledge a report within 7 days and will
tell you when a fix is released. Do not include real transcripts, audio or client tokens in a report.

## Scope

In scope:

- The local daemon HTTP API: loopback binding, token handling, Host and Origin checks, JSON-only POST
  bodies, ownership checks and the refused late requests of a released run.
- Permission and confirmation handling: any answer wrongly parsed as approval or as "Always allow", and any
  request that voice can approve although part of it was not read out or was spoken without a symbol.
- Audio and transcript privacy: audio and transcripts must stay in memory, and logs must not contain them.
- The TUI and Desktop plugins, including their daemon transport and token handling.

Out of scope:

- An attacker who can already run code as the same Windows user. The client token file is readable by that
  user by design.
- Another person, or a recording, that the microphone hears. Voice mode does not identify the speaker.
- Another local program that takes the daemon port first and only blocks voice mode.
- Vulnerabilities in opencode, faster-whisper, Phonon 40m, ptts, the CUDA runtime or other dependencies.
  Report those to their maintainers.
- Accuracy of speech recognition or speech synthesis.

## Design notes

- The daemon listens on `127.0.0.1` only. Every route except `GET /hello` needs an HMAC proof made with
  the per-install token in `~/.config/opencode/voice/client-token`. `GET /hello` lets a plugin check that
  the program on the port knows the token before sending anything more. The daemon proves itself the same
  way first, and signs every answer. It rejects unexpected `Host` and `Origin` headers and non-JSON POST
  bodies.
- The token file and its folder get an explicit owner-only ACL on Windows and mode `0600` or `0700` on
  POSIX. The daemon replaces the token when it starts, and `python -m daemon.auth --rotate` replaces it on
  demand. A used request nonce is refused for 15 minutes so a captured request cannot be replayed in that
  window.
- Speech recognition and synthesis run locally. No audio, transcript or prompt is sent to a cloud speech
  service. Prompts do reach the model configured in the opencode session.
- In Voice Setup, a reply that local matching cannot understand goes to the session model with the setup
  settings and the audio device names. Other config keys are not sent.
- Logs contain counts, device names, durations, states and the type of an unexpected error. They never
  contain transcript or answer text.
