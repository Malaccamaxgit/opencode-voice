# Adding an engine or a voice

The daemon has static registries and narrow contracts. There is no plugin discovery, no entry points and no
event bus. One selected TTS engine runs at a time. There is no fallback engine.

An engine lives in three places: one data file in `daemon/catalog/`, one adapter in `daemon/stt/` or
`daemon/tts/`, and one registry line. Adding an engine or a voice needs no edit in `daemon/service.py`,
`daemon/http_api.py`, `daemon/config.py`, `gui/` or `tui.tsx`.

## Steps to add an engine

1. Add one data file in `daemon/catalog/` with an `EngineInfo` value named `INFO`.
2. Add one line in `daemon/catalog/__init__.py` that puts the engine in `STT_ENGINES` or `TTS_ENGINES`.
3. Add one adapter in `daemon/stt/` or `daemon/tts/` that implements the contract.
4. Add one registry line in `daemon/stt/__init__.py` or `daemon/tts/__init__.py`.
5. Add model asset pins to `EngineInfo.assets`, keyed by model name. Add one installer function in
   `scripts/download_assets.py` if the engine needs assets. `scripts/download_assets.py` reads the pins
   from the catalogue.
6. Add its missing-model case to `_MISSING_MODEL_CASES` in `tests/test_engine_conformance.py`. Every
   registered engine needs its own case. The conformance test fails with the engine name when its case
   is missing.
7. Add the Python package as an extra in `pyproject.toml` and run `uv lock`. If the engine is optional,
   add a switch to `scripts/install.ps1` that adds the extra, as `-WithWhisper` does.
8. Add the package to `allowed_files` in `third_party_import_violations` in `tests/test_architecture.py`, so
   that only your adapter can import it.
9. Import heavy packages inside `load()`, never at module level. Each registry imports every adapter, so a
   module-level import runs even when another engine is selected, and it fails when the extra is not installed.
10. Set `EngineInfo.languages` for an engine that does not support both languages, for example
    `languages=("en",)`. A TTS engine then lists the same languages in `voices`, `voice_keys` and
    `default_voices`.
11. Never put input text, transcript text or audio data in an exception. Error messages reach the log.
12. If the engine declares settings, add each key with its default to `config.example.json` and to
    `docs/CONFIGURATION.md`. All engines share one set of keys, so start each key with the engine name.
13. Run the conformance and architecture tests. They read the registry and pick up the new engine.

### Complete small TTS example: Acme

Create `daemon/catalog/tts_acme.py`:

```python
from .types import AssetFile, EngineInfo, SettingSpec, Voice

INFO = EngineInfo(
    id="acme",
    label="Acme",
    licence="MIT",
    ask={"fr": "Acme synthetise sur l'appareil.", "en": "Acme synthesizes on this device."},
    help={"fr": "Acme reste local.", "en": "Acme stays local."},
    recap={"fr": "synthese Acme", "en": "Acme synthesis"},
    option={"fr": "Acme local", "en": "Acme local"},
    aliases={"fr": ("acme",), "en": ("acme",)},
    settings=(
        SettingSpec(
            key="acmeVoiceFr",
            default="acme_fr",
            choices=("acme_fr",),
            preview=True,
            label={"fr": "voix francaise", "en": "French voice"},
        ),
        SettingSpec(
            key="acmeVoiceEn",
            default="acme_en",
            choices=("acme_en",),
            preview=True,
            label={"fr": "voix anglaise", "en": "English voice"},
        ),
    ),
    voices={
        "fr": (
            Voice(
                id="acme_fr",
                name="Acme",
                label="Acme (female)",
                gender="female",
                asset=AssetFile(
                    repo="example/acme-voices",
                    revision="0123456789abcdef0123456789abcdef01234567",
                    remote="voices/acme_fr.bin",
                    local="acme-voices/acme_fr.bin",
                    size=123456,
                    sha256="0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
                ),
                wake_aliases=("aky",),
            ),
        ),
        "en": (
            Voice(
                id="acme_en",
                name="Acme EN",
                label="Acme EN (male)",
                gender="male",
                asset=AssetFile(
                    repo="example/acme-voices",
                    revision="0123456789abcdef0123456789abcdef01234567",
                    remote="voices/acme_en.bin",
                    local="acme-voices/acme_en.bin",
                    size=123456,
                    sha256="abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789",
                ),
            ),
        ),
    },
    voice_keys={"fr": "acmeVoiceFr", "en": "acmeVoiceEn"},
    default_voices={"fr": "acme_fr", "en": "acme_en"},
)
```

Register it in `daemon/catalog/__init__.py`:

