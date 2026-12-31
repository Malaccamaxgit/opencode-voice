import json

import pytest

from daemon import config as cfgmod
from daemon.catalog import STT_ENGINES, TTS_ENGINES


def test_with_overrides_applies_values_without_saving(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENCODE_VOICE_CONFIG_DIR", str(tmp_path))
    config = cfgmod.normalize_config({"speed": 1.1, "phononVoiceFr": "noemie"})
    result = cfgmod.with_overrides(
        config, {"speed": 1.4, "phononVoiceFr": "jules", "outputDevice": "FiiO K11", "languages": ["en", "fr"]}
    )
    assert result["speed"] == 1.4
    assert result["phononVoiceFr"] == "jules"
    assert result["outputDevice"] == "FiiO K11"
    assert result["languages"] == ["en", "fr"]
    assert result["port"] == config["port"]
    assert config["speed"] == 1.1 and config["phononVoiceFr"] == "noemie"
    assert result is not config
    assert not (tmp_path / "config.json").exists()
    assert cfgmod.with_overrides(config, None) == config


@pytest.mark.parametrize(
    ("overrides", "key"),
    [
        ({"port": 9000}, "port"),
        ({"wakeWordEnabled": True}, "wakeWordEnabled"),
        ({"speed": 9}, "speed"),
        ({"speed": "fast"}, "speed"),
        ({"phononVoiceFr": "ghost"}, "phononVoiceFr"),
        ({"audioSetup": "turbo"}, "audioSetup"),
        ({"languages": ["de"]}, "languages"),
    ],
)
def test_with_overrides_rejects_bad_keys_and_values_naming_the_key(overrides, key):
    with pytest.raises(ValueError, match=key):
        cfgmod.with_overrides(cfgmod.normalize_config({}), overrides)


def test_with_overrides_rejects_a_non_object():
    with pytest.raises(ValueError):
        cfgmod.with_overrides(cfgmod.normalize_config({}), ["speed", 1.4])


def test_config_roundtrip_preserves_unknown_keys(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENCODE_VOICE_CONFIG_DIR", str(tmp_path))
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "phononVoiceEn": "zoey",
                "neuttsVoiceEn": "oscar",
                "neuttsVoiceFr": "camille",
                "piperVoiceFr": "fr_FR-siwis-medium",
                "lfm3VoiceEn": "female-british-english",
                "voiceFr": "ff_siwis",
                "customKey": 7,
            }
        ),
        encoding="utf-8",
    )
    cfg = cfgmod.load_config()
    assert cfg["phononVoiceEn"] == "zoey"
    assert cfg["phononVoiceFr"] == "noemie"
    assert cfg["ttsEngine"] == "phonon" and cfg["speed"] == 1.2
    assert cfg["languages"] == ["fr", "en"]
    assert cfg["port"] == 8765
    updated = cfgmod.apply_patch(cfg, {"phononVoiceEn": "trevor", "silenceMs": 1400})
    assert updated["phononVoiceEn"] == "trevor"
    assert updated["silenceMs"] == 1400
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert on_disk["phononVoiceEn"] == "trevor"
    assert on_disk["ttsEngine"] == "phonon"
    assert on_disk["customKey"] == 7
    assert on_disk["port"] == 8765
    for legacy in ("voiceFr", "piperVoiceFr", "lfm3VoiceEn", "neuttsVoiceEn", "neuttsVoiceFr"):
        assert legacy not in on_disk


