"""Filesystem locations used by the daemon, the tests and the installer."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path


def config_dir() -> Path:
    env = os.environ.get("OPENCODE_VOICE_CONFIG_DIR")
    if env:
        return Path(env)
    return Path.home() / ".config" / "opencode" / "voice"


def config_path() -> Path:
    return config_dir() / "config.json"


def models_dir() -> Path:
    env = os.environ.get("OPENCODE_VOICE_MODELS_DIR")
    if env:
        return Path(env)
    return Path.home() / ".cache" / "opencode" / "voice" / "models"


def log_path() -> Path:
    env = os.environ.get("OPENCODE_VOICE_LOG")
    if env:
        return Path(env)
    if os.name == "nt":
        base = os.environ.get("TEMP") or r"C:\Windows\Temp"
        return Path(base) / "opencode" / "voice.log"
    return Path(tempfile.gettempdir()) / "opencode" / "voice.log"
