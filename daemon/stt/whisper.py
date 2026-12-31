"""faster-whisper adapter for the engine-neutral STT contract."""

from __future__ import annotations

import importlib.util
import threading
import time
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import numpy as np

from ..paths import models_dir
from ..text_normalize import language_code
from .language import normalize_languages
from .types import SttCapabilities, SttResult

WHISPER_CONFIDENCE_THRESHOLD = 0.15
# Selected on a 200-clip FLEURS calibration split at a 5% false-readback budget and checked on 200 held-out clips.
WHISPER_CONFIDENCE_THRESHOLDS = {"fr": 0.45, "en": 0.40}


def whisper_runtime_available(model: str | None = None) -> bool:
    """True when the optional package and the configured local model folder are present."""
    if importlib.util.find_spec("faster_whisper") is None:
        return False
    name = str(model or "large-v3-turbo")
    if (models_dir() / f"whisper-{name}" / "model.bin").exists():
        return True
    explicit = Path(name).expanduser()
    return (explicit / "model.bin").exists()


class WhisperRecognizer:
    engine = "whisper"

    def __init__(self, config: dict[str, Any], log: Callable[[str], None]):
        self.config = dict(config)
        self.log = log
        self.model = None
        self.device = "cpu"
        self.compute_type = "int8"
        self.error: str | None = None
        self._lock = threading.Lock()
        self.warning: str | None = None

    def _model_ref(self) -> tuple[str, str]:
        name = str(self.config.get("sttModel") or "large-v3-turbo")
        local = models_dir() / f"whisper-{name}"
        if not (local / "model.bin").exists():
            explicit = Path(name).expanduser()
            if (explicit / "model.bin").exists():
                local = explicit.resolve()
            else:
                raise FileNotFoundError(
                    f"local Whisper model '{name}' is missing at {local / 'model.bin'}. "
                    "Run scripts\\install.ps1 -WithWhisper, or scripts\\download_assets.py --whisper "
                    "to download only the model."
                )
        return str(local), str(models_dir())

    def _build(self, device: str, compute_type: str):
        ref, root = self._model_ref()
        from ..cuda import add_cuda_dll_dirs
        from faster_whisper import WhisperModel

        add_cuda_dll_dirs()
        started = time.time()
        model = WhisperModel(
            ref,
            device=device,
            compute_type=compute_type,
            download_root=root,
            local_files_only=True,
        )
        self.log(f"STT model loaded: {ref} device={device} compute={compute_type} in {time.time() - started:.1f}s")
        return model

    def reconfigure(self, config: dict[str, Any]) -> None:
        self.config = dict(config)

    def make_identifier(self):
        return None

    def load(self) -> None:
        wanted = str(self.config.get("sttDevice") or "auto")
        self.error = None
        if importlib.util.find_spec("faster_whisper") is None:
            message = (
                "Whisper STT needs the optional faster-whisper package, which is not installed. "
                "Run scripts\\install.ps1 -WithWhisper, or run "
                "uv sync --locked --extra dev --extra phonon --extra whisper."
            )
            self.error = f"STT load failed: {message}"
            self.log(f"ERROR {self.error}")
            raise RuntimeError(message)
        if wanted in ("auto", "cuda"):
            try:
                self.model = self._build("cuda", "float16")
                self._warmup()
                self.device = "cuda"
                self.compute_type = "float16"
                return
            except Exception as exc:
                self.warning = f"CUDA load failed, falling back to CPU int8: {exc}"
                self.log(f"WARN {self.warning}")
                if wanted == "cuda":
                    self.log("WARN sttDevice=cuda requested but GPU is unavailable; continuing on CPU")
        try:
            self.model = self._build("cpu", "int8")
            self._warmup()
            self.device = "cpu"
            self.compute_type = "int8"
        except Exception as exc:
            self.error = f"STT load failed: {exc}"
            self.log(f"ERROR {self.error}")
            raise

    def _warmup(self) -> None:
        """Run one real encoder pass so the first utterance is fast. Failure propagates."""
        if self.model is None:
            raise RuntimeError("STT model is not loaded")
        audio16 = np.zeros(16000, dtype=np.float32)
        started = time.time()
        segments, _info = self.model.transcribe(audio16, language="en", beam_size=1, vad_filter=False)
        list(segments)
        self.log(f"STT warmup complete in {time.time() - started:.1f}s")

    def _fallback_cpu(self) -> None:
        self.warning = "CUDA transcription failed; switched to CPU int8"
        self.log(f"WARN {self.warning}")
        self.model = self._build("cpu", "int8")
        self.device = "cpu"
        self.compute_type = "int8"

    def identify(self, audio: np.ndarray, candidates: Sequence[str]) -> Mapping[str, float]:
        """Audio language probabilities from Whisper's own detector."""
        if self.model is None:
            raise RuntimeError("STT model is not loaded")
        langs = normalize_languages(candidates)
        try:
            detected, prob, all_probs = self.model.detect_language(audio=audio, vad_filter=True)
        except Exception as exc:
            if self.device != "cuda":
                raise
            self.log(f"WARN CUDA language detection error: {exc}")
            self._fallback_cpu()
            detected, prob, all_probs = self.model.detect_language(audio=audio, vad_filter=True)
        detected_code = str(detected or "").lower()
        probabilities = {str(code).lower(): float(p) for code, p in (all_probs or [])}
        if not probabilities and detected_code:
            probabilities[detected_code] = float(prob or 0.0)
        # Keep only allowed candidates plus the model's detected top code for trace fields.
        result = {code: probabilities.get(code, 0.0) for code in langs}
        if detected_code and detected_code not in result:
            result[detected_code] = float(prob or probabilities.get(detected_code, 0.0))
        return result

    @staticmethod
    def _transcribe_options(language: str | None) -> dict[str, Any]:
        return {
            "language": language,
            "beam_size": 5,
            "vad_filter": True,
            "condition_on_previous_text": False,
            "word_timestamps": True,  # needed for the word probabilities
        }

    def transcribe(self, audio: np.ndarray, language: str | None = None) -> SttResult:
        if self.model is None:
            raise RuntimeError("STT model is not loaded")
        started = time.time()
        requested = language_code(language)
        if not requested:
            raise ValueError("transcribe requires an explicit language from the shared language policy")

        def attempt() -> tuple[str, Any, float | None]:
            segments, info = self.model.transcribe(audio, **self._transcribe_options(requested))
            segments = list(segments)
            text = " ".join(seg.text.strip() for seg in segments if seg.text and seg.text.strip())
            probabilities = [
                float(getattr(word, "probability", 0.0) or 0.0)
                for seg in segments
                for word in (getattr(seg, "words", None) or [])
            ]
            return text, info, min(probabilities) if probabilities else None

        with self._lock:
            try:
                text, info, lowest = attempt()
            except Exception as exc:
                if self.device != "cuda":
                    raise
                self.log(f"WARN CUDA transcription error: {exc}")
                self._fallback_cpu()
                text, info, lowest = attempt()
        return SttResult(
            text=text.strip(),
            language=str(getattr(info, "language", requested) or requested),
            language_probability=float(getattr(info, "language_probability", 0.0) or 0.0),
            detected_language="",
            detected_probability=0.0,
            min_word_probability=None if lowest is None else round(float(lowest), 3),
            duration_s=float(getattr(info, "duration", 0.0) or 0.0),
            transcribe_ms=int(round((time.time() - started) * 1000)),
        )

    def validate_languages(self, languages: Any) -> None:
        return None

    def describe(self) -> dict[str, Any]:
        return {
            "engine": self.engine,
            "model": str(self.config.get("sttModel") or "large-v3-turbo"),
            "device": self.device,
            "compute": self.compute_type,
            "warning": self.warning,
            "language_id": "engine",
        }

    def capabilities(self) -> SttCapabilities:
        return SttCapabilities(
            has_language_id=True,
            has_word_confidence=True,
            needs_gpu=False,
            supported_devices=("auto", "cuda", "cpu"),
            confidence_threshold=WHISPER_CONFIDENCE_THRESHOLD,
            confidence_thresholds=dict(WHISPER_CONFIDENCE_THRESHOLDS),
        )

    def close(self) -> None:
        self.model = None
