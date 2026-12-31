"""Phonon-2.5 CPU recognizer. The PyTorch and fermion stack runs in a sidecar process."""

from __future__ import annotations

import importlib.util
import json
import math
import os
import queue
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Sequence

import numpy as np

from ..errors import InferenceOperationError, InferenceWorkerError, WorkerTimeoutError
from ..languages import spoken_languages
from .language import normalize_languages
from .phonon_protocol import (
    MAX_AUDIO_PAYLOAD_BYTES,
    MAX_REQUEST_HEADER_BYTES,
    MAX_RESPONSE_HEADER_BYTES,
    _read_exact,
)
from .tinylid import TinylidSidecarIdentifier, tinylid_assets_present, tinylid_install_hint
from .types import SttCapabilities, SttResult

PHONON_MODEL_ID = "phonon-2.5"
# Selected on a 200-clip FLEURS calibration split at a 5% false-readback budget and checked
# on 200 held-out clips: French 0.35 and English 0.50.
PHONON_CONFIDENCE_THRESHOLD = 0.45
PHONON_CONFIDENCE_THRESHOLDS = {"fr": 0.35, "en": 0.50}
PHONON_SIDECAR_TIMEOUT_S = 120.0
PHONON_LOAD_TIMEOUT_S = 240.0


class PhononSidecar:
    """Length-prefixed JSON protocol over stdin/stdout with in-memory PCM payloads."""

    def __init__(self, log: Callable[[str], None]):
        self.log = log
        self._proc: subprocess.Popen[bytes] | None = None
        self._responses: queue.Queue[dict[str, Any]] = queue.Queue()
        self._stderr = bytearray()
        self._stderr_lock = threading.Lock()
        self._request_lock = threading.Lock()
        self._ready: dict[str, Any] | None = None
        self._threads: list[threading.Thread] = []
        self._next_request_id = 0

    @property
    def alive(self) -> bool:
        proc = self._proc
        return proc is not None and proc.poll() is None

    def python_path(self) -> str:
        override = os.environ.get("OPENCODE_VOICE_PHONON_PYTHON")
        return override or sys.executable

    def _new_request_id(self) -> str:
        self._next_request_id += 1
        return f"phonon-{self._next_request_id}"

    def _child_env(self) -> dict[str, str]:
        env = dict(os.environ)
        score_mode = os.environ.get("OPENCODE_VOICE_PHONON_SCORE_MODE", "fast").strip().lower()
        if score_mode == "fast":
            env.update(
                {
                    "FERMION_P2_CPU": "onedot",
                    "FERMION_P2_CPU_TDT": "c",
                    "FERMION_P2_CPU_ENC": "c",
                    "FERMION_P2_CPU_GRAPH": "0",
                    "OPENCODE_VOICE_PHONON_SCORE_MODE": "fast",
                }
            )
        else:
            env.update(
                {
                    "FERMION_P2_CPU": "fp32",
                    "FERMION_P2_CPU_TDT": "0",
                    "FERMION_P2_CPU_ENC": "0",
                    "OPENCODE_VOICE_PHONON_SCORE_MODE": "fp32",
                }
            )
        env["PYTHONIOENCODING"] = "utf-8"
        env["HF_HUB_OFFLINE"] = "1"
        return env

    def start(self, timeout: float = PHONON_LOAD_TIMEOUT_S) -> dict[str, Any]:
        if self.alive:
            return self._ready or {}
        if self._proc is not None:
            self.close()
        python = self.python_path()
        if not Path(python).is_file():
            raise RuntimeError(
                f"Phonon STT Python interpreter not found: {python}. "
                "Install the dependencies with uv sync --locked --extra dev --extra phonon, "
                "or point OPENCODE_VOICE_PHONON_PYTHON at a Python environment that has them."
            )
        self._responses = queue.Queue()
        self._stderr.clear()
        self._ready = None
        self._threads = []
        env = self._child_env()
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        cwd = str(Path(__file__).resolve().parents[2])
        proc = subprocess.Popen(
            [python, "-m", "daemon.stt.phonon_worker"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            cwd=cwd,
            creationflags=creationflags,
        )
        self._proc = proc
        stdout_reader = threading.Thread(target=self._read_stdout, args=(proc,), name="phonon-sidecar-out", daemon=True)
        stderr_reader = threading.Thread(target=self._read_stderr, args=(proc,), name="phonon-sidecar-err", daemon=True)
        self._threads = [stdout_reader, stderr_reader]
        for thread in self._threads:
            thread.start()
        try:
            ready = self._responses.get(timeout=timeout)
        except queue.Empty as exc:
            self.close()
            raise RuntimeError(
                f"Phonon STT sidecar did not become ready within {int(timeout)} s. {self.stderr_tail()}"
            ) from exc
        if not ready.get("kind") == "ready" or not ready.get("ok"):
            error = str(ready.get("error") or "Phonon sidecar failed to load")
            self.close()
            raise RuntimeError(error)
        self._ready = {key: value for key, value in ready.items() if key != "kind"}
        return dict(self._ready)

    def _read_stdout(self, proc: subprocess.Popen[bytes]) -> None:
        stream = proc.stdout
        try:
            while True:
                raw_len = _read_exact(stream, 4)
                if len(raw_len) != 4:
                    break
                length = struct.unpack("<I", raw_len)[0]
                if length <= 0 or length > MAX_RESPONSE_HEADER_BYTES:
                    self._responses.put({"fatal": True, "error": f"invalid sidecar header length: {length}"})
                    return
                header = _read_exact(stream, length)
                if len(header) != length:
                    break
                try:
                    message = json.loads(header.decode("utf-8"))
                except Exception as exc:
                    self._responses.put({"fatal": True, "error": f"invalid sidecar reply: {exc}"})
                    return
                if not isinstance(message, dict):
                    self._responses.put({"fatal": True, "error": "sidecar reply is not an object"})
                    return
                self._responses.put(message)
        except Exception as exc:
            self._responses.put({"fatal": True, "error": f"sidecar output error: {exc}"})
            return
        self._responses.put({"fatal": True, "error": "Phonon STT sidecar exited", "stderr": self.stderr_tail()})

    def _read_stderr(self, proc: subprocess.Popen[bytes]) -> None:
        stream = proc.stderr
        try:
            for line in iter(stream.readline, b""):
                with self._stderr_lock:
                    self._stderr.extend(line)
                    if len(self._stderr) > 8000:
                        del self._stderr[: len(self._stderr) - 8000]
        except Exception:
            return

    def stderr_tail(self) -> str:
        with self._stderr_lock:
            text = self._stderr.decode("utf-8", "replace").strip()
        return f"Sidecar stderr: {text[-1500:]}" if text else ""

    def _send(self, message: dict[str, Any], payload: bytes = b"") -> None:
        proc = self._proc
        if proc is None or proc.poll() is not None:
            raise InferenceWorkerError(f"Phonon STT sidecar is not running. {self.stderr_tail()}")
        if len(payload) > MAX_AUDIO_PAYLOAD_BYTES:
            raise ValueError(f"Phonon request payload exceeds {MAX_AUDIO_PAYLOAD_BYTES} bytes")
        wire = dict(message)
        wire["payload_bytes"] = len(payload)
        header = json.dumps(wire, ensure_ascii=False).encode("utf-8")
        if len(header) > MAX_REQUEST_HEADER_BYTES:
            raise ValueError(f"Phonon request header exceeds {MAX_REQUEST_HEADER_BYTES} bytes")
        assert proc.stdin is not None
        proc.stdin.write(struct.pack("<I", len(header)) + header + payload)
        proc.stdin.flush()

    @staticmethod
    def _valid_score(value: Any) -> bool:
        return (
            isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and 0 <= value <= 1
        )

    def _validate_reply(self, command: str, reply: dict[str, Any]) -> None:
        if not isinstance(reply.get("ok"), bool):
            raise InferenceWorkerError("invalid Phonon response: ok must be boolean")
        if not reply["ok"]:
            return
        if command == "transcribe":
            lowest = reply.get("min_word_probability")
            duration = reply.get("duration_s")
            valid = (
                isinstance(reply.get("text"), str)
                and (lowest is None or self._valid_score(lowest))
                and isinstance(duration, (int, float))
                and not isinstance(duration, bool)
                and math.isfinite(duration)
                and duration >= 0
            )
        elif command == "identify":
            scores = reply.get("scores")
            valid = isinstance(scores, dict) and all(
                isinstance(code, str) and self._valid_score(value) for code, value in scores.items()
            )
        else:
            valid = True
        if not valid:
            raise InferenceWorkerError(f"invalid Phonon response for {command}")

    def request(
        self, message: dict[str, Any], payload: bytes = b"", timeout: float = PHONON_SIDECAR_TIMEOUT_S
    ) -> dict[str, Any]:
        command = str(message.get("cmd") or "")
        if len(payload) > MAX_AUDIO_PAYLOAD_BYTES:
            raise ValueError(f"Phonon request payload exceeds {MAX_AUDIO_PAYLOAD_BYTES} bytes")
        with self._request_lock:
            request_id = self._new_request_id()
            wire = {**message, "request_id": request_id}
            try:
                self._send(wire, payload)
                deadline = time.monotonic() + timeout
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise queue.Empty
                    reply = self._responses.get(timeout=remaining)
                    if reply.get("fatal"):
                        raise InferenceWorkerError(str(reply.get("error") or "Phonon STT sidecar failed"))
                    if reply.get("request_id") != request_id:
                        raise InferenceWorkerError(
                            f"unexpected request id from Phonon STT sidecar: {reply.get('request_id')}"
                        )
                    break
                self._validate_reply(command, reply)
            except queue.Empty as exc:
                self._abort()
                raise WorkerTimeoutError(
                    f"Phonon STT sidecar timed out after {int(timeout)} s on {command}. {self.stderr_tail()}"
                ) from exc
            except OSError as exc:
                self._abort()
                raise InferenceWorkerError(f"Phonon STT sidecar transport error on {command}: {exc}") from exc
            except InferenceWorkerError:
                self._abort()
                raise
        if not reply["ok"]:
            error = str(reply.get("error") or "Phonon sidecar error")
            stderr = str(reply.get("stderr") or "").strip() or self.stderr_tail()
            raise InferenceOperationError(f"{error}. {stderr}".strip())
        return reply

    def transcribe(self, audio: np.ndarray) -> dict[str, Any]:
        pcm = np.ascontiguousarray(audio, dtype=np.float32).reshape(-1)
        return self.request({"cmd": "transcribe"}, pcm.tobytes())

    def identify(self, audio: np.ndarray, candidates: Sequence[str]) -> dict[str, float]:
        pcm = np.ascontiguousarray(audio, dtype=np.float32).reshape(-1)
        reply = self.request({"cmd": "identify", "candidates": list(candidates)}, pcm.tobytes(), timeout=30.0)
        return {str(code): float(value) for code, value in reply["scores"].items()}

    def _finish_close(self, proc: subprocess.Popen[bytes]) -> None:
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            try:
                if stream is not None:
                    stream.close()
            except Exception:
                pass
        for thread in self._threads:
            thread.join(timeout=2.0)
        self._threads = []
        self._proc = None
        self._ready = None
        self._responses = queue.Queue()

    def _abort(self) -> None:
        proc = self._proc
        if proc is None:
            self._responses = queue.Queue()
            return
        try:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=2.0)
        except Exception:
            pass
        self._finish_close(proc)

    def close(self) -> None:
        proc = self._proc
        if proc is None:
            return
        try:
            if proc.poll() is None:
                try:
                    self._send({"cmd": "shutdown", "request_id": self._new_request_id()})
                except Exception:
                    pass
                if proc.stdin is not None:
                    try:
                        proc.stdin.close()
                    except Exception:
                        pass
                try:
                    proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=2.0)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        finally:
            self._finish_close(proc)