```python
from . import stt_phonon, stt_whisper, tts_acme, tts_phonon

TTS_ENGINES: dict[str, EngineInfo] = {
    tts_phonon.INFO.id: tts_phonon.INFO,
    tts_acme.INFO.id: tts_acme.INFO,
}
```

Create `daemon/tts/acme.py` with a local-only adapter:

```python
from typing import Any, Callable

import numpy as np

from ..catalog import TTS_ENGINES
from ..paths import models_dir
from .types import SynthesisResult

_INFO = TTS_ENGINES["acme"]


def acme_installed(config: dict[str, Any]) -> bool:
    """Check local files only. Never import the runtime and never download."""
    for voices in _INFO.voices.values():
        for voice in voices:
            if voice.asset is None or not (models_dir() / voice.asset.local).is_file():
                return False
    return True


class AcmeSynthesizer:
    engine = "acme"

    def __init__(self, config: dict[str, Any], log: Callable[[str], None]):
        self.config = dict(config)
        self.log = log
        self._loaded = False

    def load(self) -> None:
        for language, voices in _INFO.voices.items():
            for voice in voices:
                asset = voice.asset
                if asset is None:
                    raise FileNotFoundError(f"Acme voice asset is missing for {voice.id}.")
                path = models_dir() / asset.local
                if not path.is_file():
                    raise FileNotFoundError(f"Acme voice file is missing: {path}. Run scripts/install.ps1.")
        self._loaded = True

    def reconfigure(self, config: dict[str, Any]) -> None:
        self.config = dict(config)

    def synthesize(self, text: str, *, language: str, voice: str) -> SynthesisResult:
        if not self._loaded:
            raise RuntimeError("Acme TTS is not loaded")
        samples = np.zeros(2400, dtype=np.float32)
        return SynthesisResult(samples=samples, sample_rate=24000)

    def describe(self) -> dict[str, Any]:
        return {
            "engine": self.engine,
            "mode": "local",
            "languages": list(self.config.get("languages") or ("fr", "en")),
            "device": "cpu",
        }

    def close(self) -> None:
        self._loaded = False
```

Add one line to the registry in `daemon/tts/__init__.py`:

```python
from .acme import AcmeSynthesizer, acme_installed

_SYNTHESIZERS["acme"] = SynthesizerEntry(AcmeSynthesizer, acme_installed)
```

Add its missing-model case in `tests/test_engine_conformance.py`:

```python
_MISSING_MODEL_CASES[("tts", "acme")] = MissingModelCase(
    env={"OPENCODE_VOICE_MODELS_DIR": "{tmp}"},
    required=(("missing",), ("install",)),
)
```

`TtsRuntime` picks the engine from `ttsEngine`, resolves the language and voice from the catalogue, checks
that samples are finite, mono and not empty, retries one near-silence stall, and applies the `speed`
setting with `audio_io.time_stretch`. The adapter loads local model files, maps a voice ID to its file,
makes audio at speed 1.0, and reports its mode and loaded languages. A language that the engine lacks is an
error. The Acme example lists voice pins in `voices`; an engine with model files also sets
`EngineInfo.assets={"model-name": (AssetFile(...), ...)}`.

For an STT engine, use the same pattern in `daemon/stt/`: add `daemon/catalog/stt_acme.py`, put `INFO` in
`STT_ENGINES`, add `daemon/stt/acme.py` implementing `SpeechRecognizer`, and add a registry line:

```python
_RECOGNIZERS["acme"] = RecognizerEntry(AcmeRecognizer, acme_installed, True)
```

Add its missing-model case in `tests/test_engine_conformance.py`:

```python
_MISSING_MODEL_CASES[("stt", "acme")] = MissingModelCase(
    env={"OPENCODE_VOICE_MODELS_DIR": "{tmp}"},
    required=(("missing",), ("install",)),
)
```

A new engine must add its own case to `_MISSING_MODEL_CASES`. If a registered engine has no case, the
conformance test fails with a message that names the engine and says to add its case.

`isolate=True` runs `SttRuntime` in the generic killable child process in `daemon/inference_worker.py`, as
Whisper does. Use `isolate=False` only when the adapter manages its own killable process, as the Phonon
sidecar does. A new engine that needs assets adds one downloader function and step in
`scripts/download_assets.py`, reading pins from the catalogue.

## Contracts

### TTS contract (`daemon/tts/types.py`)

