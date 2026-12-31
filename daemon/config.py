"""Config, paths and atomic persistence for the voice daemon."""

from __future__ import annotations

import json
import os
import tempfile
import threading
from copy import deepcopy
from pathlib import Path
from typing import Any

from .catalog import (
    DEFAULT_STT,
    DEFAULT_TTS,
    STT_ENGINES,
    SUPPORTED_LANGUAGES,
    TTS_ENGINES,
    SettingSpec,
    language_problem,
)
from .languages import normalize_languages, spoken_languages
from .paths import config_dir, config_path, log_path, models_dir  # noqa: F401


def engine_settings() -> dict[str, SettingSpec]:
    specs: dict[str, SettingSpec] = {}
    for info in (*STT_ENGINES.values(), *TTS_ENGINES.values()):
        for spec in info.settings:
            specs[spec.key] = spec
    return specs


def _engine_defaults() -> dict[str, Any]:
    defaults: dict[str, Any] = {}
    for info in TTS_ENGINES.values():
        for spec in info.settings:
            defaults[spec.key] = spec.default
    defaults["ttsEngine"] = DEFAULT_TTS
    defaults["sttEngine"] = DEFAULT_STT
    for info in STT_ENGINES.values():
        for spec in info.settings:
            defaults[spec.key] = spec.default
    return defaults


def _selector_spec(key: str) -> SettingSpec:
    if key == "sttEngine":
        return SettingSpec(key=key, default=DEFAULT_STT, choices=tuple(STT_ENGINES), startup_only=True)
    return SettingSpec(key=key, default=DEFAULT_TTS, choices=tuple(TTS_ENGINES), startup_only=True)


def _normalize_engine_setting(value: Any, spec: SettingSpec) -> str:
    if spec.choices:
        text = str(value if value is not None else spec.default).strip().lower()
        return text if text in spec.choices else spec.default
    if isinstance(value, str):
        text = value.strip()
        return text if text else spec.default
    return spec.default


def startup_setting_spec(key: str) -> SettingSpec | None:
    if key in ("sttEngine", "ttsEngine"):
        return _selector_spec(key)
    return engine_settings().get(key)


def check_engine_languages(config: dict[str, Any]) -> None:
    stt_name = str(config.get("sttEngine") or DEFAULT_STT).strip().lower()
    stt_info = STT_ENGINES.get(stt_name)
    if stt_info is not None:
        problem = language_problem(stt_info, spoken_languages(config))
        if problem:
            raise ValueError(problem)
    tts_name = str(config.get("ttsEngine") or DEFAULT_TTS).strip().lower()
    tts_info = TTS_ENGINES.get(tts_name)
    if tts_info is not None:
        problem = language_problem(tts_info, normalize_languages(config.get("languages")))
        if problem:
            raise ValueError(problem)


def choices_text(choices: tuple[str, ...]) -> str:
    if len(choices) <= 1:
        return "".join(choices)
    if len(choices) == 2:
        return f"{choices[0]} or {choices[1]}"
    return f"{', '.join(choices[:-1])} or {choices[-1]}"


def _normalize_engine_selection(key: str, value: Any) -> str:
    spec = _selector_spec(key)
    text = str(value if value is not None else spec.default).strip().lower()
    if text in spec.choices:
        return text
    if text in LEGACY_ENGINE_NAMES:
        return spec.default
    raise ConfigError(
        f"invalid {key}; expected {choices_text(spec.choices)}. Got {text!r}. Edit config.json and restart the daemon."
    )


ENGINE_SETTINGS = engine_settings()

