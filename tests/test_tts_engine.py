import sys
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from daemon import tts
from daemon.catalog import TTS_ENGINES
from daemon.config import normalize_config
from daemon.tts import phonon as phonon_mod

_PHONON = TTS_ENGINES["phonon"]
VOICES = {language: {voice.id: voice.label for voice in voices} for language, voices in _PHONON.voices.items()}
VOICE_NAMES = {language: {voice.id: voice.name for voice in voices} for language, voices in _PHONON.voices.items()}
VOICE_GENDERS = {language: {voice.id: voice.gender for voice in voices} for language, voices in _PHONON.voices.items()}
VOICE_ALIASES = {
    language: {voice.id: list(voice.wake_aliases) for voice in voices} for language, voices in _PHONON.voices.items()
}
VOICE_IDS = {
    language: {voice.id: Path(voice.asset.local).stem for voice in voices if voice.asset is not None}
    for language, voices in _PHONON.voices.items()
}


class FakePhononModel:
    instances = []
    thread_calls = []

    def __init__(self, folder, lang=None, quant=None, fail=False, empty=False):
        self.folder = str(folder)
        self.kwargs = {"lang": lang, "quant": quant}
        self.sample_rate = 24000
        self.added = {}
        self.calls = []
        self.fail = fail
        self.empty = empty
        FakePhononModel.instances.append(self)

    def add_voice(self, name, path):
        self.added[name] = str(path)

    def synth(self, text, voice=None):
        self.calls.append({"text": text, "voice": voice})
        if self.fail:
            raise RuntimeError("phonon failed")
        if self.empty:
            return np.zeros(0, dtype=np.float32)
        return np.array([0.0, 0.25, -0.25], dtype=np.float32)


def make_fake_ptts():
    def set_num_threads(count):
        FakePhononModel.thread_calls.append(count)

    def TTS(folder, lang=None, quant=None):
        return FakePhononModel(folder, lang=lang, quant=quant)

    return SimpleNamespace(
        set_num_threads=set_num_threads,
        TTS=TTS,
        catalog_voices=lambda: (_ for _ in ()).throw(AssertionError("catalog_voices must not be called")),
    )


def prepare_model_files(root: Path) -> None:
    for model in ("fr", "en", "multilingual"):
        folder = root / f"phonon-{model}"
        folder.mkdir(parents=True, exist_ok=True)
        for name in phonon_mod.PHONON_MODEL_FILES:
            (folder / name).write_bytes(b"x")
    voice_dir = root / "phonon-voices" / "voices"
    voice_dir.mkdir(parents=True, exist_ok=True)
    for language, voices in VOICE_IDS.items():
        for voice_id in voices.values():
            (voice_dir / f"{voice_id}.safetensors").write_bytes(b"voice")


@pytest.fixture
def phonon_fake(monkeypatch, tmp_path):
    prepare_model_files(tmp_path)
    monkeypatch.setattr(phonon_mod, "models_dir", lambda: tmp_path)
    monkeypatch.setitem(sys.modules, "ptts", make_fake_ptts())
    monkeypatch.setattr(phonon_mod, "_PTTS_THREADS_SET", False)
    FakePhononModel.instances.clear()
    FakePhononModel.thread_calls.clear()
    return tmp_path


def make_engine(config=None):
    cfg = normalize_config({"speed": 1.0, "languages": ["fr", "en"], **(config or {})})
    logs = []
    engine = tts.TtsRuntime(cfg, logs.append)
    engine.log_messages = logs
    return engine


