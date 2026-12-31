"""Phonon 40m text-to-speech engine catalogue entry."""

from __future__ import annotations

from .types import AssetFile, EngineInfo, SettingSpec, Voice

VOICES_REPO = "gradium/phonon-voices"
VOICES_REVISION = "6eb682034a8b7ddf8b0cc14664975b93f1bcb403"

PHONON_MODELS = {
    "fr": ("gradium/phonon-40m-fr", "dfb11c3a9bf695b4276d3fa6a79c99030e96813e"),
    "en": ("gradium/phonon-40m-en", "fa0a6254060d144705ae14717075f287a2472001"),
    "multilingual": ("gradium/phonon-40m-multilingual", "fa10c749e661c88989b7cf5506243ec6f3ee71f1"),
}
_PHONON_COMMON = {
    "chat_template.jinja": (1513, "7dbe65d426b02c082cdbb61e7db1d58a7a1f6152328dc929d971e3ce3ad932cc"),
    "processor_config.json": (747, "1ba08d75f0aba95fb494e8264e65e6b3e6b0b50981e1d49f183cb70eed58cfee"),
    "tokenizer_config.json": (575, "17d12cf8dee2891506648bb1d5657e26fb165263686d0e2ef311513488d6446f"),
}
PHONON_FILES = {
    "fr": {
        **_PHONON_COMMON,
        "config.json": (4241, "5915619c48c42faac1c5cb3d1526d1d90a18d21422addfd10db1c811a1466bb5"),
        "tokenizer.json": (277749, "a5e8c6060bf927ed367314f21355148fdf4acff6fadb94e49c86bc7182449433"),
        "tokenizer.5.0.0.json": (296928, "76dfb16545a6c019c3d619d88ab6e33357f456cc03de8957a20223ca9e55b567"),
        "generation_config.json": (215, "380acf066969ea9f862fd942e6791651adfce2cce3927f38ac55b02271b45c3b"),
        "tokenizer.model": (65303, "6ff32b815a8325c2989b1b140794cb18ec4ffabda8fc80df955fa336cd58b162"),
        "default-voice.safetensors": (
            256136,
            "a8c97074fdb4044fc8da2873bdccd8b2a64beeedab859d241d5fc11c0c400aad",
        ),
        "model.q8.gguf": (74553568, "5582f05aae9bd8fffcdf19782e5ca4c14a9c15c2233d9be6bd98e656762f5c97"),
    },
    "en": {
        **_PHONON_COMMON,
        "config.json": (4634, "3e89e90b9e7ae5a74c6b4e694960c37fd2ec85906d84adfcc1440c64307aa4f1"),
        "tokenizer.json": (277967, "691a00068fa7b989f2f3e5ae5daa2d1a5bb319f2d5360deafcfb19a8bb6e7936"),
        "tokenizer.5.0.0.json": (302879, "28161547feed30fa70e9ce6da0b791835db9c9720683d87f17e0327f01687cc5"),
        "generation_config.json": (220, "ffb086e8f531b10a43bfd17a56069f90b649171a55aae98b5e9a28c8411cffc0"),
        "tokenizer.model": (65045, "82e4572006d64d483317074c22c368e87779640b6f3a9dcd07b7caae32b030ce"),
        "default-voice.safetensors": (
            256136,
            "0de1098d1051686a138d068e83ff09deb5053328bc74ec9541a1fdb90bfc24da",
        ),
        "model.q8.gguf": (74553568, "f6acc8f43cb296be31341b4428a6f01b6402659cd0039b624c4aea224936cf95"),
    },
    "multilingual": {
        **_PHONON_COMMON,
        "config.json": (4674, "e312ab694d5ec1f79ccea520a2eeec989969ce07e9b4189ae7e9ad8e035ef82e"),
        "tokenizer.json": (277749, "a5e8c6060bf927ed367314f21355148fdf4acff6fadb94e49c86bc7182449433"),
        "tokenizer.5.0.0.json": (296928, "76dfb16545a6c019c3d619d88ab6e33357f456cc03de8957a20223ca9e55b567"),
        "generation_config.json": (220, "ffb086e8f531b10a43bfd17a56069f90b649171a55aae98b5e9a28c8411cffc0"),
        "tokenizer.model": (65303, "6ff32b815a8325c2989b1b140794cb18ec4ffabda8fc80df955fa336cd58b162"),
        "default-voice.safetensors": (
            256136,
            "dc537478eaadc1a5257fcda2e3501ab81e14c111a5d95a5838f350db2afd0f1a",
        ),
        "model.q8.gguf": (74553568, "96fa067813244e0c6c5997b98ec2596b65ec8574b14916b48e97db056ff97e27"),
    },
}


