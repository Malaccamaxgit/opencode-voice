"""Conformance tests for every registered engine, and a full fake-engine swap test."""

from __future__ import annotations

import importlib.util
import json
import logging
import secrets
import socket
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass

import numpy as np
import pytest

from daemon import catalog, config as config_mod, http_api, service as service_mod
from daemon import stt as stt_mod
from daemon import tts as tts_mod
from daemon.audio_io import CaptureResult
from daemon.auth import sign
from daemon.config import config_path, normalize_config, save_config
from daemon.stt.types import SpeechRecognizer
from daemon.tts import TtsRuntime
from daemon.tts.types import SpeechSynthesizer
from tests.fake_engines import (
    FAKE_STT_INFO,
    FAKE_TTS_INFO,
    FakeSpeechSynthesizer,
    FakeSttRecognizer,
)


def _entries():
    for engine_id, entry in stt_mod._RECOGNIZERS.items():
        yield "stt", engine_id, entry.factory, SpeechRecognizer
    for engine_id, entry in tts_mod._SYNTHESIZERS.items():
        yield "tts", engine_id, entry.factory, SpeechSynthesizer


def _config(kind: str, engine_id: str) -> dict[str, object]:
    base: dict[str, object] = {
        "languages": ["fr"],
        "spokenLanguages": ["fr"],
        "sttEngine": engine_id if kind == "stt" else catalog.DEFAULT_STT,
        "ttsEngine": engine_id if kind == "tts" else catalog.DEFAULT_TTS,
    }
    if kind == "tts":
        base["phononModel"] = "dedicated"
    else:
        base["sttModel"] = "large-v3-turbo"
        base["sttDevice"] = "auto"
    return base


def test_catalogue_ids_and_registry_ids_are_equal():
    assert set(catalog.STT_ENGINES) == set(stt_mod.available_engines())
    assert set(catalog.TTS_ENGINES) == set(tts_mod.available_engines())
    assert tuple(catalog.STT_ENGINES) == stt_mod.available_engines()
    assert tuple(catalog.TTS_ENGINES) == tts_mod.available_engines()


@pytest.mark.parametrize(("kind", "engine_id", "factory", "protocol"), list(_entries()))
def test_adapter_has_protocol_and_describe_and_close_work_before_load(
    kind, engine_id, factory, protocol, monkeypatch, tmp_path
):
    monkeypatch.setenv("OPENCODE_VOICE_MODELS_DIR", str(tmp_path))
    adapter = factory(_config(kind, engine_id), lambda _: None)
    methods = [name for name in protocol.__protocol_attrs__ if callable(getattr(protocol, name, None))]
    for name in methods:
        assert callable(getattr(adapter, name, None)), f"{engine_id} lacks {name}"
    for name in protocol.__protocol_attrs__:
        if name not in methods:
            assert hasattr(adapter, name), f"{engine_id} lacks {name}"
    described = adapter.describe()
    assert isinstance(described, dict) and described
    adapter.close()
    adapter.close()


@pytest.mark.parametrize("engine_id", list(stt_mod.available_engines()))
def test_stt_engine_language_identification_contract(engine_id):
    entry = stt_mod._RECOGNIZERS[engine_id]
    config = _config("stt", engine_id)
    config["languages"] = ["fr", "en"]
    config["spokenLanguages"] = ["fr", "en"]
    adapter = entry.factory(config, lambda _: None)
    try:
        capabilities = adapter.capabilities()
        if capabilities.has_language_id:
            assert callable(getattr(adapter, "identify", None))
        else:
            identifier = adapter.make_identifier()
            assert identifier is not None
            assert isinstance(getattr(identifier, "name", None), str) and identifier.name
            for method in ("load", "identify", "close"):
                assert callable(getattr(identifier, method, None))
    finally:
        adapter.close()


def _deny_network(monkeypatch):
    def denied(*args, **kwargs):
        raise AssertionError("loading a missing model must not access the network")

    monkeypatch.setattr(socket.socket, "connect", denied)
    monkeypatch.setattr(socket, "create_connection", denied)


