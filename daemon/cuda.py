"""CUDA 12 DLL search paths for CTranslate2 on Windows."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any


def cuda_bin_dir() -> Path:
    env = os.environ.get("OPENCODE_VOICE_CUDA_DIR")
    if env:
        return Path(env)
    return Path.home() / ".cache" / "opencode" / "voice" / "cuda" / "bin"


# os.add_dll_directory returns a handle whose lifetime controls the search
# directory. Keep every handle alive for the process lifetime.
_DLL_DIRECTORY_HANDLES: list[Any] = []


def add_cuda_dll_dirs() -> list[str]:
    """Expose the downloaded CUDA 12 DLLs to CTranslate2 on Windows."""
    added: list[str] = []
    if os.name != "nt":
        return added
    base = cuda_bin_dir()
    if not base.is_dir():
        return added
    os.environ["PATH"] = str(base) + os.pathsep + os.environ.get("PATH", "")
    try:
        _DLL_DIRECTORY_HANDLES.append(os.add_dll_directory(str(base)))
    except Exception:
        pass
    added.append(str(base))
    # CUDA toolkit installs, if present, can provide cudart or other peers.
    toolkit = Path(r"C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA")
    if toolkit.is_dir():
        for version_dir in sorted(toolkit.glob("v12*"), reverse=True):
            for candidate in (version_dir / "bin", version_dir / "bin" / "x64"):
                if candidate.is_dir():
                    os.environ["PATH"] = str(candidate) + os.pathsep + os.environ.get("PATH", "")
                    try:
                        _DLL_DIRECTORY_HANDLES.append(os.add_dll_directory(str(candidate)))
                    except Exception:
                        pass
                    added.append(str(candidate))
                    break
            break
    return added
