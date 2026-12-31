"""Voice service: model loading, ownership, capture, transcription and speech."""

from __future__ import annotations

import logging
import os
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor, wait
from contextlib import contextmanager, nullcontext
from copy import deepcopy
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, NamedTuple

from . import __version__, audio_io, audio_setup, session_lock, windows_aec
from .audio_io import CaptureResult
from .auth import AuthError, ensure_token
from .config import load_config, log_path, with_overrides
from .config_store import ConfigStore
from .catalog import DEFAULT_STT, DEFAULT_TTS, STT_ENGINES, TTS_ENGINES
from .speech_split import split_speech
from .stt import SttResult, create_stt, installed_engines, is_uncertain_result
from .tts import create_tts, installed_engines as installed_tts_engines
from .errors import ConflictError, InferenceWorkerError, ServiceUnavailable
from .languages import normalize_languages, spoken_languages
from .navigation import match_exact
from .text_normalize import language_code
from .wake_gate import WakeGate
from .wake_word import configured_wake_word, split_wake_word
from .speech_text import (
    guard_transcript,
    is_echo,
    is_verbatim,
    match_confirmation,
    match_option,
    match_stop_command,
    prepare_speech,
)

PROTOCOL_VERSION = 7
CLAIM_TIMEOUT_SECONDS = 3.0
OWNER_TTL_SECONDS = 30 * 60
# A stop command is short. End its capture sooner than a prompt, and cap background talk.
STOP_WATCH_CAPTURE = {"silenceMs": 400, "maxUtteranceMs": 4000}
STOP_WATCH_CLOSE_SECONDS = 2.0  # the microphone must close within this time
STOP_WATCH_TRANSCRIBE_SECONDS = 2.0  # then wait this long for a running transcription
# On speakers, let the room go quiet after playback before opening the microphone again.
SPEAKERS_SETTLE_SECONDS = 0.4


def _wait_or_cancel(future: Future, cancel: threading.Event) -> bool:
    """True when the future is done. False when cancel was set first."""
    while not future.done():
        if cancel.is_set():
            return False
        wait([future], timeout=0.05)
    return True


class SpeechPlan(NamedTuple):
    chunks: list[str]
    cleaned: str
    truncated: bool
    answer_language: str
    forced_language: str
    hint_language: str | None


class SpeechPlayback(NamedTuple):
    spoken_chunks: int
    error: str | None
    fatal: bool
    output_device: str
    output_fallback: bool
    output_warning: str | None


def _speak_payload(
    text: str,
    plan: SpeechPlan,
    playback: SpeechPlayback,
    *,
    engine: str,
    interrupted: bool,
    speak_ms: int,
) -> dict[str, Any]:
    # A request was read in full only when every chunk played with no error or interruption.
    complete = playback.spoken_chunks == len(plan.chunks) and not playback.error and not interrupted
    payload: dict[str, Any] = {
        "spoken": plan.cleaned,
        "truncated": plan.truncated,
        "verbatim": complete and not plan.truncated and is_verbatim(text or "", plan.cleaned, plan.answer_language),
        "engine": engine,
        "languages": [plan.answer_language],
        "hint_language": plan.forced_language or (plan.hint_language or ""),
        "chunks": len(plan.chunks),
        "spoken_chunks": playback.spoken_chunks,
        "interrupted": interrupted,
        "speak_ms": speak_ms,
        "output_device": playback.output_device,
        "output_fallback": playback.output_fallback,
    }
    if playback.output_warning:
        payload["output_warning"] = playback.output_warning
    if playback.error:
        payload["error"] = playback.error
    if playback.fatal:
        payload["fatal"] = True
    return payload


