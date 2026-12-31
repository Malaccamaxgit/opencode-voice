"""Explicit real-model Whisper gate. The default unit suite never loads a model."""

import numpy as np
import pytest

from daemon.config import load_config
from daemon.stt.whisper import WhisperRecognizer, whisper_runtime_available
from daemon.tts import TtsRuntime


@pytest.mark.integration
def test_local_whisper_model_transcribes_synthetic_speech(request):
    config = load_config()
    model = str(config.get("sttModel") or "large-v3-turbo")
    required = request.config.getoption("--require-whisper")
    if not whisper_runtime_available(model):
        if required:
            pytest.fail(f"Whisper model is missing: {model}")
        pytest.skip("local Whisper model is not downloaded")
    tts = TtsRuntime({**config, "languages": ["fr", "en"]}, lambda _: None)
    whisper = WhisperRecognizer({**config, "sttEngine": "whisper", "sttModel": model}, lambda _: None)
    try:
        tts.load()
        whisper.load()
        for language, phrase, expected in (
            ("fr", "Bonjour, ceci est un test de reconnaissance vocale.", "bonjour"),
            ("en", "Hello, this is a speech recognition test.", "hello"),
        ):
            samples, rate = tts.synthesize(phrase, language=language)
            audio = np.asarray(samples, dtype=np.float32).reshape(-1)
            if rate != 16000:
                from daemon.audio_io import resample_linear

                audio = resample_linear(audio, rate, 16000)
            result = whisper.transcribe(audio, language=language)
            assert expected in result.text.lower()
            assert result.min_word_probability is not None
    finally:
        whisper.close()