def test_config_normalizes_bad_values_and_language_order(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENCODE_VOICE_CONFIG_DIR", str(tmp_path))
    cfg = cfgmod.normalize_config(
        {
            "port": "abc",
            "sttDevice": "weird",
            "languages": "fr, en, es",
            "silenceMs": 10,
        }
    )
    assert cfg["port"] == 8765
    assert cfg["sttDevice"] == "auto"
    assert cfg["ttsEngine"] == "phonon"
    assert cfg["languages"] == ["fr", "en"]
    assert cfg["silenceMs"] == 250
    assert cfgmod.normalize_config({"languages": ["ja", "en-US", "fr"]})["languages"] == ["en", "fr"]
    defaults = cfgmod.normalize_config({"languages": []})
    assert defaults["languages"] == ["fr", "en"]
    assert defaults["phononVoiceFr"] == "noemie"
    assert defaults["phononVoiceEn"] == "easton"
    assert defaults["phononModel"] == "dedicated"
    assert cfgmod.normalize_config({"phononVoiceFr": "coralie"})["phononVoiceFr"] == "coralie"
    assert cfgmod.normalize_config({"phononVoiceFr": "augustin"})["phononVoiceFr"] == "augustin"
    assert cfgmod.normalize_config({"phononVoiceFr": "not-a-voice"})["phononVoiceFr"] == "noemie"
    assert cfgmod.normalize_config({"phononVoiceEn": "zoey"})["phononVoiceEn"] == "zoey"
    assert cfgmod.normalize_config({"phononVoiceEn": "amy"})["phononVoiceEn"] == "easton"
    assert cfgmod.normalize_config({"phononModel": "multilingual"})["phononModel"] == "multilingual"
    assert cfgmod.normalize_config({"phononModel": "MULTILINGUAL"})["phononModel"] == "multilingual"
    assert cfgmod.normalize_config({"phononModel": "other"})["phononModel"] == "dedicated"
    assert "phononModel" in cfgmod.PATCHABLE_KEYS


def test_end_of_turn_pause_defaults_to_1_2_seconds_and_is_a_live_setting():
    assert cfgmod.DEFAULT_CONFIG["silenceMs"] == 1200
    assert cfgmod.normalize_config({})["silenceMs"] == 1200
    assert cfgmod.normalize_config({"silenceMs": "bad"})["silenceMs"] == 1200
    assert cfgmod.normalize_config({"silenceMs": 1500})["silenceMs"] == 1500
    assert cfgmod.normalize_config({"silenceMs": 99999})["silenceMs"] == 5000
    assert "silenceMs" in cfgmod.PATCHABLE_KEYS


def test_removed_engine_keys_load_and_are_dropped_on_save(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENCODE_VOICE_CONFIG_DIR", str(tmp_path))
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "ttsEngine": "sapi",
                "sapiVoiceFr": "Hortense",
                "sapiVoiceEn": "Zira",
                "neuttsVoiceFr": "louis",
                "neuttsVoiceEn": "oscar",
            }
        ),
        encoding="utf-8",
    )
    cfg = cfgmod.load_config()
    assert cfg["phononVoiceFr"] == "noemie"
    assert cfg["phononVoiceEn"] == "easton"
    assert cfg["ttsEngine"] == "phonon"
    for key in ("sapiVoiceFr", "sapiVoiceEn", "neuttsVoiceFr", "neuttsVoiceEn"):
        assert key not in cfg
    cfgmod.save_config(cfg)
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    for key in ("sapiVoiceFr", "sapiVoiceEn", "neuttsVoiceFr", "neuttsVoiceEn"):
        assert key not in on_disk
    assert on_disk["ttsEngine"] == "phonon"
    assert on_disk["phononVoiceFr"] == "noemie"
    assert on_disk["phononVoiceEn"] == "easton"


def test_speed_is_a_live_setting_within_range():
    assert cfgmod.normalize_config({})["speed"] == 1.2
    assert cfgmod.normalize_config({"speed": 1.35})["speed"] == 1.35
    assert cfgmod.normalize_config({"speed": 9})["speed"] == 2.0
    assert cfgmod.normalize_config({"speed": 0.1})["speed"] == 0.5
    assert cfgmod.normalize_config({"speed": "fast"})["speed"] == 1.2
    assert "speed" not in cfgmod.LEGACY_KEYS
    assert "speed" in cfgmod.PATCHABLE_KEYS


def test_every_default_voice_exists():
    info = TTS_ENGINES["phonon"]
    assert info.default_voices.keys() == info.voices.keys() == info.voice_keys.keys()
    for code, voice in info.default_voices.items():
        assert voice in {item.id for item in info.voices[code]}
        assert cfgmod.DEFAULT_CONFIG[info.voice_keys[code]] == voice


