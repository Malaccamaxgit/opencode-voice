"""Pure data types for the static engine catalogue."""

from __future__ import annotations

from dataclasses import dataclass, field

LocalText = dict[str, str]  # {"fr": "...", "en": "..."}
SUPPORTED_LANGUAGES = ("fr", "en")


@dataclass(frozen=True)
class AssetFile:
    repo: str
    revision: str
    remote: str  # path in the remote repository
    local: str  # path below models_dir(), with forward slashes
    size: int
    sha256: str


@dataclass(frozen=True)
class Voice:
    id: str  # config value, for example "noemie"
    name: str  # spoken and displayed name
    label: str
    gender: str
    asset: AssetFile | None = None
    wake_aliases: tuple[str, ...] = ()


@dataclass(frozen=True)
class SettingSpec:
    key: str
    default: str
    choices: tuple[str, ...] = ()  # empty means free text
    startup_only: bool = False
    preview: bool = False
    label: LocalText = field(default_factory=dict)
    hint: LocalText = field(default_factory=dict)
    choice_labels: dict[str, LocalText] = field(default_factory=dict)


@dataclass(frozen=True)
class EngineInfo:
    id: str
    label: str
    licence: str
    ask: LocalText = field(default_factory=dict)  # sentence in the engine question
    help: LocalText = field(default_factory=dict)  # sentence in the help text
    recap: LocalText = field(default_factory=dict)  # phrase in the recap
    option: LocalText = field(default_factory=dict)  # option label
    aliases: dict[str, tuple[str, ...]] = field(default_factory=dict)
    settings: tuple[SettingSpec, ...] = ()
    voices: dict[str, tuple[Voice, ...]] = field(default_factory=dict)
    voice_keys: dict[str, str] = field(default_factory=dict)
    default_voices: dict[str, str] = field(default_factory=dict)
    assets: dict[str, tuple[AssetFile, ...]] = field(default_factory=dict)
    languages: tuple[str, ...] = SUPPORTED_LANGUAGES