```python
@dataclass
class SynthesisResult:
    samples: np.ndarray  # mono float32, 1-D, not empty
    sample_rate: int


class SpeechSynthesizer(Protocol):
    def load(self) -> None: ...
    def reconfigure(self, config: dict[str, Any]) -> None: ...
    def synthesize(self, text: str, *, language: str, voice: str) -> SynthesisResult: ...
    def describe(self) -> dict[str, Any]: ...
    def close(self) -> None: ...
```

`describe()` must work before `load()`. `close()` must work before `load()` and must be safe twice. A
missing local model raises a clear local error and starts no download. An exception must never contain input
text, transcript text or audio data.

`describe()` returns `mode` and `languages`, and can return `device`, `compute` and `warning`. `/health`
shows `device` and `warning` as `tts_device` and `tts_warning`, so an engine that falls back from GPU to CPU
says so there. The adapter does not need a `config` attribute. `TtsRuntime` keeps its own copy of the config.

### STT contract (`daemon/stt/types.py`)

```python
class SpeechRecognizer(Protocol):
    device: str
    compute_type: str
    warning: str | None

    def load(self) -> None: ...
    def reconfigure(self, config: dict[str, Any]) -> None: ...
    def make_identifier(self) -> LanguageIdentifier | None: ...
    def transcribe(self, audio: np.ndarray, language: str | None = None) -> SttResult: ...
    def describe(self) -> dict[str, Any]: ...
    def capabilities(self) -> SttCapabilities: ...
    def validate_languages(self, languages: Sequence[str]) -> None: ...
    def close(self) -> None: ...


class LanguageIdentifier(Protocol):
    name: str

    def load(self) -> None: ...
    def identify(self, audio: np.ndarray, candidates: Sequence[str]) -> dict[str, float]: ...
    def close(self) -> None: ...
```

`SttResult` carries `text`, `language`, `language_probability`, `detected_language`,
`detected_probability`, `min_word_probability`, `duration_s` and `transcribe_ms`. `SttCapabilities` carries
`has_language_id`, `has_word_confidence`, `needs_gpu`, `supported_devices`, `requires_readback`,
`confidence_threshold` and `confidence_thresholds`.

The shared `SttRuntime` owns language choice, validation and confidence policy. A recognizer with
`has_language_id=True` must have a callable `identify(audio, candidates)`. With `has_language_id=False` and
two spoken languages, `make_identifier()` must return a `LanguageIdentifier`. It returns `None` when only one
spoken language is used. `load()` of an identifier can do nothing. The runtime checks
`EngineInfo.languages` against the spoken languages first, then calls `validate_languages`, which must reject
a language the engine cannot serve.

The adapter sets `device`, `compute_type` and `warning`, and `describe()` returns them as `device`, `compute`
and `warning`, so `/health` and `/voice-doctor` show the truth for an engine in a child process too.
`describe()` can also return `model`. An exception must never contain input text, transcript text or audio
data. The runtime cannot check this for STT, because it does not know the transcript.

## Select and switch an engine

The config keys are `sttEngine` and `ttsEngine`. Both are startup-only, so a change applies after the daemon
restarts. Run `.\scripts\restart-daemon.ps1`.

| Where | How |
|---|---|
| Desktop | **Settings > Voice > Engines**, with **Recognition engine** and **Speech engine**. A selector shows only when two or more engines of that type are installed |
| Voice Setup | Asks for the STT engine only, when two or more installed STT engines cover the spoken languages |
| TUI | Edit `config.json` |
| API | `POST /config/startup` |

An unknown `sttEngine` or `ttsEngine` in `config.json` raises a `ConfigError` that names the value, lists the
registered engines and says to edit `config.json`. The daemon exits with code 2 at startup. Removed engine
names `lfm3`, `neutts`, `piper` and `sapi` still map to the default engine. After a switch, check the engine
names in `/voice-doctor`.

## Replace the speech detector

The detector decides when speech starts and stops during a capture. The contract is in `daemon/vad.py`:

```python
class SpeechDetector(Protocol):
    speech_start: float
    speech_continue: float

    def __call__(self, window: np.ndarray) -> float: ...
```

`create_detector()` in the same file returns the detector. Change it to return yours. It is called once for
each capture, so a detector can keep state. It receives `WINDOW` samples (512) of mono float32 audio at 16 kHz
and returns a speech probability from 0 to 1.

The two thresholds belong to the detector. Speech starts at a probability of `speech_start` or more. A window
below `speech_continue` counts as silence. Silero uses 0.5 and 0.35.

A detector that needs another window size also needs a new `WINDOW`. A new model file needs a licence entry in
`THIRD_PARTY_NOTICES.md`. The `tinylid` language identifier has its own voice activity model, which this does
not change.

## Limits