def test_tts_installed_checks_local_files_for_languages_and_mode_without_loading(phonon_fake):
    root = phonon_fake
    dedicated_both = normalize_config({"languages": ["fr", "en"], "phononModel": "dedicated"})
    assert "phonon" in tts.installed_engines(dedicated_both)
    assert FakePhononModel.instances == []
    (root / "phonon-fr" / "model.q8.gguf").unlink()
    assert "phonon" not in tts.installed_engines(normalize_config({"languages": ["fr"], "phononModel": "dedicated"}))
    assert "phonon" not in tts.installed_engines(dedicated_both)
    assert "phonon" in tts.installed_engines(normalize_config({"languages": ["en"], "phononModel": "dedicated"}))
    assert "phonon" in tts.installed_engines(normalize_config({"languages": ["fr"], "phononModel": "multilingual"}))
    (root / "phonon-multilingual" / "config.json").unlink()
    assert "phonon" not in tts.installed_engines(normalize_config({"languages": ["fr"], "phononModel": "multilingual"}))
    fr_voice = _PHONON.voices["fr"][0].asset
    assert fr_voice is not None
    (root / fr_voice.local).unlink()
    assert "phonon" not in tts.installed_engines(normalize_config({"languages": ["fr"], "phononModel": "dedicated"}))
    assert "phonon" in tts.installed_engines(normalize_config({"languages": ["en"], "phononModel": "dedicated"}))
    assert FakePhononModel.instances == []


def test_phonon_exposes_french_and_english_voices(phonon_fake):
    engine = make_engine()
    assert engine.voice_key("fr") == "phononVoiceFr"
    assert engine.voice_key("en") == "phononVoiceEn"
    assert engine.voices_by_language() == {
        "fr": [
            {
                "value": name,
                "label": VOICES["fr"][name],
                "name": VOICE_NAMES["fr"][name],
                "gender": VOICE_GENDERS["fr"][name],
                "wakeAliases": VOICE_ALIASES["fr"][name],
            }
            for name in VOICES["fr"]
        ],
        "en": [
            {
                "value": name,
                "label": VOICES["en"][name],
                "name": VOICE_NAMES["en"][name],
                "gender": VOICE_GENDERS["en"][name],
                "wakeAliases": VOICE_ALIASES["en"][name],
            }
            for name in VOICES["en"]
        ],
    }
    assert engine.voice_config_keys() == {"fr": "phononVoiceFr", "en": "phononVoiceEn"}
    assert engine.defaults() == {"fr": "noemie", "en": "easton"}
    assert engine.default_voice("fr") == "noemie"
    assert engine.default_voice("en") == "easton"
    assert engine.resolve_voice("fr", "coralie") == "coralie"
    assert engine.resolve_voice("fr", "camille") == "noemie"
    assert engine.resolve_voice("en", "trevor") == "trevor"
    assert engine.resolve_voice("en", "amelia") == "easton"

    engine.reconfigure({**engine.config, "phononVoiceFr": "coralie", "phononVoiceEn": "zoey"})
    assert engine.default_voice("fr") == "coralie"
    assert engine.default_voice("en") == "zoey"


def test_voice_genders_cover_every_voice_and_match_the_labels():
    for language, voices in VOICES.items():
        assert set(VOICE_GENDERS[language]) == set(voices)
        for name, label in voices.items():
            gender = VOICE_GENDERS[language][name]
            assert gender in ("female", "male")
            assert f"({gender}" in label


def test_dedicated_mode_loads_one_local_model_per_language(phonon_fake):
    engine = make_engine()
    engine.load()
    assert engine.engine == "phonon"
    assert engine.mode == "dedicated"
    assert len(FakePhononModel.instances) == 2
    assert [Path(model.folder).name for model in FakePhononModel.instances] == ["phonon-fr", "phonon-en"]
    assert all(model.kwargs == {"lang": "none", "quant": "q8"} for model in FakePhononModel.instances)
    assert FakePhononModel.thread_calls == [phonon_mod.PHONON_THREADS]
    assert set(engine.models) == {"fr", "en"}
    assert len(engine.models["fr"].added) == len(VOICES["fr"])
    assert len(engine.models["en"].added) == len(VOICES["en"])
    assert engine.models["fr"].added["Noémie"].endswith(f"{VOICE_IDS['fr']['noemie']}.safetensors")
    assert engine.models["en"].added["Easton"].endswith(f"{VOICE_IDS['en']['easton']}.safetensors")
    assert engine.voices == list(VOICES["fr"]) + list(VOICES["en"])

    samples, rate = engine.synthesize("Bonjour Marcel Dupont.", language="fr", voice="coralie")
    assert rate == 24000
    assert samples.dtype == np.float32
    assert samples[1] == pytest.approx(0.25)
    assert engine.models["fr"].calls[-1] == {"text": "Bonjour Marcel Dupont.", "voice": "Coralie"}
    assert engine.models["en"].calls == []

    en_samples, en_rate = engine.synthesize("Hello Marcel Dupont.", language="en", voice="zoey")
    assert en_rate == 24000
    assert en_samples[1] == pytest.approx(0.25)
    assert engine.models["en"].calls[-1] == {"text": "Hello Marcel Dupont.", "voice": "Zoey"}
    assert engine.models["fr"].calls[-1]["voice"] == "Coralie"