class VoiceService:
    def __init__(
        self,
        config: dict[str, Any],
        logger: logging.Logger,
        startup_port: int,
        *,
        background: bool = True,
    ):
        try:
            ensure_token()
        except AuthError as exc:
            raise RuntimeError(str(exc)) from exc
        self.startup_port = int(startup_port)
        self.config = dict(config)
        self.config["port"] = self.startup_port
        self.logger = logger
        self.stt = create_stt(self.config, self._engine_log)
        self.tts = create_tts(self.config, self._engine_log)
        self.stt_ready = threading.Event()
        self.stt_finished = threading.Event()
        self.tts_ready = threading.Event()
        self.tts_finished = threading.Event()
        self.stt_error: str | None = None
        self.tts_error: str | None = None
        self.cancel_event = threading.Event()
        self.hush_event = threading.Event()
        self.state_lock = threading.Lock()
        self._state_cond = threading.Condition(self.state_lock)
        self.speak_lock = threading.Lock()
        self.settings_lock = threading.RLock()
        self.listening = False
        self.speaking = False
        self._active_requests = 0
        self.stopping = False
        self.voice_owner: dict[str, Any] | None = None
        # Highest generation each client released. A late request must not reopen the microphone.
        self._released: dict[str, int] = {}
        self.last_input_device = ""
        self.last_input_host_api = ""
        self.last_output_device = ""
        self.last_output_fallback = False
        self.last_error: str | None = None
        self._stop_event = threading.Event()
        self._idle_interval = 15.0
        self.last_activity = time.monotonic()
        self.last_heard_language: str | None = None
        self._playback_ended_at: float | None = None
        # The last text the daemon spoke. Memory only, cleared on claim, release and close.
        self._last_spoken_text: str | None = None
        # Wake precapture and the command deadline after a matched wake phrase. Memory only.
        self.wake_gate = WakeGate(self._engine_log)
        self._config_store = ConfigStore(self)
        self._lock_warning_logged = False
        self.started_at = time.time()
        self.server: ThreadingHTTPServer | None = None
        self._loader: threading.Thread | None = None
        self._idle: threading.Thread | None = None
        if background:
            self.start()

    def start(self) -> None:
        """Load models and watch for idle exit. Call this only after the port is bound."""
        if self._loader is None:
            self._loader = threading.Thread(target=self._load_models, name="voice-model-loader", daemon=True)
            self._loader.start()
            self._idle = threading.Thread(target=self._idle_monitor, name="voice-idle-monitor", daemon=True)
            self._idle.start()

    def _config_snapshot(self) -> dict[str, Any]:
        with self.settings_lock:
            return deepcopy(self.config)

    @contextmanager
    def request_slot(self):
        """Count an active request and refuse new work while the daemon is stopping."""
        with self._state_cond:
            if self.stopping:
                raise ServiceUnavailable("voice daemon is stopping")
            self._active_requests += 1
        try:
            yield
        finally:
            with self._state_cond:
                self._active_requests = max(0, self._active_requests - 1)
                self._state_cond.notify_all()
            self.touch()

    def effective_audio_setup(self, cfg: dict[str, Any] | None = None) -> str:
        """Return headphones or speakers. Explicit settings win; auto reads the output form factor."""
        config = cfg if cfg is not None else self._config_snapshot()
        return audio_setup.resolve_audio_setup(config.get("audioSetup"), config.get("outputDevice") or "default")

    def _start_windows_aec(self, cfg: dict[str, Any]) -> windows_aec.WindowsAecSession | None:
        """Start Windows communications AEC for open speakers, or return None for key-only."""
        if not windows_aec.available():
            return None
        session: windows_aec.WindowsAecSession | None = None
        try:
            _in_idx, input_dev = audio_io.resolve_device("input", str(cfg.get("inputDevice", "default")))
            _out_idx, output_dev = audio_io.resolve_device("output", str(cfg.get("outputDevice", "default")))
            session = windows_aec.WindowsAecSession(
                str(input_dev.get("name", "default")),
                str(output_dev.get("name", "default")),
                log=self._engine_log,
            )
            session.start()
            self.logger.info(
                "speakers echo cancellation active input=%s output=%s rate=%s",
                session.device,
                session.reference,
                session.rate,
            )
            return session
        except Exception as exc:
            if session is not None:
                session.close()
            self.logger.warning("speakers echo cancellation unavailable: %s", exc)
            return None

    # ---- logging / lifecycle -------------------------------------------------

    def _engine_log(self, message: str) -> None:
        self.logger.info(message)

    def touch(self) -> None:
        with self.state_lock:
            self.last_activity = time.monotonic()

    def _load_models(self) -> None:
        self.logger.info("stage=load_models start")
        try:
            self.stt.load()
            self.stt_error = None
            self.stt_ready.set()
        except Exception as exc:
            self.stt_error = str(exc)
            self.logger.error("STT load error: %s", exc)
        finally:
            self.stt_finished.set()
        try:
            self.tts.config = self._config_snapshot()
            self.tts.load()
            self.tts_error = None
            self.tts_ready.set()
        except Exception as exc:
            self.tts_error = str(exc)
            self.logger.error("TTS load error: %s", exc)
        finally:
            self.tts_finished.set()
        self.logger.info(
            "stage=models_ready stt=%s tts=%s stt_error=%s tts_error=%s",
            self.stt_ready.is_set(),
            self.tts_ready.is_set(),
            bool(self.stt_error),
            bool(self.tts_error),
        )

    def _idle_monitor(self) -> None:
        while not self._stop_event.wait(self._idle_interval):
            minutes = int(self._config_snapshot().get("idleExitMinutes") or 0)
            if minutes <= 0:
                continue
            with self.state_lock:
                if self.stopping:
                    return
                busy = self.listening or self.speaking or self._active_requests > 0
                expired = time.monotonic() - self.last_activity > minutes * 60
                if busy or not expired:
                    continue
                self.stopping = True
                server = self.server
            self.logger.info("idle exit after %s minutes; stopping daemon", minutes)
            if server is not None:
                threading.Thread(target=server.shutdown, daemon=True).start()
            return

    def close(self, timeout: float = 5.0) -> None:
        """Signal active audio work and wait briefly for requests to finish."""
        self._stop_event.set()
        with self._state_cond:
            self.stopping = True
            self._state_cond.notify_all()
        self.cancel_event.set()
        self.hush_event.set()
        self.wake_gate.cancel()
        self._last_spoken_text = None
        deadline = time.monotonic() + max(0.0, timeout)
        with self._state_cond:
            while self._active_requests > 0:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self._state_cond.wait(min(0.1, remaining))
        loader = self._loader
        if loader is not None and loader is not threading.current_thread() and loader.is_alive():
            loader.join(timeout=min(1.0, max(0.0, deadline - time.monotonic())))
        idle = self._idle
        if idle is not None and idle is not threading.current_thread() and idle.is_alive():
            idle.join(timeout=0.2)
        for engine in (self.stt, self.tts):
            close = getattr(engine, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:
                    pass

    def wait_stt(self, timeout: float = 180.0) -> None:
        if not self.stt_finished.wait(timeout):
            raise RuntimeError("speech recognition is still loading")
        if self.stt_error:
            raise RuntimeError(self.stt_error)
        if not self.stt_ready.is_set():
            raise RuntimeError("speech recognition is not ready")

    def wait_tts(self, timeout: float = 180.0) -> None:
        if not self.tts_finished.wait(timeout):
            raise RuntimeError("speech synthesis is still loading")
        if self.tts_error:
            raise RuntimeError(self.tts_error)
        if not self.tts_ready.is_set():
            raise RuntimeError("speech synthesis is not ready")

    # ---- ownership and service calls ----------------------------------------

    def coerce_owner(self, owner: Any) -> dict[str, Any]:
        if owner is None:
            return {"clientId": "internal", "generation": 1, "last_used": time.monotonic()}
        if not isinstance(owner, dict):
            raise ValueError("owner must be an object")
        client_id = owner.get("clientId")
        generation = owner.get("generation")
        if not isinstance(client_id, str) or not client_id.strip() or len(client_id) > 128:
            raise ValueError("clientId is required")
        if isinstance(generation, bool) or not isinstance(generation, int) or generation <= 0:
            raise ValueError("generation must be a positive integer")
        return {"clientId": client_id.strip(), "generation": generation, "last_used": time.monotonic()}

    def _claim_owner_locked(self, owner: dict[str, Any]) -> None:
        if owner["generation"] <= self._released.get(owner["clientId"], 0):
            raise ConflictError("this voice run was already released", code="released")
        now = time.monotonic()
        current = self.voice_owner
        if current and now - float(current.get("last_used", 0.0)) > OWNER_TTL_SECONDS:
            current = None
            self.voice_owner = None
        if current:
            if current["clientId"] == owner["clientId"] and current["generation"] == owner["generation"]:
                current["last_used"] = now
                return
            if (
                current["clientId"] == owner["clientId"]
                and owner["generation"] > current["generation"]
                and not self.listening
                and not self.speaking
            ):
                self.voice_owner = owner
                return
            raise ConflictError("another window is using voice", code="not_owner")
        self.voice_owner = owner

    def _owner_matches_locked(self, owner: dict[str, Any]) -> bool:
        current = self.voice_owner
        return bool(
            current and current["clientId"] == owner["clientId"] and current["generation"] == owner["generation"]
        )

    def _log_info(self) -> tuple[str, int]:
        path = ""
        for handler in self.logger.handlers:
            if hasattr(handler, "baseFilename"):
                path = str(handler.baseFilename)
                break
        if not path:
            path = str(log_path())
        try:
            size = Path(path).stat().st_size
        except OSError:
            size = 0
        return path, size

    def workstation_locked(self) -> bool:
        locked, error = session_lock.lock_state()
        if locked is None:
            if not self._lock_warning_logged:
                self.logger.warning("workstation lock query failed: %s", error)
                self._lock_warning_logged = True
            return False
        self._lock_warning_logged = False
        return locked

    def health(self) -> dict[str, Any]:
        with self.state_lock:
            listening, speaking = self.listening, self.speaking
            stopping = self.stopping
            active_owner = dict(self.voice_owner) if self.voice_owner else None
            owner_state = "listening" if listening else "speaking" if speaking else ("idle" if active_owner else "none")
            last_input = self.last_input_device
            last_input_host = self.last_input_host_api
            last_output = self.last_output_device
            last_output_fallback = self.last_output_fallback
            last_error = self.last_error
        log_file, log_bytes = self._log_info()
        cfg_snapshot = self._config_snapshot()
        try:
            stt_described = self.stt.describe()
        except Exception:
            stt_described = {}
        try:
            tts_described = self.tts.describe()
        except Exception:
            tts_described = {}
        stt_engine = str(stt_described.get("engine") or cfg_snapshot.get("sttEngine") or DEFAULT_STT)
        stt_language_id = str(stt_described.get("language_id") or "none")
        stt_model = stt_described.get("model")
        finished = self.stt_finished.is_set() and self.tts_finished.is_set()
        ready = (
            finished
            and self.stt_ready.is_set()
            and self.tts_ready.is_set()
            and not self.stt_error
            and not self.tts_error
        )
        return {
            "ok": True,
            "protocol": PROTOCOL_VERSION,
            "stopping": stopping,
            "ready": bool(ready),
            "finished": bool(finished),
            "stt_finished": self.stt_finished.is_set(),
            "tts_finished": self.tts_finished.is_set(),
            "stt_ready": self.stt_ready.is_set(),
            "tts_ready": self.tts_ready.is_set(),
            "stt_error": self.stt_error,
            "tts_error": self.tts_error,
            "stt_device": self.stt.device,
            "stt_compute": self.stt.compute_type,
            "stt_warning": self.stt.warning,
            "stt_model": stt_model,
            "stt_engine": stt_engine,
            "stt_language_id": stt_language_id,
            "stt_engines": list(installed_engines(cfg_snapshot)),
            "tts_engine": self.tts.engine,
            "tts_device": str(tts_described.get("device") or ""),
            "tts_warning": tts_described.get("warning") or None,
            "languages": normalize_languages(cfg_snapshot.get("languages")),
            "listening": listening,
            "speaking": speaking,
            "owner_state": owner_state,
            "active_owner": (
                {"clientId": active_owner["clientId"], "generation": active_owner["generation"]}
                if active_owner
                else None
            ),
            "last_input_device": last_input,
            "last_input_host_api": last_input_host,
            "last_output_device": last_output,
            "last_output_fallback": last_output_fallback,
            "workstation_locked": self.workstation_locked(),
            "last_error": last_error,
            "log_path": log_file,
            "log_bytes": log_bytes,
            "port": cfg_snapshot.get("port"),
            "pid": os.getpid(),
            "version": __version__,
            "uptime_s": int(time.time() - self.started_at),
        }

    @contextmanager
    def _active_operation(
        self,
        actor: dict[str, Any],
        *,
        flag: str,
        clear_event: threading.Event,
        speak_lock: bool,
        playback_ended: bool = False,
        prepare: Callable[[], Any] | None = None,
        check_before_lock: bool = True,
    ):
        def check_locked() -> None:
            if self.stopping:
                raise ServiceUnavailable("voice daemon is stopping")
            self._claim_owner_locked(actor)
            if self.listening or self.speaking:
                raise ConflictError("capture or playback is already active")

        if check_before_lock:
            with self.state_lock:
                check_locked()
        lock = self.speak_lock if speak_lock else nullcontext()
        with lock:
            with self.state_lock:
                if speak_lock:
                    check_locked()
                prepared = prepare() if prepare is not None else None
                skipped = prepare is not None and prepared is None
                if not skipped:
                    self._rescan_locked()
                    setattr(self, flag, True)
                    self._active_requests += 1
                    clear_event.clear()
            if skipped:
                yield None
                return
            try:
                yield prepared
            finally:
                with self._state_cond:
                    if playback_ended:
                        self._playback_ended_at = time.monotonic()
                    setattr(self, flag, False)
                    self._active_requests = max(0, self._active_requests - 1)
                    if self._owner_matches_locked(actor):
                        self.voice_owner["last_used"] = time.monotonic()
                    self._state_cond.notify_all()
                self.touch()

    def listen(
        self,
        owner: Any = None,
        wake_gate: bool = True,
        overrides: dict[str, Any] | None = None,
        start_timeout_ms: int | None = None,
    ) -> dict[str, Any]:
        actor = self.coerce_owner(owner)
        cfg = with_overrides(self._config_snapshot(), overrides)
        self.validate_config_languages(cfg)
        with self._active_operation(
            actor,
            flag="listening",
            clear_event=self.cancel_event,
            speak_lock=False,
        ):
            wake_enabled = wake_gate and cfg.get("wakeWordEnabled") is True
            if not wake_enabled:
                self.wake_gate.cancel()
            try:
                early = self._wait_for_listen_models(actor, cfg)
                if early is not None:
                    return early
                result, early = self._capture_listen(actor, cfg, wake_enabled, start_timeout_ms)
                if early is not None:
                    return early
                assert result is not None
                assert result.audio is not None
                armed = self._arm_wake_gate(cfg, result, wake_enabled)
                if armed is None:
                    return self._cancelled_result(actor)
                wake_phrase, speech_started_at, awaiting_command = armed
                started = time.time()
                outcome = self._transcribe_captured(cfg, result)
                if outcome is None:
                    self.wake_gate.cancel()
                    return self._cancelled_result(actor)
                raw_text, info = outcome.text, outcome.info()
                if self.cancel_event.is_set():
                    self.wake_gate.cancel()
                    return self._cancelled_result(actor)
                cleaned, dropped, detected_language = self._guard_captured_text(
                    cfg, result, speech_started_at, raw_text, info
                )
                cleaned, dropped, wake_result = self._interpret_wake_phrase(
                    wake_phrase,
                    awaiting_command,
                    cleaned,
                    dropped,
                    detected_language,
                    info,
                    result,
                )
                if wake_result is not None:
                    return wake_result
                return self._build_listen_result(started, cleaned, dropped, detected_language, info, result)
            except (ConflictError, ServiceUnavailable):
                raise
            except Exception as exc:
                return self._listen_failed(exc)

    def _listen_failed(self, exc: Exception) -> dict[str, Any]:
        self.wake_gate.cancel()
        with self.state_lock:
            self.last_error = str(exc)
        self.logger.error("listen error: %s", exc)
        result = {"text": "", "error": str(exc)}
        if isinstance(exc, InferenceWorkerError):
            result["fatal"] = True
        return result

    def _arm_wake_gate(
        self, cfg: dict[str, Any], result: CaptureResult, wake_enabled: bool
    ) -> tuple[str, float, bool] | None:
        wake_phrase = configured_wake_word(cfg) if wake_enabled else ""
        # When the captured speech began, taken from the moment capture ended.
        capture_ended = result.ended_at if result.ended_at is not None else time.monotonic()
        speech_started_at = capture_ended - result.duration_ms / 1000.0
        awaiting_command = bool(wake_phrase) and self.wake_gate.awaiting(speech_started_at)
        if wake_phrase and not awaiting_command:
            # The next utterance may start immediately after the wake phrase or while STT runs.
            self.wake_gate.start(cfg)
            if self.cancel_event.is_set():
                self.wake_gate.cancel()
                return None
        return wake_phrase, speech_started_at, awaiting_command

    def _transcribe_captured(self, cfg: dict[str, Any], result: CaptureResult) -> SttResult | None:
        executor = ThreadPoolExecutor(max_workers=1)
        abandoned = False
        try:
            future = executor.submit(
                self.stt.transcribe,
                result.audio,
                languages=spoken_languages(cfg),
            )
            if not _wait_or_cancel(future, self.cancel_event):
                abandoned = True
                return None
            if self.cancel_event.is_set():
                abandoned = True
                return None
            try:
                return future.result()
            except Exception:
                if self.cancel_event.is_set():
                    return None
                raise
        finally:
            executor.shutdown(wait=not abandoned, cancel_futures=True)

    def _guard_captured_text(
        self,
        cfg: dict[str, Any],
        result: CaptureResult,
        speech_started_at: float,
        raw_text: str,
        info: dict[str, Any],
    ) -> tuple[str, str | None, str]:
        detected_language = str(info.get("language") or "").lower()
        if detected_language:
            self.last_heard_language = detected_language
        cleaned, dropped = guard_transcript(
            raw_text,
            duration_ms=result.duration_ms,
            voiced_ms=result.voiced_ms,
            peak=result.peak,
            min_speech_ms=int(cfg.get("minVoiceMs", 160)),
        )
        if dropped is None:
            ended = self._playback_ended_at
            since_playback = None if ended is None else speech_started_at - ended
            if is_echo(cleaned, self._last_spoken_text, since_playback):
                cleaned, dropped = "", "echo"
        return cleaned, dropped, detected_language

    def _wait_for_listen_models(self, actor: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any] | None:
        # Wait for the recognizer in short steps, so another window can take voice while
        # models load. claim() sets cancel_event and waits only 3 seconds for this to end.
        while not self.stt_finished.is_set():
            if self.cancel_event.is_set():
                self.wake_gate.cancel()
                return self._cancelled_result(actor)
            self.stt_finished.wait(0.05)
        self.wait_stt()
        # On speakers, wait for the room to go quiet after playback. A cancel ends the wait.
        if self.effective_audio_setup(cfg) == "speakers":
            ended = self._playback_ended_at
            if ended is not None:
                remaining = min(SPEAKERS_SETTLE_SECONDS, ended + SPEAKERS_SETTLE_SECONDS - time.monotonic())
                if remaining > 0 and self.cancel_event.wait(remaining):
                    self.wake_gate.cancel()
                    return self._cancelled_result(actor)
        return None

    def _capture_listen(
        self,
        actor: dict[str, Any],
        cfg: dict[str, Any],
        wake_enabled: bool,
        start_timeout_ms: int | None,
    ) -> tuple[CaptureResult | None, dict[str, Any] | None]:
        result = self.wake_gate.take(self.cancel_event) if wake_enabled else None
        if result is None:
            if self.cancel_event.is_set():
                # Stopped while it waited for the precapture. Do not open the microphone again.
                self.wake_gate.cancel()
                return None, self._cancelled_result(actor)
            if start_timeout_ms is None:
                result = audio_io.record_utterance(cfg, self.cancel_event, self._engine_log)
            else:
                result = audio_io.record_utterance(
                    cfg, self.cancel_event, self._engine_log, start_timeout_s=start_timeout_ms / 1000.0
                )
        with self.state_lock:
            self.last_input_device = result.device
            self.last_input_host_api = result.host_api
        if result.cancelled:
            self.wake_gate.cancel()
            return None, self._cancelled_result(actor)
        if result.reason:
            if result.reason.startswith("device_error:"):
                with self.state_lock:
                    self.last_error = result.reason
            payload: dict[str, Any] = {
                "text": "",
                "reason": result.reason,
                "overflows": result.overflows,
                "input_device": result.device,
                "input_host_api": result.host_api,
            }
            if result.reason.startswith("device_error:"):
                payload["error"] = result.reason
            return None, payload
        return result, None

    def _interpret_wake_phrase(
        self,
        wake_phrase: str,
        awaiting_command: bool,
        cleaned: str,
        dropped: str | None,
        detected_language: str,
        info: dict[str, Any],
        result: CaptureResult,
    ) -> tuple[str, str | None, dict[str, Any] | None]:
        if wake_phrase:
            if not awaiting_command:
                woke_phrase, remainder = split_wake_word(cleaned, wake_phrase) if dropped is None else (False, "")
                if woke_phrase and remainder:
                    cleaned = remainder
                    dropped = None
                    self.wake_gate.cancel()
                elif not woke_phrase and dropped is None and match_stop_command(cleaned) == "explicit":
                    # An explicit stop ends voice mode without the wake phrase.
                    self.wake_gate.cancel()
                else:
                    if woke_phrase:
                        self.wake_gate.arm()
                    reason = "wake" if woke_phrase else (dropped or "wake_miss")
                    self.logger.info(
                        "listen wake result duration_ms=%s voiced_ms=%s peak=%.4f wake=%s language=%s",
                        result.duration_ms,
                        result.voiced_ms,
                        result.peak,
                        "heard" if woke_phrase else "miss",
                        detected_language or "unknown",
                    )
                    return (
                        cleaned,
                        dropped,
                        {
                            "text": "",
                            "dropped": reason,
                            "wake": woke_phrase,
                            "uncertain": False,
                            "duration_ms": result.duration_ms,
                            "voiced_ms": result.voiced_ms,
                            "peak": round(result.peak, 4),
                            "language": detected_language,
                            "detected_language": info.get("detected_language", ""),
                            "detected_probability": info.get("detected_probability", 0.0),
                            "overflows": result.overflows,
                            "input_device": result.device,
                            "input_host_api": result.host_api,
                        },
                    )
            if dropped is None:
                self.wake_gate.disarm()
            if awaiting_command:
                self.wake_gate.cancel()
        return cleaned, dropped, None

    def _build_listen_result(
        self,
        started: float,
        cleaned: str,
        dropped: str | None,
        detected_language: str,
        info: dict[str, Any],
        result: CaptureResult,
    ) -> dict[str, Any]:
        stop_command = match_stop_command(cleaned)
        lowest = info.get("min_word_probability")
        capabilities = getattr(self.stt, "capabilities", None)
        caps = capabilities() if callable(capabilities) else None
        uncertain = bool(cleaned) and not stop_command and is_uncertain_result(caps, detected_language, lowest)
        transcribe_ms = int(round((time.time() - started) * 1000))
        with self.state_lock:
            self.last_error = None
        self.logger.info(
            "listen result duration_ms=%s voiced_ms=%s peak=%.4f chars=%s dropped=%s command=%s "
            "min_word=%s uncertain=%s transcribe_ms=%s",
            result.duration_ms,
            result.voiced_ms,
            result.peak,
            len(cleaned),
            dropped or "none",
            stop_command or "none",
            "none" if lowest is None else lowest,
            uncertain,
            transcribe_ms,
        )
        return {
            "text": cleaned,
            "dropped": dropped,
            "command": "stop" if stop_command else "",
            "command_explicit": stop_command == "explicit",
            "uncertain": uncertain,
            "duration_ms": result.duration_ms,
            "voiced_ms": result.voiced_ms,
            "peak": round(result.peak, 4),
            "transcribe_ms": transcribe_ms,
            "language": detected_language,
            "detected_language": info.get("detected_language", ""),
            "detected_probability": info.get("detected_probability", 0.0),
            "overflows": result.overflows,
            "input_device": result.device,
            "input_host_api": result.host_api,
        }

    def _cancelled_result(self, actor: dict[str, Any]) -> dict[str, Any]:
        with self.state_lock:
            moved = self.voice_owner is not None and not self._owner_matches_locked(actor)
        result: dict[str, Any] = {"cancelled": True, "text": ""}
        if moved:
            result["taken_over"] = True
        return result

    def claim(self, owner: Any = None) -> dict[str, Any]:
        """Give voice to the newest window and stop what the previous one was doing."""
        actor = self.coerce_owner(owner)
        deadline = time.monotonic() + CLAIM_TIMEOUT_SECONDS
        with self._state_cond:
            if self.stopping:
                raise ServiceUnavailable("voice daemon is stopping")
            previous = self.voice_owner
            self._released.pop(actor["clientId"], None)
            self.voice_owner = actor
            self._last_spoken_text = None
            self.wake_gate.disarm()
            if self.listening or self.speaking:
                self.cancel_event.set()
                self.hush_event.set()
            self.wake_gate.cancel()
            while self.listening or self.speaking:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise ConflictError("the previous voice operation did not stop")
                self._state_cond.wait(remaining)
        return {"claimed": True, "took_over": bool(previous and previous["clientId"] != actor["clientId"])}

    def hush(self, owner: Any = None) -> dict[str, Any]:
        actor = self.coerce_owner(owner)
        with self.state_lock:
            if not self._owner_matches_locked(actor):
                return {"hushed": False, "ignored": True}
            self.hush_event.set()
            self.voice_owner["last_used"] = time.monotonic()
            return {"hushed": True}

    def release(self, owner: Any = None) -> dict[str, Any]:
        actor = self.coerce_owner(owner)
        with self.state_lock:
            # The matching listen or speak request may still be on its way. Remember the stop even
            # when this run is not the owner: a restarted daemon has no owner before that request.
            released = self._released.pop(actor["clientId"], 0)
            self._released[actor["clientId"]] = max(released, actor["generation"])
            while len(self._released) > 64:
                self._released.pop(next(iter(self._released)))
            if not self._owner_matches_locked(actor):
                return {"released": False, "ignored": True}
            # Releasing stops the owner's work, so one request ends a voice run.
            self.cancel_event.set()
            self.hush_event.set()
            self.wake_gate.cancel()
            self.voice_owner = None
            self._last_spoken_text = None
            self.wake_gate.disarm()
            return {"released": True}

    def beep(self, owner: Any = None) -> dict[str, Any]:
        actor = self.coerce_owner(owner)
        with self.state_lock:
            if self.stopping:
                raise ServiceUnavailable("voice daemon is stopping")
            self._claim_owner_locked(actor)
            if self.listening or self.speaking:
                raise ConflictError("capture or playback is already active")
        # The activation beep is the ready cue. Never sound it while an STT or TTS model is still loading.
        self.wait_stt()
        self.wait_tts()

        def start_config() -> dict[str, Any] | None:
            cfg = self._config_snapshot()
            return cfg if cfg.get("beepOnStart") is True else None

        with self._active_operation(
            actor,
            flag="speaking",
            clear_event=self.hush_event,
            speak_lock=True,
            playback_ended=True,
            prepare=start_config,
            check_before_lock=False,
        ) as cfg:
            if cfg is None:
                return {"played": False, "skipped": True}
            started = time.time()
            try:
                played = audio_io.play_audio(
                    audio_io.beep_samples(), audio_io.BEEP_RATE, cfg, self.hush_event, self._engine_log
                )
            except Exception as exc:
                self.logger.warning("beep error: %s", exc)
                return {"played": False, "error": str(exc)}
            output_device = str(played.get("device") or "")
            output_fallback = bool(played.get("fallback"))
            output_warning = played.get("warning")
            with self.state_lock:
                self.last_output_device = output_device
                self.last_output_fallback = output_fallback
            payload: dict[str, Any] = {
                "played": True,
                "beep_ms": int(round((time.time() - started) * 1000)),
                "output_device": output_device,
                "output_fallback": output_fallback,
            }
            if output_warning:
                payload["output_warning"] = str(output_warning)
            return payload

    def speak(
        self,
        text: str,
        language: str | None = None,
        owner: Any = None,
        watch_stop: bool = False,
        overrides: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        actor = self.coerce_owner(owner)
        self.validate_config_languages(with_overrides(self._config_snapshot(), overrides))
        with self._active_operation(
            actor,
            flag="speaking",
            clear_event=self.hush_event,
            speak_lock=True,
        ):
            self.wait_tts()
            cfg = with_overrides(self._config_snapshot(), overrides)
            self.validate_config_languages(cfg)
            requested = watch_stop and cfg.get("stopWhileSpeaking") is True and self.stt_ready.is_set()
            speakers = self.effective_audio_setup(cfg) == "speakers"
            session: windows_aec.WindowsAecSession | None = None
            watch_stream = None
            if requested and speakers:
                session = self._start_windows_aec(cfg)
                watch = session is not None
                watch_stream = session
            else:
                watch = requested
            try:
                watch_cancel = threading.Event()
                with self._stop_watch(cfg, watch, watch_stream, watch_cancel) as command:
                    payload = self._speak_under_locks(text, language, cfg, actor, watch_cancel)
            finally:
                if session is not None:
                    session.close()
            return {**payload, **command}

    @contextmanager
    def _stop_watch(
        self,
        cfg: dict[str, Any],
        enabled: bool,
        external_stream: Any | None = None,
        done_event: threading.Event | None = None,
    ):
        """Hear a stop command while an answer plays. Yields the result fields it fills in."""
        command: dict[str, Any] = {}
        if not enabled:
            yield command
            return
        done = done_event or threading.Event()
        capture_closed = threading.Event()
        abandoned = threading.Event()
        result_lock = threading.Lock()
        watcher = threading.Thread(
            target=self._watch_for_stop,
            args=(cfg, done, command, external_stream, capture_closed, abandoned, result_lock),
            name="voice-stop-watch",
            daemon=True,
        )
        watcher.start()
        try:
            yield command
        finally:
            # The microphone must be closed before the next listen or device rescan.
            done.set()
            if not capture_closed.wait(timeout=0.25):
                if external_stream is not None:
                    close = getattr(external_stream, "close", None)
                    if callable(close):
                        try:
                            close()
                        except Exception as exc:
                            self.logger.warning("stop watch stream close failed: %s", exc)
                capture_closed.wait(timeout=STOP_WATCH_CLOSE_SECONDS - 0.25)
            if not capture_closed.is_set():
                message = "stop watcher did not exit after cancellation; restart the daemon"
                with self.state_lock:
                    self.stopping = True
                    self.last_error = message
                self.logger.error(message)
                raise RuntimeError(message)
            watcher.join(timeout=STOP_WATCH_TRANSCRIBE_SECONDS)
            if watcher.is_alive():
                with result_lock:
                    abandoned.set()
                self.logger.warning("stop watcher still transcribing after playback ended; result abandoned")

    def _watch_for_stop(
        self,
        cfg: dict[str, Any],
        done: threading.Event,
        command: dict[str, Any],
        external_stream: Any | None = None,
        capture_closed: threading.Event | None = None,
        abandoned: threading.Event | None = None,
        result_lock: threading.Lock | None = None,
    ) -> None:
        capture = {**cfg, **STOP_WATCH_CAPTURE}
        if capture_closed is None:
            capture_closed = threading.Event()
        if abandoned is None:
            abandoned = threading.Event()
        if result_lock is None:
            result_lock = threading.Lock()
        try:
            while not done.is_set():
                capture_closed.clear()
                try:
                    result = audio_io.record_utterance(capture, done, self._engine_log, external_stream=external_stream)
                finally:
                    capture_closed.set()
                if result.reason == "no_speech_timeout":
                    continue
                if result.cancelled:
                    return
                if result.reason or result.audio is None:
                    self.logger.warning("stop watch ended: %s", result.reason or "no audio")
                    return
                outcome = self.stt.transcribe(
                    result.audio,
                    languages=spoken_languages(cfg),
                )
                raw_text, info = outcome.text, outcome.info()
                cleaned, _dropped = guard_transcript(
                    raw_text,
                    duration_ms=result.duration_ms,
                    voiced_ms=result.voiced_ms,
                    peak=result.peak,
                    min_speech_ms=int(cfg.get("minVoiceMs", 160)),
                )
                kind = match_stop_command(cleaned, speaking=True)
                self.logger.info("stop watch voiced_ms=%s command=%s", result.voiced_ms, kind or "none")
                with result_lock:
                    if abandoned.is_set():
                        return
                    if kind:
                        if not done.is_set():
                            self.hush_event.set()
                        command["command"] = "stop"
                        command["command_explicit"] = kind == "explicit"
                        command["command_language"] = str(info.get("language") or "").lower()
                        return
        except Exception as exc:
            # The answer keeps playing. The key and the pill still stop it.
            self.logger.warning("stop watch failed: %s", exc)
        finally:
            capture_closed.set()

    def _speak_under_locks(
        self,
        text: str,
        language: str | None,
        cfg: dict[str, Any],
        actor: dict[str, Any],
        watch_cancel: threading.Event | None = None,
    ) -> dict[str, Any]:
        tts = self.tts
        plan = self._speech_plan(text, language, cfg)
        started = time.time()
        used_languages: list[str] = [plan.answer_language]
        playback = self._play_speech_chunks(plan.chunks, cfg, tts, plan.answer_language, watch_cancel)
        with self.state_lock:
            self.last_error = playback.error
            if playback.spoken_chunks > 0 and self._owner_matches_locked(actor):
                self._last_spoken_text = plan.cleaned
        speak_ms = int(round((time.time() - started) * 1000))
        interrupted = self.hush_event.is_set()
        self.logger.info(
            "speak result engine=%s languages=%s chunks=%s/%s chars=%s truncated=%s interrupted=%s "
            "speak_ms=%s output_device=%s output_fallback=%s error=%s",
            tts.engine,
            ",".join(used_languages) or "none",
            playback.spoken_chunks,
            len(plan.chunks),
            len(plan.cleaned),
            plan.truncated,
            interrupted,
            speak_ms,
            playback.output_device or "none",
            playback.output_fallback,
            bool(playback.error),
        )
        return _speak_payload(
            text,
            plan,
            playback,
            engine=tts.engine,
            interrupted=interrupted,
            speak_ms=speak_ms,
        )

    def _speech_plan(self, text: str, language: str | None, cfg: dict[str, Any]) -> SpeechPlan:
        languages = normalize_languages(cfg.get("languages"))
        forced_language = language_code(language)
        hint_language = self.last_heard_language
        cleaned, truncated, answer_language = prepare_speech(
            text or "",
            int(cfg.get("maxSpeakChars", 1200)),
            language=forced_language or None,
            languages=languages,
            hint=hint_language,
        )
        chunks = split_speech(cleaned)
        if not chunks:
            cleaned, truncated, answer_language = prepare_speech(
                "",
                int(cfg.get("maxSpeakChars", 1200)),
                language=forced_language or hint_language or None,
                languages=languages,
                hint=hint_language,
            )
            chunks = split_speech(cleaned)
        return SpeechPlan(chunks, cleaned, truncated, answer_language, forced_language, hint_language)

    def _play_speech_chunks(
        self,
        chunks: list[str],
        cfg: dict[str, Any],
        tts: Any,
        answer_language: str,
        watch_cancel: threading.Event | None,
    ) -> SpeechPlayback:
        spoken_chunks = 0
        error: str | None = None
        fatal = False
        output_device = ""
        output_fallback = False
        output_warning: str | None = None

        def synthesize(chunk: str) -> tuple[Any, int]:
            key = tts.voice_config_keys().get(answer_language)
            return tts.synthesize(
                chunk,
                language=answer_language,
                voice=cfg.get(key) if key else None,
                speed=cfg["speed"],
            )

        # One worker and one chunk ahead: the next sentence is made while the
        # current one plays. Two syntheses never run at once.
        pool = ThreadPoolExecutor(max_workers=1)
        pending: Any = None
        abandoned = False
        try:
            if chunks and not self.hush_event.is_set():
                pending = pool.submit(synthesize, chunks[0])
            for index, _chunk in enumerate(chunks):
                if self.hush_event.is_set():
                    abandoned = True
                    break
                current, pending = pending, None
                if not _wait_or_cancel(current, self.hush_event):
                    abandoned = True
                    break
                if self.hush_event.is_set():
                    abandoned = True
                    break
                samples, sr = current.result()
                if self.hush_event.is_set():
                    abandoned = True
                    break
                if index + 1 < len(chunks):
                    pending = pool.submit(synthesize, chunks[index + 1])
                output_device, output_fallback, output_warning = self._play_chunk_audio(
                    samples, sr, cfg, watch_cancel, output_device, output_fallback, output_warning
                )
                spoken_chunks += 1
        except Exception as exc:
            abandoned = True
            error = str(exc)
            fatal = isinstance(exc, InferenceWorkerError)
            self.logger.error("speak error: %s", exc)
        finally:
            # Drop any pending chunk. Wait for the worker only when nothing was abandoned.
            pool.shutdown(wait=not abandoned, cancel_futures=True)
            with self.state_lock:
                self._playback_ended_at = time.monotonic()
        return SpeechPlayback(spoken_chunks, error, fatal, output_device, output_fallback, output_warning)

    def _play_chunk_audio(
        self,
        samples: Any,
        sr: int,
        cfg: dict[str, Any],
        watch_cancel: threading.Event | None,
        output_device: str,
        output_fallback: bool,
        output_warning: str | None,
    ) -> tuple[str, bool, str | None]:
        played = audio_io.play_audio(
            samples,
            sr,
            cfg,
            self.hush_event,
            self._engine_log,
            on_fallback=watch_cancel.set if watch_cancel is not None else None,
        )
        if isinstance(played, dict):
            output_device = str(played.get("device") or "")
            output_fallback = output_fallback or bool(played.get("fallback"))
            if played.get("warning"):
                output_warning = str(played["warning"])
            with self.state_lock:
                self.last_output_device = output_device
                self.last_output_fallback = output_fallback
        return output_device, output_fallback, output_warning

    def match(self, payload: dict[str, Any]) -> dict[str, Any]:
        mode = str(payload.get("mode") or "option").lower()
        transcript = payload.get("transcript")
        if not isinstance(transcript, str):
            raise ValueError("transcript must be a string")
        if mode == "confirm":
            return {"mode": "confirm", "answer": match_confirmation(transcript)}
        options = payload.get("options") or []
        if not isinstance(options, list):
            raise ValueError("options must be a list")
        if mode == "exact":
            return {"mode": "exact", "matched": match_exact(transcript, options)}
        matched = match_option(transcript, options)
        return {"mode": "option", "matched": matched}

    def voices(self) -> dict[str, Any]:
        self.wait_tts()
        tts = self.tts
        return {
            "engine": tts.engine,
            "voicesByLanguage": tts.voices_by_language(),
            "configKeysByLanguage": tts.voice_config_keys(),
            "defaults": tts.defaults(),
            "languages": tts.languages(),
        }

    def engines(self) -> dict[str, Any]:
        """Return the static engine catalogue without waiting for any model."""
        cfg = self._config_snapshot()
        installed_stt = set(installed_engines(cfg))
        installed_tts = set(installed_tts_engines(cfg))

        def option(component: str, info: Any, installed: bool) -> dict[str, Any]:
            return {
                "id": info.id,
                "label": info.label,
                "licence": info.licence,
                "installed": installed,
                "languages": list(info.languages),
                "ask": dict(info.ask),
                "help": dict(info.help),
                "recap": dict(info.recap),
                "option": dict(info.option),
                "aliases": {key: list(value) for key, value in info.aliases.items()},
            }

        stt_engines = [option("stt", info, info.id in installed_stt) for info in STT_ENGINES.values()]
        tts_engines = [option("tts", info, info.id in installed_tts) for info in TTS_ENGINES.values()]
        settings: list[dict[str, Any]] = []
        for component, infos in (("stt", STT_ENGINES), ("tts", TTS_ENGINES)):
            for info in infos.values():
                voice_languages = {config_key: language for language, config_key in info.voice_keys.items()}
                for spec in info.settings:
                    choices = [
                        {
                            "value": choice,
                            "label": dict(spec.choice_labels.get(choice) or {"fr": choice, "en": choice}),
                        }
                        for choice in spec.choices
                    ]
                    settings.append(
                        {
                            "key": spec.key,
                            "component": component,
                            "engine": info.id,
                            "default": spec.default,
                            "startupOnly": bool(spec.startup_only),
                            "language": voice_languages.get(spec.key),
                            "choices": choices,
                            "label": dict(spec.label),
                            "hint": dict(spec.hint),
                        }
                    )
        active_stt = str(cfg.get("sttEngine") or DEFAULT_STT)
        active_tts = str(cfg.get("ttsEngine") or DEFAULT_TTS)
        try:
            file_cfg = load_config()
        except (OSError, ValueError):
            file_cfg = cfg
        return {
            "stt": {
                "active": active_stt,
                "configured": str(file_cfg.get("sttEngine") or active_stt),
                "engines": stt_engines,
            },
            "tts": {
                "active": active_tts,
                "configured": str(file_cfg.get("ttsEngine") or active_tts),
                "engines": tts_engines,
            },
            "settings": settings,
        }

    def _rescan_locked(self) -> None:
        """Refresh the device list when no stream is open. Caller holds state_lock."""
        if self.listening or self.speaking or self.wake_gate.is_open:
            return
        try:
            audio_io.rescan_devices()
        except Exception as exc:
            self.logger.warning("device rescan failed: %s", exc)

    def devices(self) -> dict[str, Any]:
        # One lock for both steps. A rescan restarts PortAudio under a concurrent query.
        with self.state_lock:
            self._rescan_locked()
            devices = audio_io.list_devices()
        devices["effectiveSetup"] = self.effective_audio_setup()
        return devices

    def apply_live_config(self) -> None:
        snapshot = self._config_snapshot()
        self.tts.reconfigure(snapshot)
        self.stt.reconfigure(snapshot)

    def validate_config_languages(self, cfg: dict[str, Any]) -> None:
        self.stt.validate_languages(spoken_languages(cfg))

    def get_config(self) -> dict[str, Any]:
        with self.settings_lock:
            return deepcopy(self.config)

    def persist_startup_config(self, patch: dict[str, Any]) -> dict[str, Any]:
        """Persist startup-only settings for the next daemon start without applying them live."""
        return self._config_store.persist_startup_config(patch)

    def apply_config_transaction(self, live_patch: Any, startup_patch: Any) -> dict[str, Any]:
        """Validate and persist one approved setup patch, then apply only its live values."""
        return self._config_store.apply_config_transaction(live_patch, startup_patch)

    def update_config(self, patch: dict[str, Any]) -> dict[str, Any]:
        return self._config_store.update_config(patch)