DEFAULT_CONFIG: dict[str, Any] = {
    "port": 8765,
    # TTS and primary-language order. The first entry is the primary voice language.
    "languages": list(SUPPORTED_LANGUAGES),
    # Languages the user speaks. One entry asserts STT language and skips detection.
    "spokenLanguages": list(SUPPORTED_LANGUAGES),
    "inputDevice": "default",
    "outputDevice": "default",
    "speed": 1.2,  # default pitch-preserving playback speed of synthesized speech
    **_engine_defaults(),
    "autoSend": True,
    "speechRewrite": True,  # ask the session model for a speech-friendly rewrite before speaking
    "audioSetup": "auto",  # auto | headphones | speakers: how the microphone is treated while an answer plays
    "wakeWordEnabled": False,  # require the wake phrase before listening for a command
    "wakeWord": "auto",  # auto follows the primary selected voice name, or a custom spoken phrase
    "stopWhileSpeaking": True,  # keep the microphone open for a stop command during an answer
    "stopOnLock": True,  # stop voice mode when the Windows session locks
    "beepOnStart": True,  # play a short tone on the output device when voice mode starts
    "voiceModeTimeoutMinutes": 15,  # stop voice mode after this long without speech; 0 disables
    "maxSpeakChars": 1200,
    "silenceMs": 1200,  # pause after speech ends the turn; longer lets a user think mid-sentence
    "minVoiceMs": 160,
    "maxUtteranceMs": 60000,
    "idleExitMinutes": 15,
}

LEGACY_KEYS = (
    "language",
    "voice",
    "sapiVoice",
    "voiceFr",
    "voiceEn",
    "piperVoiceFr",
    "piperVoiceEn",
    "lfm3VoiceFr",
    "lfm3VoiceEn",
    "minSpeechMs",  # replaced by minVoiceMs, which counts detected speech only
    "sapiVoiceFr",
    "sapiVoiceEn",
    "neuttsVoiceFr",
    "neuttsVoiceEn",
)

# Engine names removed from the project, derived from the legacy voice keys above.
# A config that still names one maps to the default engine.
LEGACY_ENGINE_NAMES = ("lfm3", "neutts", "piper", "sapi")

# These values select the running process or model. Change them in the
# config file and restart the daemon.
STARTUP_ONLY_KEYS = (
    "port",
    "sttEngine",
    "ttsEngine",
    *(spec.key for spec in ENGINE_SETTINGS.values() if spec.startup_only),
)

# Keys a client may change through POST /config.
PATCHABLE_KEYS = tuple(k for k in DEFAULT_CONFIG if k not in STARTUP_ONLY_KEYS)

# Settings a request may try without saving them.
PREVIEW_KEYS = (
    "inputDevice",
    "outputDevice",
    "audioSetup",
    *(spec.key for spec in ENGINE_SETTINGS.values() if spec.preview),
    "speed",
    "silenceMs",
    "languages",
    "spokenLanguages",
)


def with_overrides(config: dict[str, Any], overrides: Any) -> dict[str, Any]:
    """Return a copy of config with the given settings, or raise ValueError. Never saves."""
    if overrides is None:
        return config
    if not isinstance(overrides, dict):
        raise ValueError("overrides must be an object")
    for key in overrides:
        if key not in PREVIEW_KEYS:
            raise ValueError(f"{key} cannot be overridden for one request")
    normalized = normalize_config({**config, **overrides})
    for key, value in overrides.items():
        if isinstance(value, bool) and not isinstance(normalized[key], bool):
            raise ValueError(f"invalid override value for {key}")
        if normalized[key] != value:
            raise ValueError(f"invalid override value for {key}")
    result = dict(normalized)
    if "port" in config:
        result["port"] = config["port"]
    return result


_config_lock = threading.RLock()


class ConfigError(ValueError):
    """The configuration file exists but cannot be read safely."""


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


# key, converter, minimum, maximum, clamp out-of-range values (otherwise reset to the default)
_NUMERIC_SETTINGS: tuple[tuple[str, type, float, float, bool], ...] = (
    ("port", int, 1024, 65535, False),
    ("speed", float, 0.5, 2.0, True),
    ("maxSpeakChars", int, 200, 4000, True),
    ("silenceMs", int, 250, 5000, True),
    ("minVoiceMs", int, 64, 1000, True),
    ("maxUtteranceMs", int, 5000, 180000, True),
    ("idleExitMinutes", int, 0, 240, True),
    ("voiceModeTimeoutMinutes", int, 0, 240, True),
)