def test_legacy_voice_and_language_keys_are_dropped(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENCODE_VOICE_CONFIG_DIR", str(tmp_path))
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "voice": "am_michael",
                "language": "en",
                "sapiVoice": "David",
                "voiceFr": "ff_siwis",
                "voiceEn": "af_heart",
                "piperVoiceFr": "fr_FR-upmc-medium#jessica",
                "piperVoiceEn": "en_US-amy-medium",
                "lfm3VoiceFr": "female-french",
                "lfm3VoiceEn": "female-american-english",
                "neuttsVoiceFr": "camille",
                "neuttsVoiceEn": "amelia",
                "customKey": 1,
            }
        ),
        encoding="utf-8",
    )
    cfg = cfgmod.load_config()
    assert cfg["languages"] == ["fr", "en"]
    assert cfg["phononVoiceFr"] == "noemie"
    assert cfg["phononVoiceEn"] == "easton"
    cfgmod.save_config(cfg)
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    for legacy in (
        "voice",
        "language",
        "sapiVoice",
        "voiceFr",
        "voiceEn",
        "piperVoiceFr",
        "piperVoiceEn",
        "lfm3VoiceFr",
        "lfm3VoiceEn",
        "neuttsVoiceFr",
        "neuttsVoiceEn",
    ):
        assert legacy not in on_disk
    assert on_disk["customKey"] == 1


def test_auto_send_parses_strictly():
    assert cfgmod.normalize_config({"autoSend": False})["autoSend"] is False
    assert cfgmod.normalize_config({"autoSend": "false"})["autoSend"] is False
    assert cfgmod.normalize_config({"autoSend": "TRUE"})["autoSend"] is True
    assert cfgmod.normalize_config({"autoSend": "maybe"})["autoSend"] is False
    assert cfgmod.normalize_config({"autoSend": 0})["autoSend"] is False
    assert cfgmod.normalize_config({})["autoSend"] is True


