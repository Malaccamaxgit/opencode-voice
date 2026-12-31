"""tinylid language identification from tinyasr, with Silero VAD speech trimming.

The native DLL and model assets are optional. They live outside git in the
voice models directory. The worker process owns the native object so a native
abort cannot kill the daemon.
"""

from __future__ import annotations

import ctypes as C
import os
from pathlib import Path
from typing import Any, Sequence

import numpy as np

from ..paths import models_dir

ASSET_DIR_NAME = "phonon-stt"
SAMPLE_RATE = 16000


def phonon_assets_dir() -> Path:
    return models_dir() / ASSET_DIR_NAME


def tinyasr_dll_path() -> Path:
    name = "tinyasr.dll" if os.name == "nt" else "libtinyasr.so"
    return phonon_assets_dir() / name


def tinylid_model_path() -> Path:
    return phonon_assets_dir() / "tinylid.bin"


def silero_vad_path() -> Path:
    return phonon_assets_dir() / "silero_vad.onnx"


def tinylid_assets_present() -> bool:
    return tinyasr_dll_path().is_file() and tinylid_model_path().is_file() and silero_vad_path().is_file()


def tinylid_install_hint() -> str:
    return (
        f"tinylid assets are missing in {phonon_assets_dir()}. "
        "Run scripts/install-phonon-stt.ps1 or scripts/download_assets.py --phonon-stt. "
        "It needs tinyasr.dll, tinylid.bin and silero_vad.onnx."
    )


def _bind(dll_path: Path):
    lib = C.CDLL(str(dll_path))
    lib.tinylid_load.argtypes = [C.c_char_p, C.c_size_t]
    lib.tinylid_load.restype = C.c_void_p
    lib.tinylid_free.argtypes = [C.c_void_p]
    lib.tinylid_num_languages.argtypes = [C.c_void_p]
    lib.tinylid_num_languages.restype = C.c_uint32
    lib.tinylid_language.argtypes = [C.c_void_p, C.c_uint32]
    lib.tinylid_language.restype = C.c_char_p
    lib.tinylid_predict.argtypes = [
        C.c_void_p,
        C.POINTER(C.c_float),
        C.c_size_t,
        C.c_uint32,
        C.c_int32,
        C.POINTER(C.c_float),
    ]
    lib.tinylid_predict.restype = C.c_int32
    lib.tinylid_set_vad.argtypes = [C.c_void_p, C.c_char_p, C.c_size_t]
    lib.tinylid_set_vad.restype = C.c_int32
    lib.tinylid_speech.argtypes = [C.c_void_p, C.POINTER(C.c_float), C.c_size_t, C.POINTER(C.c_float)]
    lib.tinylid_speech.restype = C.c_int64
    lib.tinylid_restrict.argtypes = [C.c_void_p, C.POINTER(C.c_float), C.c_char_p, C.POINTER(C.c_float)]
    lib.tinylid_restrict.restype = C.c_int32
    return lib


class TinylidNative:
    """Direct ctypes binding. Used inside the sidecar worker only."""

    def __init__(self, assets: Path | None = None):
        base = assets or phonon_assets_dir()
        self.dll_path = base / ("tinyasr.dll" if os.name == "nt" else "libtinyasr.so")
        self.model_path = base / "tinylid.bin"
        self.vad_path = base / "silero_vad.onnx"
        for path in (self.dll_path, self.model_path, self.vad_path):
            if not path.is_file():
                raise FileNotFoundError(tinylid_install_hint())
        self.lib = _bind(self.dll_path)
        model_bytes = self.model_path.read_bytes()
        vad_bytes = self.vad_path.read_bytes()
        self.handle = self.lib.tinylid_load(model_bytes, len(model_bytes))
        if not self.handle:
            raise RuntimeError(f"tinylid_load failed for {self.model_path}")
        if self.lib.tinylid_set_vad(self.handle, vad_bytes, len(vad_bytes)) != 0:
            self.close()
            raise RuntimeError(f"tinylid_set_vad failed for {self.vad_path}")
        count = int(self.lib.tinylid_num_languages(self.handle))
        self.languages = [self.lib.tinylid_language(self.handle, i).decode("utf-8") for i in range(count)]
        self._index = {code: i for i, code in enumerate(self.languages)}

    def extract_speech(self, audio: np.ndarray) -> np.ndarray | None:
        pcm = np.ascontiguousarray(audio, dtype=np.float32).reshape(-1)
        if pcm.size == 0:
            return None
        out = np.empty(pcm.size, dtype=np.float32)
        n = int(
            self.lib.tinylid_speech(
                self.handle,
                pcm.ctypes.data_as(C.POINTER(C.c_float)),
                pcm.size,
                out.ctypes.data_as(C.POINTER(C.c_float)),
            )
        )
        if n <= 0:
            return None
        return np.ascontiguousarray(out[:n], dtype=np.float32)

    def identify(self, audio: np.ndarray, candidates: Sequence[str]) -> dict[str, float]:
        speech = self.extract_speech(audio)
        # Very short single words can fall under the VAD minimum speech stretch.
        # Fall back to the raw clip so language identification still answers.
        source = speech if speech is not None else np.ascontiguousarray(audio, dtype=np.float32).reshape(-1)
        if source.size == 0:
            return {}
        n_lang = len(self.languages)
        probs = np.zeros(n_lang, dtype=np.float32)
        rc = self.lib.tinylid_predict(
            self.handle,
            source.ctypes.data_as(C.POINTER(C.c_float)),
            source.size,
            SAMPLE_RATE,
            0,
            probs.ctypes.data_as(C.POINTER(C.c_float)),
        )
        if rc != 0:
            raise RuntimeError(f"tinylid_predict failed ({rc})")
        restricted = np.zeros(n_lang, dtype=np.float32)
        codes = ",".join(c for c in candidates if c in self._index)
        if not codes:
            return {}
        rc = self.lib.tinylid_restrict(
            self.handle,
            probs.ctypes.data_as(C.POINTER(C.c_float)),
            codes.encode("utf-8"),
            restricted.ctypes.data_as(C.POINTER(C.c_float)),
        )
        if rc != 0:
            raise RuntimeError(f"tinylid_restrict failed ({rc})")
        return {code: float(restricted[self._index[code]]) for code in candidates if code in self._index}

    def close(self) -> None:
        if getattr(self, "handle", None):
            self.lib.tinylid_free(self.handle)
            self.handle = None

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass


class TinylidSidecarIdentifier:
    """LanguageIdentifier backed by the Phonon sidecar's identify command."""

    name = "tinylid"

    def __init__(self, client: Any):
        self.client = client

    def load(self) -> None:
        return None

    def identify(self, audio: np.ndarray, candidates: Sequence[str]) -> dict[str, float]:
        return self.client.identify(audio, list(candidates))

    def close(self) -> None:
        # The recognizer owns the shared sidecar process.
        return None
