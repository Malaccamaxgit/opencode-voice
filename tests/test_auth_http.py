import json
import logging
import secrets
import socket
import threading
import time
import urllib.error
import urllib.request

import numpy as np
import pytest

from daemon import http_api, logs
from daemon import service as service_mod
from daemon.auth import sign, token_path
from daemon.config import normalize_config
from daemon.stt import SttResult


def test_daemon_log_rotates_and_keeps_transcript_out(monkeypatch):
    log_file = token_path().parent / "voice.log"
    logger = logs.configure_logging(log_file)
    try:
        rotating = [handler for handler in logger.handlers if hasattr(handler, "maxBytes")]
        assert len(rotating) == 1
        assert rotating[0].maxBytes == 1_000_000
        assert rotating[0].backupCount == 2

        svc = service_mod.VoiceService(normalize_config({}), logger, 0, background=False)
        spoken_text = "secret transcript words"

        class FakeStt:
            device = "cpu"
            compute_type = "int8"
            warning = None

            def validate_languages(self, languages):
                return None

            def reconfigure(self, config):
                return None

            def transcribe(self, audio, languages=None, language=None):
                return SttResult(
                    text="confidential voice prompt",
                    language="fr",
                    detected_language="fr",
                    detected_probability=0.9,
                )

        class FakeTts:
            engine = "fake"

            def voice_config_keys(self):
                return {"fr": "phononVoiceFr", "en": "phononVoiceEn"}

            def reconfigure(self, config):
                return None

            def synthesize(self, text, language=None, voice=None, speed=None):
                return np.ones(10, dtype=np.float32), 16000

        def fake_capture(cfg, cancel, log):
            return service_mod.audio_io.CaptureResult(
                audio=np.ones(1600, dtype=np.float32),
                duration_ms=1000,
                voiced_ms=1000,
                peak=0.2,
                device="Fake Mic",
                host_api="WASAPI",
            )

        monkeypatch.setattr(service_mod.audio_io, "record_utterance", fake_capture)
        monkeypatch.setattr(
            service_mod.audio_io,
            "play_audio",
            lambda *args, **kwargs: {"device": "Fake Out", "fallback": False, "warning": None, "blocks": 1},
        )
        svc.stt = FakeStt()
        svc.tts = FakeTts()
        svc.stt_ready.set()
        svc.stt_finished.set()
        svc.tts_ready.set()
        svc.tts_finished.set()
        owner = {"clientId": "log-test", "generation": 1}
        heard = svc.listen(owner)
        assert heard["text"] == "confidential voice prompt"
        spoken = svc.speak(spoken_text, language="fr", owner=owner)
        assert "error" not in spoken
        svc.release(owner)
        for handler in logger.handlers:
            handler.flush()
        logged = log_file.read_text(encoding="utf-8")
        assert "listen result" in logged and "speak result" in logged
        assert "confidential voice prompt" not in logged
        assert spoken_text not in logged
    finally:
        for handler in list(logger.handlers):
            handler.close()
            logger.removeHandler(handler)