def phonon_runtime_available(spoken_languages: Sequence[str] | None = None) -> bool:
    """True when the optional Python packages are installed.

    Both-language mode also needs the tinylid assets. A single spoken language
    uses Phonon text and confidence only and does not load tinylid.
    """
    override = os.environ.get("OPENCODE_VOICE_PHONON_PYTHON")
    if override:
        runtime_ok = Path(override).is_file()
    else:
        runtime_ok = importlib.util.find_spec("fermion") is not None and importlib.util.find_spec("torch") is not None
    if not runtime_ok:
        return False
    if spoken_languages is not None and len(normalize_languages(spoken_languages)) > 1:
        return tinylid_assets_present()
    return True


class PhononRecognizer:
    engine = "phonon"

    def __init__(self, config: dict[str, Any], log: Callable[[str], None]):
        self.config = dict(config)
        self.log = log
        self.device = "cpu"
        self.compute_type = "fp32"
        self.warning: str | None = None
        self._client: PhononSidecar | None = None
        self._ready: dict[str, Any] = {}

    def reconfigure(self, config: dict[str, Any]) -> None:
        self.config = dict(config)

    def load(self) -> None:
        client = PhononSidecar(self.log)
        try:
            started = time.time()
            ready = client.start()
            self._validate_ready(ready)
            self._client = client
            self._ready = ready
            decoder = str(ready.get("decoder") or "")
            self.compute_type = "fast-int6" if "fast" in decoder else "fp32"
            self.log(
                f"STT model loaded: {PHONON_MODEL_ID} device=cpu compute={self.compute_type} language_id="
                f"{'tinylid' if ready.get('tinylid') else 'none'} in {time.time() - started:.1f}s"
            )
        except Exception as exc:
            client.close()
            self.log(f"ERROR STT load failed: {exc}")
            raise

    def _validate_ready(self, ready: dict[str, Any]) -> None:
        spoken = spoken_languages(self.config)
        if len(spoken) > 1 and not ready.get("tinylid"):
            raise RuntimeError(
                f"Phonon STT needs tinylid for two spoken languages. {ready.get('tinylid_error') or tinylid_install_hint()}"
            )

    def _ensure(self) -> PhononSidecar:
        client = self._client
        if client is None:
            raise RuntimeError("STT model is not loaded")
        if not getattr(client, "alive", True):
            ready = client.start()
            try:
                self._validate_ready(ready)
            except Exception:
                client.close()
                raise
            self._ready = dict(ready)
            self.log("STT sidecar restarted after a fatal protocol or transport error")
        return client

    def validate_languages(self, languages: Sequence[str]) -> None:
        if self._client is None:
            return
        if len(normalize_languages(languages)) > 1 and not self._ready.get("tinylid"):
            raise RuntimeError(
                f"Phonon STT needs tinylid for two spoken languages. "
                f"{self._ready.get('tinylid_error') or tinylid_install_hint()}"
            )

    def make_identifier(self) -> TinylidSidecarIdentifier:
        return TinylidSidecarIdentifier(self)

    def identify(self, audio: np.ndarray, candidates: Sequence[str]) -> dict[str, float]:
        return self._ensure().identify(audio, candidates)

    def transcribe(self, audio: np.ndarray, language: str | None = None) -> SttResult:
        client = self._ensure()
        started = time.time()
        reply = client.transcribe(audio)
        lowest = reply.get("min_word_probability")
        return SttResult(
            text=str(reply.get("text") or "").strip(),
            language=language or "",
            min_word_probability=None if lowest is None else round(float(lowest), 3),
            duration_s=float(reply.get("duration_s") or len(audio) / 16000.0),
            transcribe_ms=int(round((time.time() - started) * 1000)),
        )

    def describe(self) -> dict[str, Any]:
        return {
            "engine": self.engine,
            "model": PHONON_MODEL_ID,
            "device": self.device,
            "compute": self.compute_type,
            "decoder": str(self._ready.get("decoder") or "owned-token-score-fp32"),
            "warning": self.warning,
            "language_id": "tinylid" if self._ready.get("tinylid") else "none",
            "confidence": "calibrated-thresholds-fr:0.35,en:0.5",
        }

    def capabilities(self) -> SttCapabilities:
        return SttCapabilities(
            has_language_id=False,
            has_word_confidence=True,
            needs_gpu=False,
            supported_devices=("cpu",),
            requires_readback=False,
            confidence_threshold=PHONON_CONFIDENCE_THRESHOLD,
            confidence_thresholds=dict(PHONON_CONFIDENCE_THRESHOLDS),
        )

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None
        self._ready = {}