def _model_assets(model: str) -> tuple[AssetFile, ...]:
    repo, revision = PHONON_MODELS[model]
    return tuple(
        AssetFile(
            repo=repo,
            revision=revision,
            remote=name,
            local=f"phonon-{model}/{name}",
            size=size,
            sha256=sha256,
        )
        for name, (size, sha256) in PHONON_FILES[model].items()
    )


_FRENCH_VOICES = (
    Voice(
        id="noemie",
        name="Noémie",
        label="Noémie (female, warm, Parisian)",
        gender="female",
        asset=AssetFile(
            repo=VOICES_REPO,
            revision=VOICES_REVISION,
            remote="voices/FXxJ9mANRq6BCTX5.safetensors",
            local="phonon-voices/voices/FXxJ9mANRq6BCTX5.safetensors",
            size=256136,
            sha256="9f575447f6908727214c2a855e0e33a7c316e9360a0d8b66c6ccaa8f6e15dade",
        ),
        wake_aliases=("noemi",),
    ),
    Voice(
        id="coralie",
        name="Coralie",
        label="Coralie (female, bright, Parisian)",
        gender="female",
        asset=AssetFile(
            repo=VOICES_REPO,
            revision=VOICES_REVISION,
            remote="voices/ZeSg853xFACESHHI.safetensors",
            local="phonon-voices/voices/ZeSg853xFACESHHI.safetensors",
            size=256136,
            sha256="21dd67c10f307aa48e1187f48159bb3d41b07d0cd17a3e6366efd508e6fe83a6",
        ),
    ),
    Voice(
        id="tiphaine",
        name="Tiphaine",
        label="Tiphaine (female, rounded, crisp)",
        gender="female",
        asset=AssetFile(
            repo=VOICES_REPO,
            revision=VOICES_REVISION,
            remote="voices/0fvH6XAKvA748v2v.safetensors",
            local="phonon-voices/voices/0fvH6XAKvA748v2v.safetensors",
            size=256136,
            sha256="5646677e9cf4a517e8cc316f94a34e18fa987e224925d916d6fe13396579b95b",
        ),
    ),
    Voice(
        id="maelys",
        name="Maëlys",
        label="Maëlys (female, upbeat)",
        gender="female",
        asset=AssetFile(
            repo=VOICES_REPO,
            revision=VOICES_REVISION,
            remote="voices/s048cR1l2Jmu4k3B.safetensors",
            local="phonon-voices/voices/s048cR1l2Jmu4k3B.safetensors",
            size=256136,
            sha256="f7b80c03210e3fd736de6596586305e9b7eb0e615047dd1cbb1b58fc3f92985f",
        ),
    ),
    Voice(
        id="orianne",
        name="Orianne",
        label="Orianne (female, airy)",
        gender="female",
        asset=AssetFile(
            repo=VOICES_REPO,
            revision=VOICES_REVISION,
            remote="voices/TUk4X11S6UytB3G6.safetensors",
            local="phonon-voices/voices/TUk4X11S6UytB3G6.safetensors",
            size=256136,
            sha256="cae40431c178258727313c8c4f7c037645ece7fc2f4287644cc7a7138ca4e90c",
        ),
    ),
    Voice(
        id="solene",
        name="Solène",
        label="Solène (female, bright, lively)",
        gender="female",
        asset=AssetFile(
            repo=VOICES_REPO,
            revision=VOICES_REVISION,
            remote="voices/YhIHaAfQ0cQPDV9R.safetensors",
            local="phonon-voices/voices/YhIHaAfQ0cQPDV9R.safetensors",
            size=256136,
            sha256="fbed904e1c25c3410db4adc28b8e27686c9fd9d61353a02a23bcd1a6da054280",
        ),
    ),
    Voice(
        id="ninon",
        name="Ninon",
        label="Ninon (female, playful)",
        gender="female",
        asset=AssetFile(
            repo=VOICES_REPO,
            revision=VOICES_REVISION,
            remote="voices/qtPlUYAZ4EJDuWMm.safetensors",
            local="phonon-voices/voices/qtPlUYAZ4EJDuWMm.safetensors",
            size=256136,
            sha256="250af13c97fdc3519ccde9c8d5e1ae1953f8ad365fc7d736aa5eae2ad2e14473",
        ),
    ),
    Voice(
        id="lilou",
        name="Lilou",
        label="Lilou (female, buoyant)",
        gender="female",
        asset=AssetFile(
            repo=VOICES_REPO,
            revision=VOICES_REVISION,
            remote="voices/4iKxBtHBRzr1YOph.safetensors",
            local="phonon-voices/voices/4iKxBtHBRzr1YOph.safetensors",
            size=256136,
            sha256="c93483af64a9dd990e42264d2b6bb68909fcdff66873945acf7701e501d6e849",
        ),
    ),
    Voice(
        id="helene",
        name="Hélène",
        label="Hélène (female, deep, steady)",
        gender="female",
        asset=AssetFile(
            repo=VOICES_REPO,
            revision=VOICES_REVISION,
            remote="voices/Vvakv7iWZCUrBooR.safetensors",
            local="phonon-voices/voices/Vvakv7iWZCUrBooR.safetensors",
            size=256136,
            sha256="a8c97074fdb4044fc8da2873bdccd8b2a64beeedab859d241d5fc11c0c400aad",
        ),
    ),
    Voice(
        id="augustin",
        name="Augustin",
        label="Augustin (male, animated)",
        gender="male",
        asset=AssetFile(
            repo=VOICES_REPO,
            revision=VOICES_REVISION,
            remote="voices/Tek4tJXiX6_yvXq7.safetensors",
            local="phonon-voices/voices/Tek4tJXiX6_yvXq7.safetensors",
            size=256136,
            sha256="0106f9a0d53685471695a76827f7912e6c890f21fea10b5e5160379da38ffe5b",
        ),
    ),
    Voice(
        id="arnaud",
        name="Arnaud",
        label="Arnaud (male, low, direct)",
        gender="male",
        asset=AssetFile(
            repo=VOICES_REPO,
            revision=VOICES_REVISION,
            remote="voices/aXMVwiUhITMrwPzd.safetensors",
            local="phonon-voices/voices/aXMVwiUhITMrwPzd.safetensors",
            size=256136,
            sha256="22421f1fbb25d325eabc351500fed2e92c53b54facc4bc97ba3bc6cc6e75e42c",
        ),
    ),
    Voice(
        id="jules",
        name="Jules",
        label="Jules (male, lively)",
        gender="male",
        asset=AssetFile(
            repo=VOICES_REPO,
            revision=VOICES_REVISION,
            remote="voices/YKeBw3OV1RgpdhLh.safetensors",
            local="phonon-voices/voices/YKeBw3OV1RgpdhLh.safetensors",
            size=256136,
            sha256="16c1df0d46be869159d4a40c81b888eaa8dbc494045e57b24d293384149f008e",
        ),
    ),
    Voice(
        id="baptiste",
        name="Baptiste",
        label="Baptiste (male, playful)",
        gender="male",
        asset=AssetFile(
            repo=VOICES_REPO,
            revision=VOICES_REVISION,
            remote="voices/rqqeErpASHVQXHDd.safetensors",
            local="phonon-voices/voices/rqqeErpASHVQXHDd.safetensors",
            size=256136,
            sha256="cce882370d25a3c4d29cb226af218a44274674805e7091447d27d3ad61bb25b3",
        ),
    ),
    Voice(
        id="lucien",
        name="Lucien",
        label="Lucien (male, settled)",
        gender="male",
        asset=AssetFile(
            repo=VOICES_REPO,
            revision=VOICES_REVISION,
            remote="voices/LIv4NaG8ay4Mhqtd.safetensors",
            local="phonon-voices/voices/LIv4NaG8ay4Mhqtd.safetensors",
            size=256136,
            sha256="4f7f904c976c0b493e9d42654dc81d4f9e686b986fbb3a7d511a7dcc41c7dea6",
        ),
    ),
    Voice(
        id="marius",
        name="Marius",
        label="Marius (male, confident)",
        gender="male",
        asset=AssetFile(
            repo=VOICES_REPO,
            revision=VOICES_REVISION,
            remote="voices/biuhvu17TxVKOcyy.safetensors",
            local="phonon-voices/voices/biuhvu17TxVKOcyy.safetensors",
            size=256136,
            sha256="a859356200a33faf75c591d24fc0fbb998aa66b53c2120f392ef6305d824ec9d",
        ),
    ),
)