def test_malformed_config_is_rejected_without_overwriting(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENCODE_VOICE_CONFIG_DIR", str(tmp_path))
    path = tmp_path / "config.json"
    original = '{"autoSend": false,'
    path.write_text(original, encoding="utf-8")
    with pytest.raises(cfgmod.ConfigError):
        cfgmod.load_config()
    with pytest.raises(cfgmod.ConfigError):
        cfgmod.save_config(cfgmod.DEFAULT_CONFIG)
    with pytest.raises(cfgmod.ConfigError):
        cfgmod.apply_patch(cfgmod.DEFAULT_CONFIG, {"silenceMs": 1200})
    assert path.read_text(encoding="utf-8") == original


def test_startup_only_keys_are_not_patchable():
    assert cfgmod.PATCHABLE_KEYS == tuple(key for key in cfgmod.DEFAULT_CONFIG if key not in cfgmod.STARTUP_ONLY_KEYS)
    assert "port" not in cfgmod.PATCHABLE_KEYS
    assert "sttModel" not in cfgmod.PATCHABLE_KEYS
    assert "sttDevice" not in cfgmod.PATCHABLE_KEYS


def test_stt_engine_and_spoken_languages_defaults_and_validation():
    cfg = cfgmod.normalize_config({})
    assert cfg["sttEngine"] == "phonon"
    assert cfg["spokenLanguages"] == ["fr", "en"]
    assert "sttEngine" in cfgmod.STARTUP_ONLY_KEYS
    assert "sttEngine" not in cfgmod.PATCHABLE_KEYS
    assert "spokenLanguages" in cfgmod.PATCHABLE_KEYS
    assert "spokenLanguages" in cfgmod.PREVIEW_KEYS
    assert cfgmod.normalize_config({"sttEngine": "PHONON"})["sttEngine"] == "phonon"
    assert cfgmod.normalize_config({"sttEngine": "WHISPER"})["sttEngine"] == "whisper"
    assert cfgmod.normalize_config({"spokenLanguages": ["EN", "fr", "de", "en"]})["spokenLanguages"] == ["en", "fr"]
    assert cfgmod.normalize_config({"spokenLanguages": []})["spokenLanguages"] == ["fr", "en"]
    assert cfgmod.normalize_config({"spokenLanguages": "fr"})["spokenLanguages"] == ["fr"]
    result = cfgmod.with_overrides(cfgmod.normalize_config({}), {"spokenLanguages": ["en"]})
    assert result["spokenLanguages"] == ["en"]
    with pytest.raises(ValueError, match="sttEngine"):
        cfgmod.with_overrides(cfgmod.normalize_config({}), {"sttEngine": "phonon"})


def test_stop_on_lock_defaults_on_and_only_explicit_false_disables():
    assert cfgmod.normalize_config({})["stopOnLock"] is True
    assert cfgmod.normalize_config({"stopOnLock": False})["stopOnLock"] is False
    assert cfgmod.normalize_config({"stopOnLock": "false"})["stopOnLock"] is False
    assert cfgmod.normalize_config({"stopOnLock": "FALSE"})["stopOnLock"] is False
    assert cfgmod.normalize_config({"stopOnLock": True})["stopOnLock"] is True
    assert cfgmod.normalize_config({"stopOnLock": "true"})["stopOnLock"] is True
    for value in ("maybe", 0, 1, None, [], ""):
        assert cfgmod.normalize_config({"stopOnLock": value})["stopOnLock"] is True, repr(value)
    assert "stopOnLock" in cfgmod.PATCHABLE_KEYS


def test_beep_on_start_defaults_on_and_only_explicit_false_disables():
    assert cfgmod.normalize_config({})["beepOnStart"] is True
    assert cfgmod.normalize_config({"beepOnStart": False})["beepOnStart"] is False
    assert cfgmod.normalize_config({"beepOnStart": "false"})["beepOnStart"] is False
    assert cfgmod.normalize_config({"beepOnStart": "FALSE"})["beepOnStart"] is False
    assert cfgmod.normalize_config({"beepOnStart": True})["beepOnStart"] is True
    assert cfgmod.normalize_config({"beepOnStart": "true"})["beepOnStart"] is True
    for value in ("maybe", 0, 1, None, [], ""):
        assert cfgmod.normalize_config({"beepOnStart": value})["beepOnStart"] is True, repr(value)
    assert "beepOnStart" in cfgmod.PATCHABLE_KEYS


def test_speech_rewrite_defaults_on_and_only_explicit_false_disables():
    assert cfgmod.normalize_config({})["speechRewrite"] is True
    assert cfgmod.normalize_config({"speechRewrite": False})["speechRewrite"] is False
    assert cfgmod.normalize_config({"speechRewrite": "false"})["speechRewrite"] is False
    assert cfgmod.normalize_config({"speechRewrite": "FALSE"})["speechRewrite"] is False
    assert cfgmod.normalize_config({"speechRewrite": True})["speechRewrite"] is True
    assert cfgmod.normalize_config({"speechRewrite": "true"})["speechRewrite"] is True
    for value in ("maybe", 0, 1, None, [], ""):
        assert cfgmod.normalize_config({"speechRewrite": value})["speechRewrite"] is True, repr(value)
    assert "speechRewrite" in cfgmod.PATCHABLE_KEYS


def test_voice_mode_timeout_is_a_live_setting():
    assert cfgmod.normalize_config({})["voiceModeTimeoutMinutes"] == 15
    assert cfgmod.normalize_config({"voiceModeTimeoutMinutes": 30})["voiceModeTimeoutMinutes"] == 30
    assert cfgmod.normalize_config({"voiceModeTimeoutMinutes": 0})["voiceModeTimeoutMinutes"] == 0
    assert cfgmod.normalize_config({"voiceModeTimeoutMinutes": -5})["voiceModeTimeoutMinutes"] == 0
    assert cfgmod.normalize_config({"voiceModeTimeoutMinutes": 999})["voiceModeTimeoutMinutes"] == 240
    assert cfgmod.normalize_config({"voiceModeTimeoutMinutes": "soon"})["voiceModeTimeoutMinutes"] == 15
    assert "voiceModeTimeoutMinutes" in cfgmod.PATCHABLE_KEYS


@pytest.mark.parametrize(
    ("value", "expected"), [(True, True), ("true", True), (False, False), ("maybe", False), (1, False)]
)
def test_only_an_explicit_true_opens_the_microphone_during_an_answer(value, expected):
    assert cfgmod.normalize_config({"stopWhileSpeaking": value})["stopWhileSpeaking"] is expected
    assert cfgmod.normalize_config({})["stopWhileSpeaking"] is True


def test_wake_word_defaults_off_follows_voice_or_custom_and_is_live():
    assert cfgmod.DEFAULT_CONFIG["wakeWordEnabled"] is False
    assert cfgmod.DEFAULT_CONFIG["wakeWord"] == "auto"
    assert cfgmod.normalize_config({})["wakeWordEnabled"] is False
    assert cfgmod.normalize_config({"wakeWordEnabled": True})["wakeWordEnabled"] is True
    assert cfgmod.normalize_config({"wakeWordEnabled": "true"})["wakeWordEnabled"] is True
    for value in (1, "yes", "on", [], None):
        assert cfgmod.normalize_config({"wakeWordEnabled": value})["wakeWordEnabled"] is False, repr(value)
    assert cfgmod.normalize_config({"wakeWord": "  Open   Code  "})["wakeWord"] == "Open Code"
    assert cfgmod.normalize_config({"wakeWord": "auto"})["wakeWord"] == "auto"
    for value in ("", "   ", "x" * 65, 1, [], None):
        assert cfgmod.normalize_config({"wakeWord": value})["wakeWord"] == "auto", repr(value)
    assert "wakeWordEnabled" in cfgmod.PATCHABLE_KEYS
    assert "wakeWord" in cfgmod.PATCHABLE_KEYS


def test_normalized_config_matches_the_previous_snapshot_plus_tts_engine():
    expected = {
        "audioSetup": "auto",
        "autoSend": True,
        "beepOnStart": True,
        "idleExitMinutes": 15,
        "inputDevice": "default",
        "languages": ["fr", "en"],
        "maxSpeakChars": 1200,
        "maxUtteranceMs": 60000,
        "minVoiceMs": 160,
        "outputDevice": "default",
        "phononModel": "dedicated",
        "phononVoiceEn": "easton",
        "phononVoiceFr": "noemie",
        "port": 8765,
        "silenceMs": 1200,
        "speechRewrite": True,
        "speed": 1.2,
        "spokenLanguages": ["fr", "en"],
        "stopOnLock": True,
        "stopWhileSpeaking": True,
        "sttDevice": "auto",
        "sttEngine": "phonon",
        "sttModel": "large-v3-turbo",
        "ttsEngine": "phonon",
        "voiceModeTimeoutMinutes": 15,
        "wakeWord": "auto",
        "wakeWordEnabled": False,
    }
    for info in (*STT_ENGINES.values(), *TTS_ENGINES.values()):
        for spec in info.settings:
            if spec.key not in expected:
                expected[spec.key] = spec.default
    assert cfgmod.normalize_config({}) == expected


def test_a_present_user_config_loads_and_saves_with_every_value_kept(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENCODE_VOICE_CONFIG_DIR", str(tmp_path))
    path = tmp_path / "config.json"
    values = {
        "port": 9100,
        "languages": ["en", "fr"],
        "spokenLanguages": ["fr"],
        "inputDevice": "FiiO K11",
        "outputDevice": "Headset Earphone",
        "speed": 1.35,
        "phononVoiceFr": "coralie",
        "phononVoiceEn": "zoey",
        "phononModel": "multilingual",
        "sttEngine": "whisper",
        "ttsEngine": "phonon",
        "sttModel": "large-v3-turbo",
        "sttDevice": "cuda",
        "autoSend": False,
        "speechRewrite": False,
        "audioSetup": "headphones",
        "wakeWordEnabled": True,
        "wakeWord": "Open Code",
        "stopWhileSpeaking": False,
        "stopOnLock": False,
        "beepOnStart": False,
        "voiceModeTimeoutMinutes": 30,
        "maxSpeakChars": 900,
        "silenceMs": 1500,
        "minVoiceMs": 200,
        "maxUtteranceMs": 90000,
        "idleExitMinutes": 0,
    }
    path.write_text(json.dumps(values), encoding="utf-8")
    cfg = cfgmod.load_config()
    for key, value in values.items():
        assert cfg[key] == value
    saved = cfgmod.save_config(cfg)
    for key, value in values.items():
        assert saved[key] == value
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    for key, value in values.items():
        assert on_disk[key] == value


def test_voices_of_an_inactive_fake_engine_stay_in_the_config(tmp_path, monkeypatch):
    from daemon.catalog import TTS_ENGINES, EngineInfo, SettingSpec, Voice

    fake = EngineInfo(
        id="acme",
        label="Acme",
        licence="MIT",
        settings=(SettingSpec(key="acmeVoiceFr", default="ava", choices=("ava", "bea")),),
        voices={
            "fr": (
                Voice(id="ava", name="Ava", label="Ava", gender="female"),
                Voice(id="bea", name="Bea", label="Bea", gender="female"),
            )
        },
        voice_keys={"fr": "acmeVoiceFr"},
        default_voices={"fr": "ava"},
    )
    monkeypatch.setitem(TTS_ENGINES, "acme", fake)
    monkeypatch.setenv("OPENCODE_VOICE_CONFIG_DIR", str(tmp_path))
    assert cfgmod.normalize_config({"ttsEngine": "acme"})["ttsEngine"] == "acme"
    cfg = cfgmod.normalize_config({"ttsEngine": "phonon", "acmeVoiceFr": "bea"})
    assert cfg["ttsEngine"] == "phonon"
    assert cfg["acmeVoiceFr"] == "bea"
    saved = cfgmod.save_config(cfg)
    assert saved["acmeVoiceFr"] == "bea"
    on_disk = json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))
    assert on_disk["ttsEngine"] == "phonon"
    assert on_disk["acmeVoiceFr"] == "bea"