@dataclass(frozen=True)
class MissingModelCase:
    env: dict[str, str]
    required: tuple[tuple[str, ...], ...]
    patch_find_spec: bool = False


_MISSING_MODEL_CASES: dict[tuple[str, str], MissingModelCase] = {
    ("tts", "phonon"): MissingModelCase(
        env={"OPENCODE_VOICE_MODELS_DIR": "{tmp}"},
        required=(("missing", "download_assets"),),
    ),
    ("stt", "whisper"): MissingModelCase(
        env={"OPENCODE_VOICE_MODELS_DIR": "{tmp}"},
        required=(("missing",), ("install", "download_assets")),
        patch_find_spec=True,
    ),
    ("stt", "phonon"): MissingModelCase(
        env={
            "OPENCODE_VOICE_MODELS_DIR": "{tmp}",
            "OPENCODE_VOICE_PHONON_PYTHON": "{tmp}/missing-python.exe",
        },
        required=(("not found",), ("install", "point opencode_voice_phonon_python")),
    ),
}


def _patch_find_spec(monkeypatch, present: bool) -> None:
    original = importlib.util.find_spec

    def fake(name, package=None):
        if name == "faster_whisper":
            return object() if present else None
        return original(name, package)

    monkeypatch.setattr(importlib.util, "find_spec", fake)


def _registered_engines() -> list[tuple[str, str]]:
    return [
        *[("stt", engine_id) for engine_id in stt_mod.available_engines()],
        *[("tts", engine_id) for engine_id in tts_mod.available_engines()],
    ]


def test_every_registered_engine_has_a_missing_model_case():
    missing = [
        f"{kind}/{engine_id}"
        for kind, engine_id in _registered_engines()
        if (kind, engine_id) not in _MISSING_MODEL_CASES
    ]
    assert not missing, (
        "No missing-model conformance case for: "
        + ", ".join(missing)
        + ". Add its setup and expected message to _MISSING_MODEL_CASES in tests/test_engine_conformance.py. "
        "See docs/ADDING_AN_ENGINE.md."
    )


@pytest.mark.parametrize(("kind", "engine_id"), _registered_engines())
def test_every_missing_model_is_a_local_error_and_starts_no_download(kind, engine_id, monkeypatch, tmp_path):
    case = _MISSING_MODEL_CASES.get((kind, engine_id))
    assert case is not None, (
        f"No missing-model conformance case for {kind} engine '{engine_id}'. "
        "Add its setup to _MISSING_MODEL_CASES in tests/test_engine_conformance.py. "
        "See docs/ADDING_AN_ENGINE.md."
    )
    registry = stt_mod._RECOGNIZERS if kind == "stt" else tts_mod._SYNTHESIZERS
    entry = registry[engine_id]
    for key, value in case.env.items():
        monkeypatch.setenv(key, value.replace("{tmp}", str(tmp_path)))
    if case.patch_find_spec:
        _patch_find_spec(monkeypatch, True)
    _deny_network(monkeypatch)
    adapter = entry.factory(_config(kind, engine_id), lambda _: None)
    try:
        with pytest.raises(Exception) as excinfo:
            adapter.load()
        message = str(excinfo.value).lower()
        for options in case.required:
            assert any(token in message for token in options), (
                f"{kind}/{engine_id} missing-model error must mention one of {options}: {message!r}"
            )
        assert "http" not in message
    finally:
        adapter.close()
        adapter.close()


def _signed_http(port: int, instance: str):
    base = f"http://127.0.0.1:{port}"

    def call(method: str, path: str, body: dict[str, object] | None = None):
        data = b"" if body is None else json.dumps(body).encode("utf-8")
        nonce = secrets.token_hex(32)
        proof = sign("request", port, instance, nonce, method, path, body=data)
        headers = {"X-Voice-Nonce": nonce, "X-Voice-Proof": proof}
        if body is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            base + path, data=None if body is None else data, headers=headers, method=method
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    return call