def test_multilingual_mode_loads_one_model_for_both_languages(phonon_fake):
    engine = make_engine({"phononModel": "multilingual"})
    engine.load()
    assert engine.mode == "multilingual"
    assert len(FakePhononModel.instances) == 1
    model = FakePhononModel.instances[0]
    assert Path(model.folder).name == "phonon-multilingual"
    assert set(engine.models) == {"multilingual"}
    assert "Noémie" in model.added and "Easton" in model.added
    assert len(model.added) == len(VOICES["fr"]) + len(VOICES["en"])

    engine.synthesize("Bonjour Marcel Dupont.", language="fr", voice="noemie")
    engine.synthesize("Hello Marcel Dupont.", language="en", voice="easton")
    assert model.calls == [
        {"text": "Bonjour Marcel Dupont.", "voice": "Noémie"},
        {"text": "Hello Marcel Dupont.", "voice": "Easton"},
    ]


def test_live_model_mode_change_loads_the_new_model_set(phonon_fake):
    engine = make_engine()
    engine.load()
    assert len(FakePhononModel.instances) == 2
    engine.reconfigure({**engine.config, "phononModel": "multilingual"})
    engine.synthesize("Bonjour.", language="fr", voice="noemie")
    assert engine.mode == "multilingual"
    assert len(FakePhononModel.instances) == 3
    assert set(engine.models) == {"multilingual"}
    assert Path(FakePhononModel.instances[-1].folder).name == "phonon-multilingual"
    engine.reconfigure({**engine.config, "phononModel": "dedicated"})
    engine.synthesize("Hello.", language="en", voice="easton")
    assert engine.mode == "dedicated"
    assert len(FakePhononModel.instances) == 5
    assert set(engine.models) == {"fr", "en"}


def test_phonon_model_files_match_the_catalogue_assets():
    expected = {
        "config.json",
        "tokenizer.json",
        "tokenizer_config.json",
        "chat_template.jinja",
        "processor_config.json",
        "generation_config.json",
        "tokenizer.model",
        "tokenizer.5.0.0.json",
        "default-voice.safetensors",
        "model.q8.gguf",
    }
    assert set(phonon_mod.PHONON_MODEL_FILES) == expected
    for model in ("fr", "en", "multilingual"):
        assert {asset.remote for asset in _PHONON.assets[model]} == expected


def test_tts_describe_reports_engine_mode_and_languages(phonon_fake):
    engine = make_engine()
    engine.load()
    assert engine.describe() == {
        "engine": "phonon",
        "mode": "dedicated",
        "languages": ["fr", "en"],
        "device": "cpu",
        "compute": "",
        "warning": None,
    }


def test_tts_reconfigure_loads_an_added_language_and_keeps_a_removed_language_loaded(phonon_fake):
    engine = make_engine({"languages": ["fr"]})
    engine.load()
    assert len(FakePhononModel.instances) == 1
    assert set(engine.models) == {"fr"}

    engine.reconfigure({**engine.config, "languages": ["fr", "en"]})
    assert len(FakePhononModel.instances) == 3
    assert set(engine.models) == {"fr", "en"}
    assert engine.describe()["languages"] == ["fr", "en"]

    engine.reconfigure({**engine.config, "languages": ["fr"]})
    assert len(FakePhononModel.instances) == 3
    assert set(engine.models) == {"fr", "en"}
    assert engine.describe()["languages"] == ["fr"]


