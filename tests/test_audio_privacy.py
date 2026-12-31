"""Audio must never reach the disk. Every file opened for writing is recorded."""

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import numpy as np
import pytest

from daemon import audio_io
from daemon.catalog import TTS_ENGINES
from daemon.config import load_config
from daemon.inference_worker import IsolatedTtsEngine
from daemon.paths import models_dir
from daemon.stt import SttRuntime as SttEngine
from daemon.stt import phonon_runtime_available
from daemon.tts.phonon import PHONON_MODEL_FILES, phonon_model_dir

_active: list[list[str]] = []


def _record_writes(event, args):
    if event != "open" or not _active:
        return
    path, mode, flags = args
    writes = (isinstance(mode, str) and any(letter in mode for letter in "wax+")) or (
        isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT)
    )
    if writes and str(path).lower() not in ("nul", os.devnull):
        _active[-1].append(str(path))


sys.addaudithook(_record_writes)


@pytest.fixture
def written_files():
    paths: list[str] = []
    _active.append(paths)
    yield paths
    _active.remove(paths)


@pytest.mark.integration
def test_the_recorder_sees_a_write(written_files, tmp_path):
    (tmp_path / "control.wav").write_bytes(b"x")
    assert any(path.endswith("control.wav") for path in written_files)


def _child_env(tmp_path):
    hook_dir = Path(__file__).resolve().parent / "privacy_hook"
    report = tmp_path / "child-writes.jsonl"
    env = dict(os.environ)
    env["PYTHONPATH"] = str(hook_dir) + os.pathsep + env.get("PYTHONPATH", "")
    env["OPENCODE_VOICE_PRIVACY_REPORT"] = str(report)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env, report


@pytest.mark.integration
def test_the_child_recorder_sees_a_write(tmp_path):
    env, report = _child_env(tmp_path)
    control = tmp_path / "child-control.wav"
    env["OPENCODE_VOICE_PRIVACY_CONTROL"] = str(control)
    subprocess.run([sys.executable, "-c", "pass"], env=env, check=True, timeout=30)
    paths = [json.loads(line)["path"] for line in report.read_text(encoding="utf-8").splitlines()]
    assert any(Path(path).resolve() == control.resolve() for path in paths)


@pytest.mark.integration
def test_capture_transcription_and_speech_write_no_files(monkeypatch, written_files, tmp_path):
    have_phonon = all((phonon_model_dir("fr") / name).is_file() for name in PHONON_MODEL_FILES) and all(
        (models_dir() / voice.asset.local).is_file()
        for voice in TTS_ENGINES["phonon"].voices["fr"]
        if voice.asset is not None
    )
    if not have_phonon or not phonon_runtime_available(["fr", "en"]):
        pytest.skip("local Phonon models are not downloaded")
    # On a first run Python caches imported modules as .pyc files. That is not audio.
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    child_env, child_report = _child_env(tmp_path)
    for key, value in child_env.items():
        monkeypatch.setenv(key, value)
    cfg = load_config()
    tts = IsolatedTtsEngine(cfg, lambda _: None)
    stt = SttEngine(cfg, lambda _: None)
    try:
        tts.load()
        stt.load()
        # Measure only capture, transcription and synthesis, not model loading.
        child_report.write_text("", encoding="utf-8")
        written_files.clear()
        spoken, rate = tts.synthesize("Bonjour, ceci est un test.", language="fr")
        timeline = np.concatenate([audio_io.resample_linear(spoken, rate, 16000), np.zeros(32000, dtype=np.float32)])

        class Stream:
            position = 0

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, size):
                block = timeline[self.position : self.position + size]
                self.position += size
                return np.pad(block, (0, size - len(block))), False

        monkeypatch.setattr(audio_io, "resolve_device", lambda kind, pattern: (0, {"name": "Fake"}))
        monkeypatch.setattr(audio_io, "_open_input_stream", lambda index, native: (Stream(), 16000, 512))
        heard = audio_io.record_utterance(cfg, threading.Event())
        result = stt.transcribe(heard.audio, languages=["fr", "en"])
        assert "bonjour" in result.text.lower()
        child_paths = [json.loads(line)["path"] for line in child_report.read_text(encoding="utf-8").splitlines()]
        assert written_files == []
        assert child_paths == []
    finally:
        stt.close()
        tts.close()