def test_fake_adapters_are_strict_about_contract_attributes():
    tts = FakeSpeechSynthesizer({}, lambda _: None)
    assert not hasattr(tts, "config")
    tts.close()
    stt = FakeSttRecognizer({}, lambda _: None)
    capabilities = stt.capabilities()
    if capabilities.has_language_id:
        assert callable(getattr(stt, "identify", None))
    stt.close()


def test_fake_engines_through_the_isolated_production_path(monkeypatch, tmp_path):
    from daemon.inference_worker import IsolatedSttRuntime, IsolatedTtsEngine

    monkeypatch.setenv("OPENCODE_VOICE_MODELS_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("OPENCODE_VOICE_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("OPENCODE_VOICE_LOG", str(tmp_path / "voice.log"))
    monkeypatch.setitem(catalog.TTS_ENGINES, FAKE_TTS_INFO.id, FAKE_TTS_INFO)
    monkeypatch.setitem(catalog.STT_ENGINES, FAKE_STT_INFO.id, FAKE_STT_INFO)
    monkeypatch.setitem(
        tts_mod._SYNTHESIZERS,
        FAKE_TTS_INFO.id,
        tts_mod.SynthesizerEntry(FakeSpeechSynthesizer, lambda config: True),
    )
    monkeypatch.setitem(
        stt_mod._RECOGNIZERS,
        FAKE_STT_INFO.id,
        stt_mod.RecognizerEntry(FakeSttRecognizer, lambda config: True, True),
    )
    monkeypatch.setattr(IsolatedTtsEngine, "FACTORY", "tests.fake_engines:make_fake_tts_runtime")
    monkeypatch.setattr(IsolatedSttRuntime, "FACTORY", "tests.fake_engines:make_fake_stt_runtime")
    monkeypatch.setattr(
        config_mod,
        "PATCHABLE_KEYS",
        (*config_mod.PATCHABLE_KEYS, "fakeVoiceFr", "fakeVoiceEn", "fakeTtsMode"),
    )
    monkeypatch.setattr(
        config_mod,
        "PREVIEW_KEYS",
        (*config_mod.PREVIEW_KEYS, "fakeVoiceFr", "fakeVoiceEn"),
    )

    config = normalize_config(
        {
            "ttsEngine": FAKE_TTS_INFO.id,
            "sttEngine": FAKE_STT_INFO.id,
            "languages": ["fr", "en"],
            "spokenLanguages": ["fr"],
            "audioSetup": "headphones",
        }
    )
    save_config(config)
    played: list[dict[str, float]] = []
    monkeypatch.setattr(
        service_mod.audio_io,
        "record_utterance",
        lambda cfg, cancel, log, **kwargs: CaptureResult(
            audio=np.ones(1600, dtype=np.float32),
            duration_ms=1000,
            voiced_ms=1000,
            peak=0.2,
            device="Fake Mic",
            host_api="WASAPI",
        ),
    )

    def fake_play(samples, sample_rate, cfg, stop_event, log, *, on_fallback=None):
        played.append({"peak": float(np.max(np.abs(samples))), "rate": float(sample_rate)})
        return {"device": "Fake Out", "fallback": False}

    monkeypatch.setattr(service_mod.audio_io, "play_audio", fake_play)
    logger = logging.getLogger("voice-isolated-fake-test")
    logger.handlers.clear()
    logger.addHandler(logging.NullHandler())
    svc = service_mod.VoiceService(config, logger, 8765, background=False)
    assert isinstance(svc.tts, IsolatedTtsEngine)
    assert isinstance(svc.stt, IsolatedSttRuntime)
    tts_proc = None
    stt_proc = None
    try:
        svc._load_models()
        assert svc.tts_ready.is_set() and svc.stt_ready.is_set()
        tts_pid = svc.tts._worker.pid
        stt_pid = svc.stt._worker.pid
        assert tts_pid and stt_pid and tts_pid != stt_pid
        tts_proc = svc.tts._worker._process
        stt_proc = svc.stt._worker._process
        assert tts_proc is not None and stt_proc is not None
        assert tts_proc.is_alive() and stt_proc.is_alive()

        owner = {"clientId": "isolated-fake", "generation": 1}
        spoken = svc.speak("Bonjour.", language="fr", owner=owner)
        assert spoken["engine"] == "fake_tts"
        assert spoken["spoken_chunks"] == 1
        assert "error" not in spoken
        baseline_peak = played[-1]["peak"]

        heard = svc.listen(owner)
        assert heard["text"] == "fake heard"
        assert heard["language"] == "fr"

        saved = svc.update_config({"fakeVoiceFr": "fake_fr_alt"})
        assert saved["fakeVoiceFr"] == "fake_fr_alt"
        spoken = svc.speak("Bonjour.", language="fr", owner=owner)
        assert "error" not in spoken
        assert played[-1]["peak"] != baseline_peak

        svc.update_config({"fakeTtsMode": "fail"})
        result = svc.speak("Bonjour.", language="fr", owner=owner)
        assert "fake synth failed" in result["error"]
        assert not result.get("fatal")
        assert svc.tts._worker.pid == tts_pid
        svc.update_config({"fakeTtsMode": "ok"})
        recovered = svc.speak("Bonjour.", language="fr", owner=owner)
        assert "error" not in recovered
    finally:
        svc.close()
    assert tts_proc is not None and not tts_proc.is_alive()
    assert stt_proc is not None and not stt_proc.is_alive()


def test_swap_fake_engines_through_registries_without_editing_production_code(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENCODE_VOICE_MODELS_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("OPENCODE_VOICE_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("OPENCODE_VOICE_LOG", str(tmp_path / "voice.log"))
    FakeSpeechSynthesizer.instances.clear()
    FakeSttRecognizer.instances.clear()

    monkeypatch.setitem(catalog.TTS_ENGINES, FAKE_TTS_INFO.id, FAKE_TTS_INFO)
    monkeypatch.setitem(catalog.STT_ENGINES, FAKE_STT_INFO.id, FAKE_STT_INFO)
    monkeypatch.setitem(
        tts_mod._SYNTHESIZERS,
        FAKE_TTS_INFO.id,
        tts_mod.SynthesizerEntry(FakeSpeechSynthesizer, lambda config: True),
    )
    monkeypatch.setitem(
        stt_mod._RECOGNIZERS,
        FAKE_STT_INFO.id,
        stt_mod.RecognizerEntry(FakeSttRecognizer, lambda config: True, False),
    )
    phonon_calls: list[object] = []

    def forbidden_phonon(config, log):
        phonon_calls.append(config)
        raise AssertionError("Phonon must never be created in the swap test")

    original_phonon = tts_mod._SYNTHESIZERS["phonon"]
    monkeypatch.setitem(
        tts_mod._SYNTHESIZERS,
        "phonon",
        tts_mod.SynthesizerEntry(forbidden_phonon, original_phonon.installed),
    )
    monkeypatch.setattr(service_mod, "create_tts", lambda config, log: TtsRuntime(config, log))
    monkeypatch.setattr(
        config_mod,
        "PREVIEW_KEYS",
        (*config_mod.PREVIEW_KEYS, "fakeVoiceFr", "fakeVoiceEn"),
    )

    config = normalize_config(
        {
            "ttsEngine": FAKE_TTS_INFO.id,
            "sttEngine": FAKE_STT_INFO.id,
            "languages": ["fr", "en"],
            "spokenLanguages": ["fr"],
            "audioSetup": "headphones",
        }
    )
    assert config["ttsEngine"] == "fake_tts"
    assert config["sttEngine"] == "fake_stt"
    save_config(config)

    played: list[dict[str, object]] = []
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

    def fake_play(samples, sample_rate, cfg, stop_event, log, *, on_fallback=None):
        played.append({"samples": len(samples), "rate": sample_rate})
        return {"device": "Fake Out", "fallback": False}

    monkeypatch.setattr(service_mod.audio_io, "play_audio", fake_play)

    logger = logging.getLogger("voice-swap-test")
    logger.handlers.clear()
    logger.addHandler(logging.NullHandler())
    svc = service_mod.VoiceService(config, logger, 8765, background=False)
    svc._load_models()
    assert svc.stt_ready.is_set() and svc.tts_ready.is_set()
    server = http_api.make_server(svc, 0)
    port = server.server_address[1]
    instance = server.RequestHandlerClass.instance
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    call = _signed_http(port, instance)
    owner = {"clientId": "swap-test", "generation": 1}
    try:
        status, spoken = call("POST", "/speak", {"text": "Bonjour.", "language": "fr", **owner})
        assert status == 200
        assert spoken["engine"] == "fake_tts" and spoken["spoken_chunks"] == 1
        assert "error" not in spoken

        status, heard = call("POST", "/listen", owner)
        assert status == 200
        assert heard["text"] == "fake heard"

        status, saved = call("POST", "/config", {"silenceMs": 900})
        assert status == 200
        assert saved["config"]["silenceMs"] == 900
        assert saved["config"]["ttsEngine"] == "fake_tts"
        assert saved["config"]["sttEngine"] == "fake_stt"
        assert saved["config"]["fakeVoiceFr"] == "fake_fr"
        on_disk = json.loads(config_path().read_text(encoding="utf-8"))
        assert on_disk["ttsEngine"] == "fake_tts" and on_disk["sttEngine"] == "fake_stt"

        status, health = call("GET", "/health")
        assert status == 200
        assert health["tts_engine"] == "fake_tts"
        assert health["stt_engine"] == "fake_stt"
        assert "fake_stt" in health["stt_engines"]

        status, engines = call("GET", "/engines")
        assert status == 200
        assert engines["tts"]["active"] == "fake_tts"
        assert engines["tts"]["configured"] == "fake_tts"
        assert engines["stt"]["active"] == "fake_stt"
        assert engines["stt"]["configured"] == "fake_stt"
        fake_setting = next(item for item in engines["settings"] if item["key"] == "fakeVoiceFr")
        assert fake_setting["engine"] == "fake_tts"
        assert fake_setting["language"] == "fr"
        assert any(item["id"] == "fake_tts" and item["installed"] is True for item in engines["tts"]["engines"])

        status, voices = call("GET", "/voices")
        assert status == 200
        assert voices["engine"] == "fake_tts"
        assert voices["configKeysByLanguage"] == {"fr": "fakeVoiceFr", "en": "fakeVoiceEn"}
        assert voices["defaults"] == {"fr": "fake_fr", "en": "fake_en"}
        assert voices["voicesByLanguage"]["fr"][0]["wakeAliases"] == ["fakie"]

        status, preview = call(
            "POST",
            "/speak",
            {
                "text": "Bonjour.",
                "language": "fr",
                "overrides": {"fakeVoiceFr": "fake_fr_alt"},
                **owner,
            },
        )
        assert status == 200
        assert preview["engine"] == "fake_tts"
        assert FakeSpeechSynthesizer.instances[0].calls[-1]["voice"] == "fake_fr_alt"
        status, readback = call("GET", "/config")
        assert status == 200 and readback["config"]["fakeVoiceFr"] == "fake_fr"
        assert phonon_calls == []
    finally:
        call("POST", "/release", owner)
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        svc.close()

    fail_config = normalize_config(
        {
            "ttsEngine": FAKE_TTS_INFO.id,
            "sttEngine": FAKE_STT_INFO.id,
            "fakeTtsMode": "fail",
            "languages": ["fr", "en"],
            "spokenLanguages": ["fr"],
            "audioSetup": "headphones",
        }
    )
    failing = service_mod.VoiceService(fail_config, logger, 8765, background=False)
    try:
        failing._load_models()
        result = failing.speak("Bonjour.", language="fr", owner={"clientId": "fail-test", "generation": 1})
        assert "error" in result and "fake synth failed" in result["error"]
        assert not result.get("fatal")
        assert phonon_calls == []
    finally:
        failing.close()