def test_tts_synthesize_loads_a_supported_language_that_is_not_loaded_yet(phonon_fake):
    engine = make_engine({"languages": ["fr"]})
    engine.load()
    assert len(FakePhononModel.instances) == 1
    samples, rate = engine.synthesize("Hello.", language="en", voice="easton")
    assert rate == 24000
    assert [Path(model.folder).name for model in FakePhononModel.instances[1:]] == ["phonon-fr", "phonon-en"]
    assert set(engine.models) == {"fr", "en"}
    assert engine.models["en"].calls[-1] == {"text": "Hello.", "voice": "Easton"}
    assert samples.size > 0


def test_one_language_config_loads_one_model(phonon_fake):
    engine = make_engine({"languages": ["fr"]})
    engine.load()
    assert len(FakePhononModel.instances) == 1
    assert Path(FakePhononModel.instances[0].folder).name == "phonon-fr"
    assert set(engine.models) == {"fr"}


def test_english_only_config_loads_one_english_model(phonon_fake):
    engine = make_engine({"languages": ["en"]})
    engine.load()
    assert engine.engine == "phonon"
    assert len(FakePhononModel.instances) == 1
    model = FakePhononModel.instances[0]
    assert Path(model.folder).name == "phonon-en"
    assert set(engine.models) == {"en"}
    assert set(model.added) == set(VOICE_NAMES["en"].values())
    engine.synthesize("Hello.", language="en", voice="easton")
    assert model.calls == [{"text": "Hello.", "voice": "Easton"}]


def test_phonon_failure_has_no_fallback_engine(phonon_fake):
    engine = make_engine()
    engine.load()
    model = engine.models["fr"]
    model.fail = True
    with pytest.raises(RuntimeError, match="phonon failed"):
        engine.synthesize("Bonjour Marcel Dupont.", language="fr")
    assert not hasattr(engine, "neutts")
    assert not hasattr(engine, "piper")
    assert not hasattr(engine, "sapi")


def test_phonon_empty_audio_is_an_error(phonon_fake):
    engine = make_engine()
    engine.load()
    engine.models["fr"].empty = True
    with pytest.raises(RuntimeError, match="returned no audio"):
        engine.synthesize("Bonjour Marcel Dupont.", language="fr")


def test_phonon_load_uses_only_local_paths_and_never_reads_the_catalog(phonon_fake):
    engine = make_engine()
    engine.load()
    assert engine.engine == "phonon"
    for model in FakePhononModel.instances:
        assert "hf://" not in model.folder
        assert Path(model.folder).is_dir()
        assert all(not path.startswith("hf://") for path in model.added.values())
        assert all(Path(path).is_file() for path in model.added.values())


def test_phonon_loader_reports_missing_model_files(phonon_fake, monkeypatch):
    folder = phonon_fake / "phonon-fr"
    (folder / "model.q8.gguf").unlink()
    engine = make_engine({"languages": ["fr"]})
    with pytest.raises(FileNotFoundError, match="download_assets.py --phonon"):
        engine.load()
    assert engine.engine is None


def test_phonon_loader_reports_missing_voice_files(phonon_fake, monkeypatch):
    voice = next(item for item in _PHONON.voices["fr"] if item.id == "noemie")
    assert voice.asset is not None
    path = phonon_fake / voice.asset.local
    path.unlink()
    engine = make_engine({"languages": ["fr"]})
    with pytest.raises(FileNotFoundError, match="download_assets.py --phonon"):
        engine.load()
    assert engine.engine is None


def test_phonon_load_failure_leaves_no_engine(phonon_fake, monkeypatch):
    monkeypatch.setattr(phonon_mod, "models_dir", lambda: phonon_fake / "missing")
    logs = []
    engine = tts.TtsRuntime(normalize_config({}), logs.append)
    with pytest.raises(FileNotFoundError):
        engine.load()
    assert engine.engine is None
    assert engine.error and "TTS load failed" in engine.error
    assert any("ERROR" in entry for entry in logs)


