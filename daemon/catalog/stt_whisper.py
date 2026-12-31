"""Whisper speech-recognition engine catalogue entry."""

from __future__ import annotations

from .types import AssetFile, EngineInfo, SettingSpec

WHISPER_REPO = "mobiuslabsgmbh/faster-whisper-large-v3-turbo"
WHISPER_MODEL = "large-v3-turbo"
WHISPER_REVISION = "0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf"
# Sizes from the Hugging Face tree at WHISPER_REVISION. The model.bin SHA-256 is the LFS hash
# in the Hugging Face metadata. The small files are not LFS objects, so their hashes were
# computed once from files that match the repository's git object ids at that revision.
WHISPER_FILES = {
    "config.json": (2263, "b0253ea6c0d3bea6b1e19e91a02acfd3b53f4467362efcb5a3e6b16c9b3a9b7e"),
    "model.bin": (1617884929, "e76620f83d5f5b69efd3d87e3dc180c1bd21df9fbebacfd4335e5e1efcc018da"),
    "preprocessor_config.json": (340, "7ccc62c6f2765af1f3b46c00c9b5894426835a05021c8b9c01eecb6dfb542711"),
    "tokenizer.json": (2710337, "297b13372ac43916285644fb9687add3cc62ee2a1adb60da3dc25cc94c1871fd"),
    "vocabulary.json": (1068114, "c69260f2ab26d659b7c398f9a2b2b48ed0df16c3b47d7326782fd9cba71690c1"),
}
_WHISPER_ASSETS = tuple(
    AssetFile(
        repo=WHISPER_REPO,
        revision=WHISPER_REVISION,
        remote=name,
        local=f"whisper-{WHISPER_MODEL}/{name}",
        size=size,
        sha256=sha256,
    )
    for name, (size, sha256) in WHISPER_FILES.items()
)

INFO = EngineInfo(
    id="whisper",
    label="Whisper",
    licence="MIT",
    ask={
        "fr": "Whisper utilise le GPU quand il est disponible.",
        "en": "Whisper uses the GPU when available.",
    },
    help={
        "fr": "Whisper utilise le GPU.",
        "en": "Whisper uses the GPU.",
    },
    recap={
        "fr": "reconnaissance Whisper sur GPU",
        "en": "Whisper recognition on GPU",
    },
    option={
        "fr": "Whisper sur GPU",
        "en": "Whisper on GPU",
    },
    aliases={
        "fr": ("whisper", "gpu", "nvidia", "whisper sur gpu"),
        "en": ("whisper", "gpu", "nvidia", "whisper on gpu"),
    },
    settings=(
        SettingSpec(key="sttModel", default="large-v3-turbo", startup_only=True),
        SettingSpec(
            key="sttDevice",
            default="auto",
            choices=("auto", "cuda", "cpu"),
            startup_only=True,
        ),
    ),
    assets={WHISPER_MODEL: _WHISPER_ASSETS},
)
