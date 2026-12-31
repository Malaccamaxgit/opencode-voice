"""Integration check: VAD endpointing + the default Phonon STT on synthetic utterances.

Runs only when the local Phonon 40m and Phonon-2.5 STT models exist. It injects a
fake PortAudio stream that carries a real spoken phrase, so the capture state
machine, resampling and transcription path all run without a physical mic.
Both default languages (English and French) are exercised.
"""

import logging
import threading
import time

import numpy as np
import pytest

from daemon import audio_io
from daemon.catalog import TTS_ENGINES
from daemon.config import load_config
from daemon.paths import models_dir
from daemon.service import VoiceService
from daemon.speech_text import guard_transcript
from daemon.stt import SttRuntime as SttEngine
from daemon.stt import phonon_runtime_available
from daemon.tts import TtsRuntime as TtsEngine
from daemon.tts.phonon import PHONON_MODEL_FILES, phonon_model_dir

HAVE_MODELS = (
    all((phonon_model_dir(model) / name).is_file() for model in ("fr", "en") for name in PHONON_MODEL_FILES)
    and all(
        (models_dir() / voice.asset.local).is_file()
        for language in ("fr", "en")
        for voice in TTS_ENGINES["phonon"].voices[language]
        if voice.asset is not None
    )
    and phonon_runtime_available(["fr", "en"])
)


class FakeStream:
    def __init__(self, chunks):
        self.chunks = chunks
        self.pos = 0

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, _frames):
        if self.pos < len(self.chunks):
            chunk = self.chunks[self.pos]
            self.pos += 1
            return chunk.astype(np.float32), False
        return np.zeros(1, dtype=np.float32), False


@pytest.mark.integration
@pytest.mark.skipif(not HAVE_MODELS, reason="local Phonon models are not downloaded")
@pytest.mark.parametrize(
    ("language", "phrase", "expected_words"),
    [
        ("en", "Please run the voice interface tests.", ("voice", "test")),
        ("fr", "Bonjour, ceci est un test de la voix française.", ("bonjour", "voix", "test", "franc")),
        ("fr", "Oui, merci.", ("oui", "merci")),
        ("fr", "Non, merci.", ("non", "merci")),
        ("en", "Yes.", ("yes",)),
    ],
)
def test_record_endpoint_and_transcribe(monkeypatch, request, language, phrase, expected_words):
    cfg = load_config()
    cfg["languages"] = ["fr", "en"]
    cfg["silenceMs"] = 900
    logs = []
    tts = TtsEngine(cfg, logs.append)
    tts.load()
    samples, sr = tts.synthesize(phrase, language=language)
    speech_44k = audio_io.resample_linear(np.asarray(samples, dtype=np.float32), sr, 44100)
    pre = np.zeros(int(44100 * 0.5), dtype=np.float32)
    post = np.zeros(int(44100 * 1.6), dtype=np.float32)
    timeline = np.concatenate([pre, speech_44k, post])
    chunk = int(round(44100 * audio_io.FRAME_SECONDS))
    chunks = [timeline[i : i + chunk] for i in range(0, len(timeline), chunk)]
    monkeypatch.setattr(
        audio_io,
        "resolve_device",
        lambda kind, pattern: (0, {"name": "Fake Mic", "default_samplerate": 44100}),
    )
    monkeypatch.setattr(audio_io, "_open_input_stream", lambda idx, native: (FakeStream(chunks), 44100, chunk))
    result = audio_io.record_utterance(cfg, threading.Event(), logs.append)
    assert result.cancelled is False
    assert result.reason is None
    assert result.audio is not None
    assert result.peak > 0.02
    assert 160 <= result.voiced_ms <= 12000
    assert 1000 <= result.duration_ms <= 12000

    stt = SttEngine(cfg, logs.append)
    request.addfinalizer(stt.close)
    stt.load()
    outcome = stt.transcribe(result.audio, languages=cfg["languages"])
    text = outcome.text
    info = outcome.info()
    assert info["language"] == language
    assert any(word in text.lower() for word in expected_words)
    cleaned, dropped = guard_transcript(
        text,
        duration_ms=result.duration_ms,
        voiced_ms=result.voiced_ms,
        peak=result.peak,
    )
    assert dropped is None
    assert cleaned
    assert info["transcribe_ms"] >= 0


class PacedStream(FakeStream):
    """A microphone in real time: a phrase after `delay` seconds, then silence."""

    def __init__(self, speech, delay):
        timeline = np.concatenate([np.zeros(int(16000 * delay), dtype=np.float32), speech])
        super().__init__(
            [np.pad(c, (0, 512 - len(c))) for c in (timeline[i : i + 512] for i in range(0, len(timeline), 512))]
        )

    def read(self, _frames):
        time.sleep(audio_io.FRAME_SECONDS)
        if self.pos < len(self.chunks):
            return super().read(_frames)
        return np.zeros(512, dtype=np.float32), False


@pytest.mark.integration
@pytest.mark.skipif(not HAVE_MODELS, reason="local Phonon models are not downloaded")
def test_a_spoken_stop_ends_an_answer_with_real_models(monkeypatch):
    cfg = load_config()
    cfg.update({"languages": ["fr", "en"], "stopWhileSpeaking": True, "audioSetup": "headphones"})
    svc = VoiceService(cfg, logging.getLogger("voice-stop-watch-test"), 8765, background=False)
    svc._load_models()
    played = []

    def paced_play(samples, sample_rate, config, stop_event, log=None, *, on_fallback=None):
        played.append(time.monotonic())
        stop_event.wait(len(samples) / sample_rate)

    answer = "Voici le premier point. Voici une deuxième phrase plus longue. Voici la troisième. Et voici la dernière phrase."
    monkeypatch.setattr(audio_io, "play_audio", paced_play)
    monkeypatch.setattr(
        audio_io, "resolve_device", lambda kind, pattern: (0, {"name": "Fake", "default_samplerate": 16000})
    )
    monkeypatch.setattr(audio_io, "rescan_devices", lambda: None)
    for generation, (phrase, language, command, explicit) in enumerate(
        [
            ("Arrête.", "fr", "stop", False),
            ("Arrête de parler.", "fr", "stop", False),
            ("Arrête le mode vocal.", "fr", "stop", True),
            ("Stop talking.", "en", "stop", False),
            ("Stop the server.", "en", None, None),
        ],
        start=1,
    ):
        samples, rate = svc.tts.synthesize(phrase, language=language)
        speech = audio_io.resample_linear(samples, rate, 16000)
        stream = PacedStream(speech, 0.8)
        monkeypatch.setattr(audio_io, "_open_input_stream", lambda index, native: (stream, 16000, 512))
        started = time.monotonic()
        result = svc.speak(answer, language="fr", owner={"clientId": "a", "generation": generation}, watch_stop=True)
        reaction = time.monotonic() - started - 0.8 - len(speech) / 16000
        print(
            f"{phrase} command={result.get('command')} interrupted={result['interrupted']} after_phrase_s={reaction:.2f}"
        )
        assert (result.get("command"), result.get("command_explicit")) == (command, explicit), phrase
        assert result["interrupted"] is (command is not None)
        if command:
            assert reaction < 3.0
