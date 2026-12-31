import subprocess
import sys
from pathlib import Path

from daemon import catalog


def test_engine_ids_voice_ids_and_setting_keys_are_unique():
    stt_ids = [info.id for info in catalog.STT_ENGINES.values()]
    tts_ids = [info.id for info in catalog.TTS_ENGINES.values()]
    assert len(stt_ids) == len(set(stt_ids))
    assert len(tts_ids) == len(set(tts_ids))
    assert catalog.DEFAULT_STT in catalog.STT_ENGINES
    assert catalog.DEFAULT_TTS in catalog.TTS_ENGINES
    setting_keys = []
    voice_ids = []
    for info in [*catalog.STT_ENGINES.values(), *catalog.TTS_ENGINES.values()]:
        assert info.id in {**catalog.STT_ENGINES, **catalog.TTS_ENGINES}
        setting_keys.extend(spec.key for spec in info.settings)
        for language, voices in info.voices.items():
            voice_ids.extend((info.id, language, voice.id) for voice in voices)
    assert len(setting_keys) == len(set(setting_keys))
    assert len(voice_ids) == len(set(voice_ids))


def test_each_voice_has_a_pin_and_each_default_voice_exists():
    for info in catalog.TTS_ENGINES.values():
        for language, default_voice in info.default_voices.items():
            ids = {voice.id for voice in info.voices.get(language, ())}
            assert default_voice in ids
        for voices in info.voices.values():
            assert voices
            for voice in voices:
                asset = voice.asset
                assert asset is not None
                assert asset.repo
                assert len(asset.revision) == 40
                assert asset.remote
                assert asset.local
                if info.id == "phonon":
                    assert asset.remote.startswith("voices/")
                    assert asset.local.startswith("phonon-voices/voices/")
                assert asset.size > 0
                assert len(asset.sha256) == 64


def test_each_catalogue_text_has_french_and_english():
    texts = []

    def add(label, value):
        if value:
            texts.append((label, value))

    for info in [*catalog.STT_ENGINES.values(), *catalog.TTS_ENGINES.values()]:
        for field_name in ("ask", "help", "recap", "option"):
            add(f"{info.id}.{field_name}", getattr(info, field_name))
        for spec in info.settings:
            add(f"{spec.key}.label", spec.label)
            add(f"{spec.key}.hint", spec.hint)
            for choice, value in spec.choice_labels.items():
                add(f"{spec.key}.choice_labels.{choice}", value)
    for label, value in texts:
        assert "fr" in value and value["fr"], label
        assert "en" in value and value["en"], label


def test_each_tts_engine_languages_match_voices_keys_and_defaults():
    for info in catalog.TTS_ENGINES.values():
        languages = set(info.languages)
        assert set(info.voices) == languages, info.id
        assert set(info.voice_keys) == languages, info.id
        assert set(info.default_voices) == languages, info.id


def test_english_only_tts_engine_rejects_unsupported_language(monkeypatch):
    from dataclasses import replace

    import pytest

    from daemon import tts as tts_mod
    from tests.fake_engines import FAKE_TTS_INFO, FakeSpeechSynthesizer

    english_info = replace(
        FAKE_TTS_INFO,
        id="english_tts",
        label="English TTS",
        languages=("en",),
        voices={"en": FAKE_TTS_INFO.voices["en"]},
        voice_keys={"en": FAKE_TTS_INFO.voice_keys["en"]},
        default_voices={"en": FAKE_TTS_INFO.default_voices["en"]},
    )
    monkeypatch.setitem(catalog.TTS_ENGINES, english_info.id, english_info)
    monkeypatch.setitem(
        tts_mod._SYNTHESIZERS,
        english_info.id,
        tts_mod.SynthesizerEntry(FakeSpeechSynthesizer, lambda config: True),
    )

    failing = tts_mod.TtsRuntime(
        {"ttsEngine": english_info.id, "languages": ["fr", "en"], "speed": 1.0},
        lambda _: None,
    )
    try:
        with pytest.raises(ValueError) as excinfo:
            failing.load()
        assert "english_tts" in str(excinfo.value)
        assert "fr" in str(excinfo.value)
    finally:
        failing.close()

    runtime = tts_mod.TtsRuntime(
        {"ttsEngine": english_info.id, "languages": ["en"], "speed": 1.0},
        lambda _: None,
    )
    try:
        runtime.load()
        samples, rate = runtime.synthesize("Hello.", language="en", voice="fake_en")
        assert samples.size > 0
        assert rate == 24000
        with pytest.raises(ValueError, match="fr"):
            runtime.synthesize("Bonjour.", language="fr")
        with pytest.raises(ValueError, match="fr"):
            runtime.reconfigure({"ttsEngine": english_info.id, "languages": ["en", "fr"], "speed": 1.0})
        assert runtime.languages() == ["en"]
    finally:
        runtime.close()


def test_catalog_imports_in_a_clean_interpreter_without_model_packages():
    root = Path(__file__).resolve().parents[1]
    code = (
        "import sys\n"
        "import daemon.catalog\n"
        "loaded = [name for name in ('numpy', 'ptts', 'fermion', 'faster_whisper') if name in sys.modules]\n"
        "print(','.join(loaded))\n"
        "raise SystemExit(1 if loaded else 0)\n"
    )
    result = subprocess.run([sys.executable, "-c", code], cwd=root, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_tts_runtime_supplies_metadata_from_the_catalogue():
    from daemon.config import normalize_config
    from daemon.tts import TtsRuntime

    info = catalog.TTS_ENGINES["phonon"]
    runtime = TtsRuntime(normalize_config({"languages": ["fr", "en"]}), lambda _: None)
    try:
        for language, voice_list in info.voices.items():
            assert runtime.voices_by_language()[language] == [
                {
                    "value": voice.id,
                    "label": voice.label,
                    "name": voice.name,
                    "gender": voice.gender,
                    "wakeAliases": list(voice.wake_aliases),
                }
                for voice in voice_list
            ]
            assert runtime.voice_config_keys()[language] == info.voice_keys[language]
            assert runtime.defaults()[language] == info.default_voices[language]
        noemie = next(item for item in runtime.voices_by_language()["fr"] if item["value"] == "noemie")
        assert noemie["wakeAliases"] == ["noemi"]
    finally:
        runtime.close()


def test_tts_runtime_owns_config_when_adapter_has_no_config_attribute(monkeypatch):
    from daemon import tts as tts_mod
    from daemon.config import normalize_config

    class NoConfigSynth:
        def __init__(self, config, log):
            self.reconfigured = []
            self.described = {"engine": "phonon", "mode": "fake"}

        def load(self):
            pass

        def reconfigure(self, config):
            self.reconfigured.append(dict(config))

        def synthesize(self, text, *, language, voice):
            raise AssertionError("unused")

        def describe(self):
            return dict(self.described)

        def close(self):
            pass

    monkeypatch.setitem(
        tts_mod._SYNTHESIZERS,
        "phonon",
        tts_mod.SynthesizerEntry(NoConfigSynth, lambda config: True),
    )
    config = normalize_config({"languages": ["fr", "en"], "speed": 1.0})
    runtime = tts_mod.TtsRuntime(config, lambda _: None)
    try:
        assert runtime.languages() == ["fr", "en"]
        assert runtime.primary_language() == "fr"
        described = runtime.describe()
        assert described["device"] == ""
        assert described["compute"] == ""
        assert described["warning"] is None
        assert described["languages"] == ["fr", "en"]
        assert runtime.config == config
    finally:
        runtime.close()