def test_phonon_speed_setting_stretches_audio_and_keeps_pitch(phonon_fake):
    engine = make_engine()
    engine.load()
    rate = 24000
    tone = np.sin(2 * np.pi * 440 * np.arange(rate * 2) / rate).astype(np.float32)
    model = engine.models["fr"]
    model.synth = lambda text, voice=None: tone

    normal, normal_rate = engine.synthesize("Bonjour Marcel Dupont.", language="fr")
    assert normal_rate == rate
    assert len(normal) == len(tone)
    engine.reconfigure({**engine.config, "speed": 1.5})
    fast, fast_rate = engine.synthesize("Bonjour Marcel Dupont.", language="fr")
    assert fast_rate == rate
    assert abs(len(fast) * 1.5 - len(normal)) / len(normal) < 0.01
    spectrum = np.abs(np.fft.rfft(fast * np.hanning(len(fast))))
    frequencies = np.fft.rfftfreq(len(fast), 1.0 / rate)
    assert abs(frequencies[int(np.argmax(spectrum))] - 440.0) < 2.0
    engine.reconfigure({**engine.config, "speed": 1.0})
    again, _ = engine.synthesize("Bonjour Marcel Dupont.", language="fr")
    assert np.array_equal(again, tone)


def test_non_finite_and_two_dimensional_samples_are_rejected(phonon_fake):
    engine = make_engine({"languages": ["fr"]})
    engine.load()
    model = engine.models["fr"]
    model.synth = lambda text, voice=None: np.array([0.0, np.nan], dtype=np.float32)
    with pytest.raises(RuntimeError, match="non-finite"):
        engine.synthesize("Bonjour.", language="fr", voice="noemie")
    model.synth = lambda text, voice=None: np.zeros((2, 2), dtype=np.float32)
    with pytest.raises(RuntimeError, match="one-dimensional"):
        engine.synthesize("Bonjour.", language="fr", voice="noemie")


def test_speed_is_applied_once_per_synthesis(phonon_fake, monkeypatch):
    from daemon import tts as tts_pkg

    calls = []
    real = tts_pkg.audio_io.time_stretch

    def tracked(samples, speed, rate):
        calls.append(speed)
        return real(samples, speed, rate)

    monkeypatch.setattr(tts_pkg.audio_io, "time_stretch", tracked)
    engine = make_engine({"speed": 1.5})
    engine.load()
    _, rate = engine.synthesize("Bonjour.", language="fr", voice="noemie")
    assert rate == 24000
    assert calls == [1.5]


def test_unknown_tts_engine_raises_and_creates_no_other_engine(phonon_fake):
    logs = []
    FakePhononModel.instances.clear()
    with pytest.raises(RuntimeError, match="unknown TTS engine"):
        tts.TtsRuntime({"ttsEngine": "missing"}, logs.append)
    assert FakePhononModel.instances == []
    assert not any("loaded" in line for line in logs)


def _good_audio(rate=24000, seconds=0.5):
    return np.full(int(rate * seconds), 0.2, dtype=np.float32)


def _stall_audio(rate=24000, seconds=3.0):
    return np.zeros(int(rate * seconds), dtype=np.float32)


def test_tts_retry_returns_good_audio_after_one_stall(phonon_fake):
    engine = make_engine({"languages": ["fr"], "speed": 1.0})
    engine.load()
    good = _good_audio()
    stall = _stall_audio()
    answers = iter([stall, good])
    calls = []
    engine.models["fr"].synth = lambda text, voice=None: (calls.append(text), next(answers))[1]
    samples, rate = engine.synthesize("Phrase secrète.", language="fr", voice="noemie")
    assert rate == 24000
    assert np.array_equal(samples, good)
    assert calls == ["Phrase secrète.", "Phrase secrète."]
    assert any("retry" in line.lower() and "3.00" in line for line in engine.log_messages)
    assert all("Phrase" not in line and "secrète" not in line for line in engine.log_messages)


def test_tts_two_stalls_raise_without_playable_audio(phonon_fake):
    engine = make_engine({"languages": ["fr"], "speed": 1.0})
    engine.load()
    stall = _stall_audio()
    calls = []
    engine.models["fr"].synth = lambda text, voice=None: (calls.append(text), stall)[1]
    with pytest.raises(RuntimeError, match="stall"):
        engine.synthesize("Phrase secrète.", language="fr", voice="noemie")
    assert len(calls) == 2
    assert all("Phrase" not in line and "secrète" not in line for line in engine.log_messages)