- Voice languages are English and French only. A third language also needs wording, stop commands, permission
  parsing and text cleanup.
- The engine choice is startup-only.
- Settings has no free-text editor. A setting with no `choices` that is not startup-only is shown as read-only
  text.
- The Windows echo cancellation helper is not swappable.
- A stopped synthesis or transcription is dropped, but the engine still finishes it in the background. The
  next request to that engine waits for it, so the next answer can wait on a slow engine. The wait ends at the
  latest when the request deadline kills the worker.

## STT confidence thresholds

`daemon/stt/confidence.py` is the shared confidence gate. For each transcript it resolves the threshold for
the heard language from `SttCapabilities`:

- `requires_readback=True` or `has_word_confidence=False` always marks the transcript uncertain.
- A missing, non-numeric or non-finite `min_word_probability` always marks it uncertain.
- Otherwise the transcript is uncertain when `min_word_probability` is below the language threshold from
  `confidence_thresholds`, or `confidence_threshold` when that language is not listed. The fallback is
  `UNCERTAIN_WORD_PROBABILITY = 0.15`.

An uncertain transcript is read back by the core and sent only after a clear spoken yes. An engine with no
usable score must set `has_word_confidence=False` and can also set `requires_readback=True`. Never invent a
score to pass the gate.

To calibrate a threshold, use 400 real FLEURS clips, 200 per language, split into 100 calibration and 100
held-out validation clips. Choose for each language the highest calibration catch rate whose false readback
on correct clips is at most 5 percent, then check it on the held-out half. Measure with the in-memory
evaluator:

```powershell
.\.venv\Scripts\python.exe scripts\eval_fleurs.py --hf-fleurs 200 --engines phonon,whisper --output docs\validation\fleurs-validation.json
```

Record the thresholds in the adapter's `capabilities()` and the results in `docs/STT_VALIDATION.md` and
`docs/CONFIGURATION.md`. Do not copy another engine's thresholds.

## Checklist

- Local files only. Models load from local folders. A missing model raises a clear local error with the
  path and the install command. The daemon never downloads at runtime.
- Pinned hashes. Every asset is an `AssetFile` with repository, 40-character revision, remote path, local
  path, byte size and SHA-256. Model files live in `EngineInfo.assets`, grouped by model name, and voice
  files live in `Voice.asset`. The installer reads both from the catalogue. `installed(config)` checks
  local files only and loads no model.
- No disk audio. Capture, synthesis and playback stay in memory. Logs record counts, devices, durations and
  states only, never transcript or answer text.
- Killable process. Native inference runs in the generic child process (`isolate=True`) or the adapter's own
  sidecar (`isolate=False`). A timeout, crash or lost worker raises `InferenceWorkerError` and is fatal. An
  operation error raises `InferenceOperationError`, keeps the worker alive, and is not fatal.
- Licence entry. Set `licence` in `EngineInfo`, add the engine and its assets to `THIRD_PARTY_NOTICES.md` with
  the licence texts in `licenses/` when needed, and keep it consistent with the catalogue.
- Conformance tests. `tests/test_engine_conformance.py` checks the registry, protocol methods,
  `describe()` before load, `close()` before load and twice, and missing-model local errors. Every new
  engine must add its own missing-model case to `_MISSING_MODEL_CASES` in that file; the test fails with
  the engine name when its case is missing. Add adapter tests where needed.
  `tests/test_architecture.py` enforces the import layers, the third-party import rule and the rules that keep
  engine names and setting keys out of shared code. Run `.\scripts\check.ps1`.

## How to add one voice

Add one `Voice(...)` line to the engine's language tuple in `daemon/catalog/` and, if the voice is new to
the installer, its pinned `AssetFile`. For example, in `daemon/catalog/tts_phonon.py`:

```python
(
    Voice(
        id="newvoice",
        name="Newvoice",
        label="Newvoice (female, calm)",
        gender="female",
        asset=AssetFile(
            repo=VOICES_REPO,
            revision=VOICES_REVISION,
            remote="voices/<voice-id>.safetensors",
            local="phonon-voices/voices/<voice-id>.safetensors",
            size=256136,
            sha256="<64 hex characters>",
        ),
        wake_aliases=("new voice",),
    ),
)
```

The voice appears in `GET /voices` and in the settings pickers, recap and Voice Setup with no edit in
`service.py`, `http_api.py`, `gui/` or `tui.tsx`. `wake_aliases` feeds both the daemon wake-word match and
the `wakeAliases` field of `GET /voices` that Voice Setup uses for its phrase trial. Add the voice to the
list in `docs/CONFIGURATION.md`. A third language is out of scope.