_ENGLISH_VOICES = (
    Voice(
        id="easton",
        name="Easton",
        label="Easton (male, US)",
        gender="male",
        asset=AssetFile(
            repo=VOICES_REPO,
            revision=VOICES_REVISION,
            remote="voices/LMDIYE0Oa377Qh6Z.safetensors",
            local="phonon-voices/voices/LMDIYE0Oa377Qh6Z.safetensors",
            size=256136,
            sha256="45c582673cb20edb04ddcca2b5a8865ddfb0a82599efadb269021e87d20fbdd4",
        ),
    ),
    Voice(
        id="zoey",
        name="Zoey",
        label="Zoey (female, US, playful)",
        gender="female",
        asset=AssetFile(
            repo=VOICES_REPO,
            revision=VOICES_REVISION,
            remote="voices/NbpkqMVS3CJeq2j8.safetensors",
            local="phonon-voices/voices/NbpkqMVS3CJeq2j8.safetensors",
            size=256136,
            sha256="97c7f8c253413574406ab80dd23f49c3ebb2517163b00a9bf86b9c4cf43e7e23",
        ),
    ),
    Voice(
        id="juniper",
        name="Juniper",
        label="Juniper (female, US, cheerful)",
        gender="female",
        asset=AssetFile(
            repo=VOICES_REPO,
            revision=VOICES_REVISION,
            remote="voices/NIWIOv5vTi5eRMj8.safetensors",
            local="phonon-voices/voices/NIWIOv5vTi5eRMj8.safetensors",
            size=256136,
            sha256="444378eb06b7c492b86e8fc7d13e4db1a3c0cf3e68891a960bf6f0a41a13ef35",
        ),
    ),
    Voice(
        id="everly",
        name="Everly",
        label="Everly (female, US, soft)",
        gender="female",
        asset=AssetFile(
            repo=VOICES_REPO,
            revision=VOICES_REVISION,
            remote="voices/vjFyp2BcCyTlUmYb.safetensors",
            local="phonon-voices/voices/vjFyp2BcCyTlUmYb.safetensors",
            size=256136,
            sha256="958ea94da14f46dd48c7f64adac11ed2ad2aa45f7ccd165dfebab5272664402e",
        ),
    ),
    Voice(
        id="micah",
        name="Micah",
        label="Micah (male, US)",
        gender="male",
        asset=AssetFile(
            repo=VOICES_REPO,
            revision=VOICES_REVISION,
            remote="voices/40QrMVgAxFiUnP9f.safetensors",
            local="phonon-voices/voices/40QrMVgAxFiUnP9f.safetensors",
            size=256136,
            sha256="0de1098d1051686a138d068e83ff09deb5053328bc74ec9541a1fdb90bfc24da",
        ),
    ),
    Voice(
        id="trevor",
        name="Trevor",
        label="Trevor (male, US)",
        gender="male",
        asset=AssetFile(
            repo=VOICES_REPO,
            revision=VOICES_REVISION,
            remote="voices/0zLApsZfVLLNaEGl.safetensors",
            local="phonon-voices/voices/0zLApsZfVLLNaEGl.safetensors",
            size=256136,
            sha256="dc1341c8937af5534e6bbcc5c0fc5e7c10312229b59061228074f93683fe2261",
        ),
    ),
)