def test_tts_a_short_pause_causes_no_retry(phonon_fake):
    engine = make_engine({"languages": ["fr"], "speed": 1.0})
    engine.load()
    good = _good_audio()
    pause = np.zeros(int(24000 * 0.7), dtype=np.float32)
    audio = np.concatenate([good, pause, good])
    calls = []
    engine.models["fr"].synth = lambda text, voice=None: (calls.append(text), audio)[1]
    samples, rate = engine.synthesize("Bonjour.", language="fr", voice="noemie")
    assert calls == ["Bonjour."]
    assert np.array_equal(samples, audio)


def test_voice_config_keys_cover_every_supported_language(phonon_fake):
    engine = make_engine({"languages": ["fr"]})
    assert engine.voice_config_keys() == {"fr": "phononVoiceFr", "en": "phononVoiceEn"}


def _phonon_models_available() -> bool:
    base = phonon_mod.models_dir()
    for model in ("fr", "en", "multilingual"):
        if not all((base / f"phonon-{model}" / name).is_file() for name in phonon_mod.PHONON_MODEL_FILES):
            return False
    for voices in _PHONON.voices.values():
        if not all(voice.asset is not None and (base / voice.asset.local).is_file() for voice in voices):
            return False
    return True


@pytest.mark.integration
def test_real_phonon_engine_synthesizes_voices_and_modes():
    if not _phonon_models_available():
        pytest.skip("Phonon models or voices are not downloaded")
    cfg = normalize_config({"languages": ["fr", "en"], "speed": 1.0})
    engine = tts.TtsRuntime(cfg, lambda _: None)
    engine.load()
    assert engine.engine == "phonon"
    assert engine.mode == "dedicated"
    assert engine.default_voice("fr") == "noemie"
    assert engine.default_voice("en") == "easton"
    for language, voice, text in [
        ("fr", "noemie", "Bonjour Marcel Dupont. Ceci est un test de la voix française."),
        ("fr", "coralie", "Bonjour Marcel Dupont. Ceci est un test de la voix française."),
        ("en", "easton", "Hello Marcel Dupont. This is an English voice test."),
    ]:
        started = time.time()
        samples, rate = engine.synthesize(text, language=language, voice=voice)
        elapsed = time.time() - started
        assert rate == 24000
        assert samples.size > rate * 0.5
        assert np.isfinite(samples).all()
        assert float(np.max(np.abs(samples))) > 0.01
        assert elapsed < 10.0

    engine.reconfigure({**engine.config, "phononModel": "multilingual"})
    for language, voice, text in [
        ("fr", "noemie", "Bonjour, ceci est le mode multilingue."),
        ("en", "easton", "Hello, this is the multilingual mode."),
    ]:
        samples, rate = engine.synthesize(text, language=language, voice=voice)
        assert rate == 24000
        assert samples.size > rate * 0.5
        assert float(np.max(np.abs(samples))) > 0.01


@pytest.mark.integration
def test_real_phonon_speed_shortens_speech_and_keeps_pitch():
    if not _phonon_models_available():
        pytest.skip("Phonon models or voices are not downloaded")
    engine = tts.TtsRuntime(normalize_config({"languages": ["fr", "en"], "speed": 1.0}), lambda _: None)
    engine.load()
    text = "Bonjour Marcel Dupont. Ceci est un test de la vitesse de lecture."
    normal, rate = engine.synthesize(text, language="fr", voice="noemie")
    engine.reconfigure({**engine.config, "speed": 1.5})
    fast, _ = engine.synthesize(text, language="fr", voice="noemie")
    assert abs(len(fast) * 1.5 - len(normal)) / len(normal) < 0.02
    assert float(np.sqrt(np.mean(fast**2))) == pytest.approx(float(np.sqrt(np.mean(normal**2))), rel=0.3)
    normal_end = int(np.flatnonzero(np.abs(normal) > 0.01)[-1]) / rate
    fast_end = int(np.flatnonzero(np.abs(fast) > 0.01)[-1]) / rate
    assert abs(fast_end * 1.5 - normal_end) < 0.06
