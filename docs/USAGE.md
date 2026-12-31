# Using opencode-voice

## Commands and controls

TUI: `F9` or `/voice` toggles voice mode on the current session. While speaking it stops speech and
listens again. While thinking or starting it leaves voice mode without interrupting the model.

- `/dictate` records one utterance and opens an editable review dialog. Enter sends. Esc keeps the draft
  for the next `/dictate` in that session.
- `/voice-mic` and `/voice-output` pick the microphone and output device.
- `/voice-voice` picks the language, then the voice.
- `/voice-speed` picks the speech speed.
- `/voice-audio` picks headphones or speakers.
- `/voice-setup` starts the guided Voice Setup conversation.
- `/voice-wake` turns the wake word on or off and edits the phrase.
- `/voice-test-output` plays a short sample and reports the device.
- `/voice-doctor` shows protocol, models, devices, owner, last error and log sizes.

Desktop: a **Voice** pill sits above the composer. Click it or press `mod+shift+space` to toggle voice
mode. `/voice`, `/dictate`, `/voice-setup`, `/voice-settings`, `/voice-test-output` and `/voice-doctor`
work as slash commands.

**Settings > Voice** has a **Start guided setup** button and these rows:

- **Engines:** **Recognition engine** and **Speech engine**. Each shows only when two or more engines of that
  type are installed. A change applies after the daemon restarts.
- **Audio:** **Microphone**, **Audio output**, **Wake word** and **Audio setup**.
- **Speech:** the settings of the active engines, such as **Speech model**, then **French voice**,
  **English voice**, **Rewrite answers for speech**, **Speech speed**, **End-of-turn pause**,
  **Send voice prompts automatically**, **Stop voice mode when Windows locks**,
  **Play a short beep when voice mode starts**, **Voice mode timeout**, **Test audio output** and **Devices**
  (**Refresh**).
- **Diagnostics**, the same lines as `/voice-doctor`.

The speech model setting picks dedicated models per language or one multilingual model.

`/dictate` and review mode insert the transcript into the composer. With auto-send off, voice mode
inserts the transcript and leaves voice mode.

## Voice loop

![The voice loop, from speech to answer: capture ends on silence, auto-send or review sends the prompt, and a valid final answer is spoken before listening resumes](diagrams/voice-loop.svg)

*Figure 1. One voice turn. A guessed word asks for a clear yes before sending. A busy session waits without capturing. Failed, interrupted or empty turns speak nothing.*