INFO = EngineInfo(
    id="phonon",
    label="Phonon",
    licence="CC BY-NC 4.0",
    settings=(
        SettingSpec(
            key="phononVoiceFr",
            default="noemie",
            choices=tuple(voice.id for voice in _FRENCH_VOICES),
            preview=True,
            label={"fr": "voix française", "en": "French voice"},
        ),
        SettingSpec(
            key="phononVoiceEn",
            default="easton",
            choices=tuple(voice.id for voice in _ENGLISH_VOICES),
            preview=True,
            label={"fr": "voix anglaise", "en": "English voice"},
        ),
        SettingSpec(
            key="phononModel",
            default="dedicated",
            choices=("dedicated", "multilingual"),
            label={"fr": "modèle vocal", "en": "Speech model"},
            hint={
                "fr": "Dédié charge un modèle par langue. Multilingue utilise un seul modèle pour le français et l'anglais. Par défaut : dédié.",
                "en": "Dedicated loads one model per language. Multilingual uses one model for French and English. Default: Dedicated.",
            },
            choice_labels={
                "dedicated": {"fr": "Dédié par langue", "en": "Dedicated per language"},
                "multilingual": {"fr": "Multilingue (FR et EN)", "en": "Multilingual (FR and EN)"},
            },
        ),
    ),
    voices={"fr": _FRENCH_VOICES, "en": _ENGLISH_VOICES},
    voice_keys={"fr": "phononVoiceFr", "en": "phononVoiceEn"},
    default_voices={"fr": "noemie", "en": "easton"},
    assets={model: _model_assets(model) for model in PHONON_MODELS},
)