def test_old_tts_engine_values_become_phonon_and_tts_engine_is_startup_only():
    for engine in ("lfm3", "neutts", "piper", "sapi"):
        assert cfgmod.normalize_config({"ttsEngine": engine})["ttsEngine"] == "phonon"
        assert cfgmod.normalize_config({"ttsEngine": engine.upper()})["ttsEngine"] == "phonon"
    assert cfgmod.normalize_config({"ttsEngine": "PHONON"})["ttsEngine"] == "phonon"
    assert "ttsEngine" in cfgmod.STARTUP_ONLY_KEYS
    assert "ttsEngine" not in cfgmod.PATCHABLE_KEYS
    assert "ttsEngine" not in cfgmod.LEGACY_KEYS


@pytest.mark.parametrize(
    ("key", "engines"),
    [("sttEngine", STT_ENGINES), ("ttsEngine", TTS_ENGINES)],
)
def test_unknown_engine_names_raise_config_error_naming_value_choices_and_config_json(key, engines):
    with pytest.raises(cfgmod.ConfigError) as raised:
        cfgmod.normalize_config({key: "misspelled"})
    message = str(raised.value)
    assert key in message
    assert "misspelled" in message
    assert "config.json" in message
    for engine_id in engines:
        assert engine_id in message


def test_startup_unknown_engine_config_error_exits_2_and_logs_clear_line(tmp_path, monkeypatch):
    from daemon import __main__ as main_module

    config_dir = tmp_path / "voice"
    config_dir.mkdir()
    (config_dir / "config.json").write_text(json.dumps({"ttsEngine": "misspelled"}), encoding="utf-8")
    log_file = tmp_path / "voice.log"
    monkeypatch.setenv("OPENCODE_VOICE_CONFIG_DIR", str(config_dir))

    def fail_service(*args, **kwargs):
        raise AssertionError("invalid engine config must exit before service setup")

    monkeypatch.setattr(main_module, "VoiceService", fail_service)
    assert main_module.main(["--log", str(log_file)]) == 2
    text = log_file.read_text(encoding="utf-8")
    assert "stage=config_error" in text
    assert "misspelled" in text
    assert "config.json" in text
    assert "phonon" in text


def test_audio_setup_defaults_to_auto_and_is_live():
    assert cfgmod.DEFAULT_CONFIG["audioSetup"] == "auto"
    assert cfgmod.normalize_config({})["audioSetup"] == "auto"
    assert cfgmod.normalize_config({"audioSetup": "headphones"})["audioSetup"] == "headphones"
    assert cfgmod.normalize_config({"audioSetup": "speakers"})["audioSetup"] == "speakers"
    assert cfgmod.normalize_config({"audioSetup": " SPEAKERS "})["audioSetup"] == "speakers"
    for value in ("earbuds", "", None, 1, [], "Headset"):
        assert cfgmod.normalize_config({"audioSetup": value})["audioSetup"] == "auto", repr(value)
    assert "audioSetup" in cfgmod.PATCHABLE_KEYS
    assert "audioSetup" not in cfgmod.STARTUP_ONLY_KEYS