Interactive versions with verified source citations: [permission approval](https://malaccamaxgit.github.io/opencode-voice/diagrams/archify/approval.html), [voice mode states](https://malaccamaxgit.github.io/opencode-voice/diagrams/archify/states.html), [audio dataflow](https://malaccamaxgit.github.io/opencode-voice/diagrams/archify/audio-flow.html), [one voice turn](https://malaccamaxgit.github.io/opencode-voice/diagrams/archify/turn.html), and the [100 s narrated tour](https://malaccamaxgit.github.io/opencode-voice/diagrams/archify/voice-turn-narrated.webm).

1. Speak. About 1.2 s of silence ends the turn by default (`silenceMs`). Short replies are kept.
2. The transcript goes to the current session, or into review when auto-send is off. Desktop review inserts
   the transcript into the composer. The TUI review dialog is editable.
3. A successful turn speaks its own final answer and reopens the microphone. With `speechRewrite` on
   (default), the plugin asks the session's selected model for a spoken rewrite only when the final
   answer contains code or a path, for example inline code, a code block, a drive path or a relative
   path, and is 1,000 characters or fewer. Paths and code are explained in natural words. Plain answers
   and longer answers skip the extra model call. If the rewrite fails, is empty or takes more than 15
   seconds, the original answer is spoken. Permission and confirmation questions never use this rewrite.
4. Failed, interrupted, empty, ambiguous or unattributed turns speak nothing.
5. A busy session pauses capture until idle. A working turn has no time limit. The inactivity timer does
   not run while the session is busy.
6. Voice mode stays bound to its starting session. Navigating away stops it.
7. The newest window takes voice. The previous window stops with a notice. A second window can take voice
   even while the recognizer models are still loading.
8. When the recognizer had to guess a word, voice mode reads the transcript back. Only a clear yes sends
   it. Anything else keeps it as a draft and listens again.
9. A spoken stop command leaves voice mode. It says "Mode vocal arrêté." or "Voice mode stopped.".
10. Voice mode stops itself after `voiceModeTimeoutMinutes` without speech (default 15 minutes). The
    timer runs only while voice mode waits for a prompt. It pauses during a turn, a review dialog and a
    spoken answer. A no-speech result keeps the same deadline. Set it to `0` to disable the timeout.
11. When `stopOnLock` is true (default), voice mode stops when the Windows session locks. It releases the
    microphone, cancels speech and shows a notice. The core checks the lock state every 5 seconds. Set it
    to `false` to keep voice mode active across a lock. A failed lock check never stops voice mode.
12. When `beepOnStart` is true (default), starting voice mode plays one short tone in memory on the
    configured output device before the microphone opens. It checks the output device without speech. A
    beep failure is traced and never stops voice mode. Set it to `false` to disable the tone.

## Drafts and unsent speech

A transcript that was not sent is kept as a draft, never dropped. This includes a transcript heard when
the session changes, when voice mode stops during a review dialog (the edited text is kept), when the
session becomes busy, when sending fails and when dictation review or sending fails.

Desktop keeps drafts and inserts them into the composer on the next `/dictate`. The TUI review dialog
keeps the draft for the next `/dictate` in that session.

A spoken stop command is never kept as a draft. Speech heard while an answer plays is never stored.

## Spoken stop commands

The whole utterance must be the command.

| Where | French | English |
|---|---|---|
| While listening | "Arrête", "Arrête d'écouter" | "Stop", "Stop listening" |
| While listening, answering a question or hearing an answer | "Arrête le mode vocal", "Arrête la voix", "Quitte le mode vocal" | "Stop voice mode", "Stop the voice", "Exit voice mode" |
| While hearing an answer on headphones: ends the answer only, then listens | "Arrête", "Arrête de parler", "Tais-toi", "Silence" | "Stop", "Stop talking", "Be quiet" |

A sentence that only contains the word, such as "Stop the server", is sent as a prompt. During a
permission question, "stop" or "arrête" alone means Deny. `/dictate` keeps these words as text.

## Headphones or speakers

Set `audioSetup` to `auto` (default), `headphones` or `speakers` in the config, with `/voice-audio` in
the TUI or with **Settings > Voice > Audio setup** in Desktop. Any other value becomes `auto`.

With `auto`, the daemon reads the Windows default output device type through the Core Audio endpoint
property. Speakers, line level, S/PDIF, HDMI or DisplayPort monitor speakers and unknown or undetectable
outputs use `speakers`. Headphones and headsets use `headphones`. If `outputDevice` is pinned, detection
uses the matching Windows render endpoint. An unknown or ambiguous device uses the safer `speakers` mode.
Use explicit `headphones` or `speakers` when detection cannot tell, for example with some Bluetooth
hands-free devices. Detection reads the Windows device property only. It writes no audio or transcript.

| Setup | During an answer | After an answer |
|---|---|---|
| `headphones` | With `stopWhileSpeaking` true (default), the microphone stays open for stop commands only. Anything else said then is ignored and never sent, stored or logged. Set `stopWhileSpeaking` to `false` to keep the microphone closed. | Listening resumes. |
| `speakers` | On a supported Windows endpoint, Windows communications echo cancellation opens the microphone for stop commands only during an answer. If the endpoint cannot expose active echo cancellation with the selected output as reference, the microphone stays closed; stop the answer with the key, the pill or the shortcut. The TUI status line shows the configured toggle key. The Desktop pill shows `mod+shift+space`. | Listening waits 400 ms after playback ends. A transcript of four words or more that mostly repeats the last spoken answer and starts within 1.5 s of playback is dropped as echo. Short replies such as "Deny", "Oui" and "Allow once" are never treated as echo. |

In both modes the microphone is closed while the model works and while a permission or form question is
read out. Use the key or the pill then.

On speakers, the daemon keeps the last spoken text in memory only to recognise its own echo. It clears
the text on claim, release and close and never writes it to a log. Echo cancellation is available only
when Windows reports an active acoustic echo cancellation effect on the selected capture endpoint and
accepts the selected render endpoint as its reference. The tested open-audio path is the Logitech BRIO
microphone with the LG HDR WQHD+ monitor using the French Noémie voice. The Windows virtual Steam
microphone has no such effect and stays key-only. Bluetooth and other capture endpoints can differ.

The helper opens one Windows communications capture stream per answer and streams cleaned PCM to the
daemon in memory. It writes no audio or transcript. If the helper cannot start, is unsupported, loses the
stream or fails during an answer, the stop watch closes and playback continues. The key, pill and shortcut
still stop the answer. Headphones and headsets never start the echo-cancellation helper. Prompts,
questions and permission confirmations never open it.

The TUI and Desktop status lines show the configured key for interrupting an answer on speakers.

## Wake word

`wakeWordEnabled` is off by default. Turn it on with `/voice-wake` in the TUI or with **Settings > Voice > Wake word** in Desktop. `/voice-wake` also opens a prompt for the phrase.

With `wakeWord: "auto"`, the wake phrase is the primary configured voice name. With the default French voice, the phrase is “Noémie”. The written forms “Noémie”, “Noemie” and “Noemi” match, ignoring case, accents and punctuation. A custom phrase such as “Open Code” overrides the voice name.

When enabled, voice mode stays armed and ignores utterances that do not start with the wake phrase. The command can follow the wake phrase in the same utterance: “Noémie, ouvre le fichier” handles only “ouvre le fichier”. If the wake phrase is spoken alone, the daemon opens the command capture before returning the wake status, so the first words are not clipped while the status updates. Command listening stays armed for the next utterance within 15 seconds. The wake phrase is never sent as a prompt, stored as a draft or logged. After the command, voice mode is armed again. "Arrête" during an answer still works without the wake word. An explicit stop such as "Arrête le mode vocal" or "Stop voice mode" also works without the wake word. A bare "Arrête" stays gated by the wake word.

The gate uses the existing local VAD and the active STT engine, Phonon by default or the optional Whisper engine. Non-matching speech is processed locally to check the phrase and then dropped. It is not sent, stored or logged. This adds recognizer work for background speech in a noisy room. Use `autoSend: false` if a false wake should open review before sending.

## Voice Setup

`/voice-setup` starts the guided setup in the TUI. In Desktop, use `/voice-setup` or **Start guided setup**
at the top of **Settings > Voice**. The conversation runs in French or English: it first asks which language
to use, then asks what you would like to change, or invites you to say "guide moi" or "guide me".

Setup goes through the sound devices, spoken language (French, English or Both), STT engine choice when both
engines are installed, voice for each configured language, pace, wake word, sending behaviour and optional
extras. Each question gives a short explanation of what the setting does or what each choice implies, so the
conversation stays brief. Say "aide" or "help" at any question for the longer explanation. The spoken-language
answer sets `spokenLanguages` only. Choosing French or English makes STT assert that language and skip
detection. Choosing Both keeps per-utterance detection with a near-tie bias toward the primary TTS language. TTS
languages and installed TTS assets are not changed by this answer.

When the default Phonon CPU engine and the optional Whisper engine are installed, setup offers the engine choice
with Phonon first. The setting is startup-only: it is saved like the other choices, and the daemon applies it on
its next start. Each choice is
spoken before it is kept. Voice samples, test phrases and device trials use per-request overrides. A trial output
or microphone that does not get a clear yes twice goes back to the previous device. Nothing is written to the
config until the final summary gets a clear spoken yes. An uncertain yes repeats the question. The model may
interpret a free reply and propose settings, but only the final yes saves them.

![When Voice Setup saves: choices stay as pending overrides, the recap must be read in full, and a clear, certain spoken yes makes one save step for live settings and a startup-only engine choice](diagrams/setup-save.svg)

*Figure 2. Voice Setup writes nothing until the recap was read in full and a clear, certain spoken yes arrives. Cancel, two silences, a Windows lock, a takeover, an uncertain yes or a yes from the model do not save.*

At any question:

- "répète", "passe", "retour", "aide" (French) or "repeat", "skip", "back", "help" (English) move through
  the conversation. "c'est tout" or "that's all" goes to the summary.
- "annule", "laisse tomber" (French) or "cancel", "never mind" (English) stops setup without saving.
- Two silences in a row stop setup without saving. The toggle key stops a question while it plays and
  listens again, and ends setup in any other state. A Windows lock ends setup without saving.

A reply that local matching cannot understand goes to the session's model, like a prompt. It goes with the
question, the setup settings and their allowed values, and the names of your audio devices. Other config keys
are not sent. The trace
records the interpretation stage, the intent and the setting key names, never the reply text or values.

## Permission and form questions

![Can this request be approved by voice: only when the window shows it, the whole request was read with complete playback, and the answer is clear and not negated](diagrams/permission-approval.svg)

*Figure 3. A permission can be approved by voice only after the three checks pass. A request answered by opencode itself is skipped silently, a request that was not read in full offers Deny only, and an unclear answer stays on screen.*

A permission is announced by voice only while the opencode window shows that request on screen. A request
that opencode answers itself, in auto-accept mode or by a permission rule, is skipped silently and voice
mode keeps waiting for the answer. Permission and form prompts with one string, boolean or single-choice
list are announced, answered by voice and confirmed. Unclear, negated or contradictory answers, and
questions, fall back to the screen. Prompt language follows the last heard voice language. Prompts from
sub-agents (another session) stay on screen.

You can approve a permission by voice only when the voice read the whole request and playback was not cut
short. The question names every symbol instead of letting speech drop it: `|` is "pipe", `;` is
"semicolon", `*` is "star", `.` is "dot" and `/` is "slash". In French, the same names are used where the
voice says them clearly ("pipe", "trait d'union", "slash"). The French voice swallows "arobase" (`@`), so
a French request with `@` can only be denied by voice.

A request that is long, has several lines, contains a link or code that speech replaces with a cue, or
holds a character the voice cannot name can only be denied by voice. Approve it on screen. The question
also says what "Always allow" covers.

Permission requests can carry extra details (`metadata`). Short single-line fields the voice can name are
read aloud after "Details" and still allow approval. Any field that is long, multiline, nested or
malformed is not read. The request then says "More details on screen." and allows Deny only. This includes
an `edit` request, which carries the changed files and diff, so edit permissions are approved on screen.

The trace records only the permission metadata key names, never their values.

## Spoken answers and cleanup

Long answers are cleaned deterministically and capped at `maxSpeakChars`. Code blocks, tables and raw
URLs become short localized cues. Short inline code is summarized: a list such as `["fr", "en"]` becomes
"fr and en", `print()` becomes "print", and a simple assignment or expression is spoken in words.
Complex short snippets become "a short code snippet". File names and paths are still read aloud, even
long paths or paths with a drive letter. A dot with no space after it, such as in `jane.doe`,
`document.txt` or a spoken URL, is read as "point" in French or "dot" in English. A sentence period
followed by a space, or at the end of the phrase, stays a pause. An ellipsis stays a pause. A sentence
period or comma right after a closing quote stays punctuation. A period or comma right after a bare URL
such as `www.example.com.` stays punctuation too. In English, `e.g.` and `i.e.` are said as "for
example" and "that is". Dotted initials such as `U.S.` are read as letters. A parenthetical is spoken as
"entre parenthèses, ..." in French or "in parentheses, ..." in English. A numeric parenthetical such as
`(1)` adds "le chiffre" or "the number". Empty parentheses after a word, as in `print()`, are not spoken.
Inline code longer than 40 characters becomes a cue.

English clock times are spoken in 24-hour words: `22:44` is read as "22 hours 44", `10:44 PM` and
`5 p.m.` as "22 hours 44" and "17 hours". French voices already read `22:44` in 24 hours.

Common units and math symbols are spoken in the answer language: `−8 °C` becomes "minus 8 degrees
Celsius" or "moins 8 degrés Celsius", `50 km/h` "50 kilometers per hour", `5 m²` "5 square meters",
`5 m³` "5 cubic meters", `30 s` "30 seconds", `≈ 10` "about 10" and `± 2` "plus or minus 2". Fractions
and mixed numbers are spoken in words: `1/2` "one half", `3/4` "three quarters", `2 3/4` "2 and three
quarters", and Unicode fractions such as `⅓` also work. Paths, URLs, identifiers, dates, versions and
number ranges are left alone.

Before playback, the daemon checks each synthesized chunk for a near-silence stall longer than 2 seconds.
It retries synthesis once. If the second result also stalls, the answer stops with an error and the
stalled audio is not played.

## Updating

To update, leave voice mode and stop the running daemon before replacing its environment. Preserve local
source changes, update the clone, and rerun `scripts\install.ps1` with the original language, model, and
Whisper options. If you use Whisper, pass `-WithWhisper`; a `uv sync` without `--extra whisper` removes the
`faster-whisper` package. Then run `.\scripts\check.ps1`, run `.\scripts\restart-daemon.ps1`, and verify
`/voice-doctor` and the new daemon PID. A daemon keeps the code it loaded at start. Voice mode spawns a
fresh daemon with the current code after an idle exit.

## Known limits

- Desktop GUI plugin API contract 1.22 is experimental and may change between Desktop releases.
- `mod+shift+space` can conflict with a Desktop binding. Rebind it in Settings > Shortcuts.
- The TUI has no public composer-insert API. Review uses an editable dialog.
- No live partial transcript and no voice interruption while the model works. Voice languages are French
  and English only.
- Phonon 40m runs on CPU with no fallback engine. Dedicated mode loads one model per configured language.
  Multilingual mode loads one model for French and English. If a model fails to load or synthesize,
  speech fails with an error until the model is repaired.
- The speech rewrite adds one model call only when an answer contains code or a path and is 1,000
  characters or fewer. Set `speechRewrite` to `false` to speak the original answer directly.
- Complex multi-field forms and sub-agent prompts fall back to the screen.
- If CUDA cannot load, the optional Whisper engine logs a warning and uses CPU int8. The default Phonon engine is CPU only.
- Voice stop commands while an answer plays work on headphones. On speakers they work when Windows echo
  cancellation is available. Otherwise stop the answer with the key, pill or shortcut.
- Physical device selection and audible output remain manual gates.