def _serve(svc):
    server = http_api.make_server(svc, 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def stop():
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

    return server, stop


def _http_call(port, method, path, headers=None, body=None):
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def test_get_engines_uses_the_same_guard_and_signing_as_other_routes(monkeypatch):
    logger = logging.getLogger("voice-http-test")
    logger.handlers.clear()
    logger.addHandler(logging.NullHandler())
    svc = service_mod.VoiceService(normalize_config({}), logger, 0, background=False)
    server, stop = _serve(svc)
    try:
        port = server.server_address[1]
        instance = server.RequestHandlerClass.instance
        status, payload = _http_call(port, "GET", "/engines")
        assert status == 401
        nonce = secrets.token_hex(32)
        proof = sign("request", port, instance, nonce, "GET", "/engines")
        status, payload = _http_call(port, "GET", "/engines", {"X-Voice-Nonce": nonce, "X-Voice-Proof": proof})
        assert status == 200
        assert payload["stt"]["active"] == "phonon"
        assert payload["tts"]["active"] == "phonon"
        assert any(item["key"] == "phononModel" for item in payload["settings"])
    finally:
        stop()


def test_get_voices_returns_503_for_service_unavailable(monkeypatch):
    from daemon.errors import ServiceUnavailable

    logger = logging.getLogger("voice-http-test")
    logger.handlers.clear()
    logger.addHandler(logging.NullHandler())
    svc = service_mod.VoiceService(normalize_config({}), logger, 0, background=False)

    def unavailable():
        raise ServiceUnavailable("voice daemon is stopping")

    monkeypatch.setattr(svc, "voices", unavailable)
    server, stop = _serve(svc)
    try:
        port = server.server_address[1]
        instance = server.RequestHandlerClass.instance
        nonce = secrets.token_hex(32)
        proof = sign("request", port, instance, nonce, "GET", "/voices")
        status, payload = _http_call(port, "GET", "/voices", {"X-Voice-Nonce": nonce, "X-Voice-Proof": proof})
        assert status == 503
        assert payload["error"] == "voice daemon is stopping"
    finally:
        stop()


def test_handler_timeout_disconnects_a_silent_client_and_keeps_a_slow_call(monkeypatch):
    assert http_api.VoiceHandler.timeout == 30
    monkeypatch.setattr(http_api.VoiceHandler, "timeout", 0.2)
    logger = logging.getLogger("voice-http-test")
    logger.handlers.clear()
    logger.addHandler(logging.NullHandler())
    svc = service_mod.VoiceService(normalize_config({}), logger, 0, background=False)

    def slow_health():
        time.sleep(0.6)
        return {"ok": True, "slow": True}

    monkeypatch.setattr(svc, "health", slow_health)
    server, stop = _serve(svc)
    try:
        port = server.server_address[1]
        with socket.create_connection(("127.0.0.1", port), timeout=3) as sock:
            sock.settimeout(2.5)
            began = time.monotonic()
            assert sock.recv(1) == b""
            assert time.monotonic() - began < 2.0
        instance = server.RequestHandlerClass.instance
        nonce = secrets.token_hex(32)
        proof = sign("request", port, instance, nonce, "GET", "/health")
        began = time.monotonic()
        status, payload = _http_call(port, "GET", "/health", {"X-Voice-Nonce": nonce, "X-Voice-Proof": proof})
        elapsed = time.monotonic() - began
        assert status == 200 and payload["slow"] is True
        assert elapsed >= 0.5
    finally:
        stop()


def test_nonce_cache_refuses_new_nonce_when_full_and_keeps_live_nonces():
    from daemon.errors import ServiceUnavailable

    assert http_api.NONCE_MAX_ENTRIES == 65536
    now = [1000.0]
    cache = http_api.NonceCache(ttl_seconds=60.0, max_entries=2, clock=lambda: now[0])
    assert cache.claim("a" * 64) is True
    assert cache.claim("b" * 64) is True
    with pytest.raises(ServiceUnavailable, match="too many requests"):
        cache.claim("c" * 64)
    assert cache.claim("a" * 64) is False
    assert cache.claim("b" * 64) is False


def test_full_nonce_cache_returns_503_and_keeps_replay_401():
    logger = logging.getLogger("voice-http-test")
    logger.handlers.clear()
    logger.addHandler(logging.NullHandler())
    svc = service_mod.VoiceService(normalize_config({}), logger, 0, background=False)
    server = http_api.make_server(svc, 0)
    server.nonce_cache = http_api.NonceCache(max_entries=1)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        instance = server.RequestHandlerClass.instance

        def call(nonce):
            proof = sign("request", port, instance, nonce, "GET", "/health")
            return _http_call(port, "GET", "/health", {"X-Voice-Nonce": nonce, "X-Voice-Proof": proof})

        assert call("a" * 64)[0] == 200
        status, payload = call("b" * 64)
        assert status == 503 and payload["error"] == "too many requests"
        status, payload = call("a" * 64)
        assert status == 401 and "already used" in payload["error"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_http_guard_authenticates_and_rejects_untrusted_requests():
    logger = logging.getLogger("voice-http-test")
    logger.addHandler(logging.NullHandler())
    svc = service_mod.VoiceService(normalize_config({}), logger, 0, background=False)
    server = http_api.make_server(svc, 0)
    port = server.server_address[1]
    instance = server.RequestHandlerClass.instance
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"

    def call(method, path, headers=None, body=None):
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(base + path, data=data, headers=headers or {}, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            payload = exc.read().decode("utf-8")
            try:
                payload = json.loads(payload)
            except Exception:
                pass
            return exc.code, payload

    try:

        def signed(method, path, body=None, nonce=None):
            nonce = nonce or secrets.token_hex(32)
            data = b"" if body is None else json.dumps(body).encode("utf-8")
            proof = sign("request", port, instance, nonce, method, path, body=data)
            headers = {"X-Voice-Nonce": nonce, "X-Voice-Proof": proof}
            return headers if body is None else {**headers, "Content-Type": "application/json"}

        auth = signed("GET", "/health")
        status, _ = call("GET", "/health")
        assert status == 401
        status, _ = call("GET", "/health", {**auth, "X-Voice-Proof": "wrong"})
        assert status == 401
        status, payload = call("GET", "/health", auth)
        assert status == 200 and payload["ok"] is True
        status, _ = call("GET", "/health", {**auth, "Host": f"evil.example:{port}"})
        assert status == 403
        status, _ = call("GET", "/health", {**auth, "Origin": "https://evil.example"})
        assert status == 403
        status, _ = call("GET", "/health", {**signed("GET", "/health"), "Origin": f"http://127.0.0.1:{port}"})
        assert status == 200
        owner = {"clientId": "auth-test", "generation": 1}
        status, payload = call("POST", "/hush", signed("POST", "/hush", owner), owner)
        assert status == 200 and payload["ignored"] is True
        status, _ = call("POST", "/hush", {**signed("POST", "/hush", owner), "Content-Type": "text/plain"}, owner)
        assert status == 415
        status, _ = call("POST", "/hush", {"Content-Type": "application/json"}, owner)
        assert status == 401
        status, _ = call("POST", "/listen", signed("POST", "/listen", {}), {})
        assert status == 400
        match_body = {
            "mode": "option",
            "transcript": ["always"],
            "options": [{"label": "Always allow", "value": "always"}],
        }
        status, payload = call("POST", "/match", signed("POST", "/match", match_body), match_body)
        assert status == 400 and "transcript must be a string" in payload["error"]
        status, _ = call("OPTIONS", "/health", {"Origin": "https://evil.example"})
        assert status == 405
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_unhandled_get_error_logs_the_type_and_not_the_message(monkeypatch, caplog):
    logger = logging.getLogger("voice-http-test")
    logger.handlers.clear()
    logger.addHandler(logging.NullHandler())
    svc = service_mod.VoiceService(normalize_config({}), logger, 0, background=False)

    def broken_health():
        raise RuntimeError("secret transcript words")

    monkeypatch.setattr(svc, "health", broken_health)
    caplog.set_level(logging.ERROR, logger="voice-http-test")
    server, stop = _serve(svc)
    try:
        port = server.server_address[1]
        instance = server.RequestHandlerClass.instance
        nonce = secrets.token_hex(32)
        proof = sign("request", port, instance, nonce, "GET", "/health")
        status, payload = _http_call(port, "GET", "/health", {"X-Voice-Nonce": nonce, "X-Voice-Proof": proof})
        assert status == 500
        assert payload["error"] == "secret transcript words"
        records = [record for record in caplog.records if "unhandled error" in record.getMessage()]
        assert len(records) == 1
        line = records[0].getMessage()
        assert "GET" in line and "/health" in line and "RuntimeError" in line
        assert "secret transcript words" not in caplog.text
    finally:
        stop()


def test_unhandled_post_error_is_logged_the_same_way(monkeypatch, caplog):
    logger = logging.getLogger("voice-http-test")
    logger.handlers.clear()
    logger.addHandler(logging.NullHandler())
    svc = service_mod.VoiceService(normalize_config({}), logger, 0, background=False)

    def broken_beep(owner):
        raise KeyError("speed")

    monkeypatch.setattr(svc, "beep", broken_beep)
    caplog.set_level(logging.ERROR, logger="voice-http-test")
    server, stop = _serve(svc)
    try:
        port = server.server_address[1]
        instance = server.RequestHandlerClass.instance
        nonce = secrets.token_hex(32)
        body = {"clientId": "error-test", "generation": 1}
        data = json.dumps(body).encode("utf-8")
        proof = sign("request", port, instance, nonce, "POST", "/beep", body=data)
        headers = {"X-Voice-Nonce": nonce, "X-Voice-Proof": proof, "Content-Type": "application/json"}
        status, _payload = _http_call(port, "POST", "/beep", headers, body)
        assert status == 500
        assert "KeyError" in caplog.text
        assert "'speed'" not in caplog.text
    finally:
        stop()