def normalize_config(raw: dict[str, Any]) -> dict[str, Any]:
    cfg = deepcopy(DEFAULT_CONFIG)
    for key in DEFAULT_CONFIG:
        if key in raw and raw[key] is not None:
            cfg[key] = raw[key]
    specs_now = engine_settings()
    for key in specs_now:
        if key in raw and raw[key] is not None:
            cfg[key] = raw[key]

    def as_str(key: str, fallback: str) -> None:
        val = cfg.get(key)
        cfg[key] = val.strip() if isinstance(val, str) and val.strip() else fallback

    for key, convert, low, high, clamp in _NUMERIC_SETTINGS:
        try:
            value = convert(cfg[key])
            if clamp:
                cfg[key] = convert(_clamp(value, low, high))
            elif low <= value <= high:
                cfg[key] = value
            else:
                cfg[key] = DEFAULT_CONFIG[key]
        except Exception:
            cfg[key] = DEFAULT_CONFIG[key]

    as_str("inputDevice", "default")
    as_str("outputDevice", "default")
    for key, spec in specs_now.items():
        cfg[key] = _normalize_engine_setting(cfg.get(key), spec)
    cfg["audioSetup"] = str(cfg.get("audioSetup") or "auto").strip().lower()
    if cfg["audioSetup"] not in ("auto", "headphones", "speakers"):
        cfg["audioSetup"] = "auto"
    raw_wake = cfg.get("wakeWord")
    if isinstance(raw_wake, str):
        wake = " ".join(raw_wake.split())
        cfg["wakeWord"] = wake if wake and len(wake) <= 64 else "auto"
    else:
        cfg["wakeWord"] = "auto"

    cfg["languages"] = normalize_languages(cfg.get("languages"))
    cfg["spokenLanguages"] = normalize_languages(cfg.get("spokenLanguages"))

    for key in ("sttEngine", "ttsEngine"):
        cfg[key] = _normalize_engine_selection(key, cfg.get(key))

    # Only an explicit true sends at once, opens the microphone during an answer, or requires a wake word.
    for key in ("autoSend", "stopWhileSpeaking", "wakeWordEnabled"):
        value = cfg[key]
        cfg[key] = value is True or (isinstance(value, str) and value.strip().lower() == "true")
    # Default-on switches: only an explicit false disables them.
    for key in ("stopOnLock", "beepOnStart", "speechRewrite"):
        value = cfg[key]
        if isinstance(value, bool):
            cfg[key] = value
        elif isinstance(value, str) and value.strip().lower() in ("true", "false"):
            cfg[key] = value.strip().lower() == "true"
        else:
            cfg[key] = True
    return cfg


def _read_config_dict(path: Path) -> dict[str, Any]:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return {}
    except OSError as exc:
        raise ConfigError(f"cannot read config {path}: {exc}") from exc
    try:
        data = json.loads(text)
    except Exception as exc:
        raise ConfigError(f"invalid JSON in config {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"config {path} must contain a JSON object")
    return data


def load_config() -> dict[str, Any]:
    return normalize_config(_read_config_dict(config_path()))


def save_config(config: dict[str, Any]) -> dict[str, Any]:
    """Persist the given config, preserving unknown keys already on disk."""
    normalized = normalize_config(config)
    with _config_lock:
        path = config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        existing = _read_config_dict(path)
        merged = dict(normalized)
        for key, value in existing.items():
            if key not in merged and key not in LEGACY_KEYS:
                merged[key] = value
        text = json.dumps(merged, indent=2, ensure_ascii=False) + "\n"
        fd, tmp_name = tempfile.mkstemp(prefix=".config-", suffix=".tmp", dir=str(path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
            os.replace(tmp_name, path)
        finally:
            if os.path.exists(tmp_name):
                try:
                    os.remove(tmp_name)
                except OSError:
                    pass
    return normalized


def apply_patch(config: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    updated = deepcopy(config)
    for key in PATCHABLE_KEYS:
        if key in patch:
            updated[key] = patch[key]
    updated = normalize_config(updated)
    return save_config(updated)
