"""Killable child-process runtimes with live config, snapshots, and correct error types."""

from __future__ import annotations

import multiprocessing
import os
import threading
import time
from typing import Any, Callable

import numpy as np

from .catalog import DEFAULT_STT, DEFAULT_TTS, STT_ENGINES, language_problem
from .errors import InferenceOperationError, InferenceWorkerError, WorkerTimeoutError
from .languages import normalize_languages
from .stt import SttResult
from .stt.types import SttCapabilities
from .tts import (
    default_voice_for,
    defaults_for,
    engine_info,
    voice_config_keys_for,
    voices_by_language_data,
)

__all__ = [
    "ChildInference",
    "InferenceOperationError",
    "InferenceWorkerError",
    "IsolatedRuntime",
    "IsolatedSttRuntime",
    "IsolatedTtsEngine",
    "WorkerTimeoutError",
]


def _runtime_child(conn: Any, factory: str, methods: tuple[str, ...], config: dict[str, Any]) -> None:
    import importlib

    def log_line(line: str) -> None:
        try:
            conn.send(("log", str(line)))
        except Exception:
            pass

    def snapshot(runtime: Any) -> dict[str, Any]:
        try:
            return dict(runtime.describe())
        except Exception:
            return {}

    try:
        module_name, _, attr_name = factory.partition(":")
        runtime_cls = getattr(importlib.import_module(module_name), attr_name)
        runtime = runtime_cls(config, log_line)
    except Exception as exc:
        try:
            conn.send(("err", str(exc)))
        except Exception:
            pass
        return

    while True:
        try:
            command, payload = conn.recv()
        except EOFError:
            return
        except Exception:
            return
        if command == "shutdown":
            close = getattr(runtime, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:
                    pass
            try:
                conn.send(("ok", None, snapshot(runtime)))
            except Exception:
                pass
            return
        try:
            if command == "load":
                runtime.load()
                conn.send(("ok", None, snapshot(runtime)))
            elif command == "reconfigure":
                runtime.reconfigure(dict(payload or {}))
                conn.send(("ok", None, snapshot(runtime)))
            elif command == "call":
                method_name, kwargs = payload
                if method_name not in methods:
                    conn.send(("err", f"unknown worker method: {method_name}"))
                    continue
                value = getattr(runtime, method_name)(**(kwargs or {}))
                conn.send(("ok", value, snapshot(runtime)))
            else:
                conn.send(("err", f"unknown worker command: {command}"))
        except Exception as exc:
            try:
                conn.send(("err", str(exc)))
            except Exception:
                return


class ChildInference:
    """One child process with request/response IPC, a hard deadline, and kill recovery."""

    def __init__(
        self,
        factory: str,
        methods: tuple[str, ...],
        config: dict[str, Any],
        log: Callable[[str], None] | None = None,
        timeout: float = 60.0,
        load_timeout: float = 240.0,
    ):
        self._factory = factory
        self._methods = tuple(methods)
        self._config = dict(config)
        self._log = log
        self._timeout = timeout
        self._load_timeout = load_timeout
        self._ctx = multiprocessing.get_context("spawn")
        self._parent: Any = None
        self._process: Any = None
        self.pid: int | None = None
        self._request_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._config_lock = threading.Lock()
        self._snapshot_lock = threading.Lock()
        self._closed = threading.Event()
        self._config_version = 0
        self._applied_version = 0
        self._snapshot: dict[str, Any] | None = None

    def snapshot(self) -> dict[str, Any] | None:
        with self._snapshot_lock:
            return dict(self._snapshot) if self._snapshot is not None else None

    def set_config(self, config: dict[str, Any]) -> None:
        with self._config_lock:
            updated = dict(config)
            if updated != self._config:
                self._config = updated
                self._config_version += 1

    def _start_config(self) -> tuple[dict[str, Any], int]:
        with self._config_lock:
            return dict(self._config), self._config_version

    def _kill(self) -> None:
        with self._state_lock:
            process = self._process
            parent = self._parent
            self._parent = None
            self._process = None
            self.pid = None
        if process is not None and process.is_alive():
            process.terminate()
            process.join(timeout=3.0)
            if process.is_alive():
                process.kill()
                process.join(timeout=2.0)
        if parent is not None:
            try:
                parent.close()
            except Exception:
                pass

    def _start(self, *, during_request: bool) -> None:
        if self._closed.is_set():
            raise InferenceWorkerError("inference worker is closed")
        process = self._process
        if process is not None and process.is_alive():
            return
        self._kill()
        if self._closed.is_set():
            raise InferenceWorkerError("inference worker is closed")
        config, version = self._start_config()
        parent, child = self._ctx.Pipe()
        process = self._ctx.Process(
            target=_runtime_child,
            args=(child, self._factory, self._methods, config),
            daemon=True,
        )
        process.start()
        child.close()
        with self._state_lock:
            if self._closed.is_set():
                closed = True
            else:
                closed = False
                self._parent, self._process = parent, process
                self.pid = process.pid
        if closed:
            try:
                process.terminate()
                process.join(timeout=2.0)
            except Exception:
                pass
            try:
                parent.close()
            except Exception:
                pass
            raise InferenceWorkerError("inference worker is closed")
        try:
            self._request("load", None, self._load_timeout)
        except InferenceOperationError as exc:
            self._kill()
            if during_request:
                raise InferenceWorkerError(f"inference worker failed to load: {exc}") from exc
            raise
        except Exception:
            self._kill()
            raise
        with self._config_lock:
            self._applied_version = max(self._applied_version, version)

    def _send_reconfigure(self) -> None:
        with self._config_lock:
            if self._applied_version == self._config_version:
                return
            config = dict(self._config)
            version = self._config_version
        self._request("reconfigure", config, self._load_timeout)
        with self._config_lock:
            self._applied_version = max(self._applied_version, version)

    def _request(self, command: str, payload: Any, timeout: float) -> Any:
        if self._closed.is_set():
            raise InferenceWorkerError("inference worker is closed")
        with self._state_lock:
            parent = self._parent
            process = self._process
        if parent is None or process is None or not process.is_alive():
            raise InferenceWorkerError("inference worker is not running")
        deadline = time.monotonic() + timeout
        try:
            parent.send((command, payload))
            while True:
                if self._closed.is_set():
                    raise InferenceWorkerError("inference worker is closed")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self._kill()
                    raise WorkerTimeoutError(f"inference worker timed out after {int(timeout)} s on {command}")
                if not parent.poll(remaining):
                    continue
                message = parent.recv()
                if self._closed.is_set():
                    raise InferenceWorkerError("inference worker is closed")
                if not isinstance(message, tuple) or len(message) < 2:
                    self._kill()
                    raise InferenceWorkerError("invalid reply from inference worker")
                kind = message[0]
                if kind == "log":
                    if self._log is not None:
                        try:
                            self._log(str(message[1]))
                        except Exception:
                            pass
                    continue
                if kind == "ok":
                    if len(message) > 2 and isinstance(message[2], dict):
                        with self._snapshot_lock:
                            self._snapshot = dict(message[2])
                    return message[1]
                if kind == "err":
                    text = str(message[1])
                    if command == "load":
                        self._kill()
                    raise InferenceOperationError(text)
                self._kill()
                raise InferenceWorkerError(f"invalid reply from inference worker: {kind}")
        except (EOFError, OSError) as exc:
            self._kill()
            if self._closed.is_set():
                raise InferenceWorkerError("inference worker is closed") from exc
            raise InferenceWorkerError(f"inference worker exited during {command}") from exc

    def load(self) -> None:
        if self._closed.is_set():
            raise InferenceWorkerError("inference worker is closed")
        with self._request_lock:
            if self._closed.is_set():
                raise InferenceWorkerError("inference worker is closed")
            self._start(during_request=False)

    def call(self, method: str, kwargs: dict[str, Any] | None = None, timeout: float | None = None) -> Any:
        if self._closed.is_set():
            raise InferenceWorkerError("inference worker is closed")
        with self._request_lock:
            if self._closed.is_set():
                raise InferenceWorkerError("inference worker is closed")
            self._start(during_request=True)
            self._send_reconfigure()
            return self._request(
                "call",
                (method, dict(kwargs or {})),
                self._timeout if timeout is None else timeout,
            )

    def close(self) -> None:
        self._closed.set()
        self._kill()


def _timeout(default: float) -> float:
    try:
        return max(0.05, float(os.environ.get("OPENCODE_VOICE_INFERENCE_TIMEOUT_S", default)))
    except ValueError:
        return default


class IsolatedRuntime:
    """Runtime metadata from the last child snapshot, calls in a killable child process."""

    FACTORY = ""
    METHODS: tuple[str, ...] = ()
    TIMEOUT = 60.0
    ENGINE_KEY = ""
    ENGINE_DEFAULT = ""

    def __init__(
        self,
        factory: str,
        methods: tuple[str, ...],
        config: dict[str, Any],
        log: Callable[[str], None] | None = None,
        timeout: float = 60.0,
        load_timeout: float = 240.0,
    ):
        self._config = dict(config)
        self._log = log
        self._worker = ChildInference(
            factory,
            methods,
            self._config,
            log,
            timeout=timeout,
            load_timeout=load_timeout,
        )

    @property
    def config(self) -> dict[str, Any]:
        return dict(self._config)

    @config.setter
    def config(self, value: dict[str, Any]) -> None:
        self.reconfigure(value)

    def reconfigure(self, value: dict[str, Any]) -> None:
        self._config = dict(value)
        self._worker.set_config(self._config)

    def load(self) -> None:
        self._worker.load()

    def close(self) -> None:
        self._worker.close()

    def _snapshot(self) -> dict[str, Any]:
        return self._worker.snapshot() or {}

    @property
    def engine(self) -> str:
        snap = self._snapshot()
        if snap.get("engine"):
            return str(snap["engine"])
        return str(self._config.get(self.ENGINE_KEY) or self.ENGINE_DEFAULT)

    @property
    def engine_name(self) -> str:
        return self.engine

    @property
    def device(self) -> str:
        snap = self._snapshot()
        return str(snap.get("device") or "")

    @property
    def compute_type(self) -> str:
        snap = self._snapshot()
        return str(snap.get("compute") or "")

    @property
    def warning(self) -> str | None:
        snap = self._snapshot()
        warning = snap.get("warning")
        return None if warning is None else str(warning)

    def describe(self) -> dict[str, Any]:
        snap = self._snapshot()
        if snap:
            return dict(snap)
        return {
            "engine": self.engine,
            "device": self.device,
            "compute": self.compute_type,
            "warning": self.warning,
        }


class IsolatedTtsEngine(IsolatedRuntime):
    """TTS runtime metadata with synthesis in a killable child process."""

    FACTORY = "daemon.tts:TtsRuntime"
    METHODS = ("synthesize",)
    TIMEOUT = 60.0
    ENGINE_KEY = "ttsEngine"
    ENGINE_DEFAULT = DEFAULT_TTS

    def __init__(self, config: dict[str, Any], log: Callable[[str], None]):
        super().__init__(
            self.FACTORY,
            self.METHODS,
            config,
            log,
            timeout=_timeout(self.TIMEOUT),
        )

    def synthesize(self, text: str, language=None, voice=None, speed=None):
        value = self._worker.call(
            "synthesize",
            {"text": text, "language": language, "voice": voice, "speed": speed},
            _timeout(self.TIMEOUT),
        )
        samples, rate = value
        return np.asarray(samples, dtype=np.float32), int(rate)

    def languages(self) -> list[str]:
        return normalize_languages(self._config.get("languages"))

    def voices_by_language(self):
        return voices_by_language_data(engine_info(self._config), self.languages())

    def voice_config_keys(self):
        return voice_config_keys_for(engine_info(self._config))

    def defaults(self):
        return defaults_for(engine_info(self._config), self._config, self.languages())

    def default_voice(self, language=None):
        return default_voice_for(engine_info(self._config), self._config, self.languages(), language)


class IsolatedSttRuntime(IsolatedRuntime):
    """STT runtime metadata with recognition in a killable child process."""

    FACTORY = "daemon.stt:SttRuntime"
    METHODS = ("transcribe",)
    TIMEOUT = 120.0
    ENGINE_KEY = "sttEngine"
    ENGINE_DEFAULT = DEFAULT_STT

    def __init__(self, config: dict[str, Any], log: Callable[[str], None]):
        super().__init__(
            self.FACTORY,
            self.METHODS,
            config,
            log,
            timeout=_timeout(self.TIMEOUT),
        )

    def transcribe(self, audio: np.ndarray, languages=None, language=None) -> SttResult:
        return self._worker.call(
            "transcribe",
            {"audio": np.asarray(audio, dtype=np.float32), "languages": languages, "language": language},
            _timeout(self.TIMEOUT),
        )

    def validate_languages(self, languages) -> None:
        normalized = normalize_languages(languages)
        info = STT_ENGINES.get(self.engine_name)
        if info is not None:
            problem = language_problem(info, normalized)
            if problem:
                raise ValueError(problem)

    def capabilities(self) -> SttCapabilities:
        snap = self._snapshot()
        if not snap:
            return SttCapabilities(
                has_language_id=False,
                has_word_confidence=False,
                needs_gpu=False,
                supported_devices=(),
                requires_readback=True,
            )
        has_language_id = snap.get("has_language_id")
        has_word_confidence = snap.get("has_word_confidence")
        needs_gpu = snap.get("needs_gpu")
        supported_devices = snap.get("supported_devices")
        requires_readback = snap.get("requires_readback")
        threshold = snap.get("confidence_threshold")
        thresholds = snap.get("confidence_thresholds")
        return SttCapabilities(
            has_language_id=has_language_id if isinstance(has_language_id, bool) else False,
            has_word_confidence=has_word_confidence if isinstance(has_word_confidence, bool) else False,
            needs_gpu=needs_gpu if isinstance(needs_gpu, bool) else False,
            supported_devices=tuple(str(item) for item in supported_devices)
            if isinstance(supported_devices, (list, tuple))
            else (),
            requires_readback=requires_readback if isinstance(requires_readback, bool) else True,
            confidence_threshold=float(threshold)
            if isinstance(threshold, (int, float)) and not isinstance(threshold, bool)
            else None,
            confidence_thresholds=dict(thresholds) if isinstance(thresholds, dict) else None,
        )
