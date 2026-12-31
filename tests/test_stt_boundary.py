"""Real-model probe for speech crossing Phonon's fixed decode chunk boundary."""

import numpy as np
import pytest

from daemon.config import load_config
from daemon.stt import SttRuntime, phonon_runtime_available
from daemon.tts import TtsRuntime as TtsEngine
from daemon.tts.phonon import phonon_model_dir


@pytest.mark.integration
def test_speech_crossing_a_28_second_boundary_stays_intelligible():
    cfg = load_config()
    if not phonon_runtime_available(["en"]) or not all(
        (phonon_model_dir("en") / name).is_file() for name in ("config.json", "model.q8.gguf")
    ):
        pytest.skip("local Phonon models are not downloaded")
    tts = TtsEngine({**cfg, "languages": ["en"]}, lambda _: None)
    runtime = SttRuntime({**cfg, "sttEngine": "phonon", "spokenLanguages": ["en"], "languages": ["en"]}, lambda _: None)
    try:
        tts.load()
        runtime.load()
        sentence = "The boundary marker is alpha bravo charlie delta echo foxtrot."
        phrase = " ".join([sentence] * 22)
        samples, rate = tts.synthesize(phrase, language="en")
        audio = np.asarray(samples, dtype=np.float32).reshape(-1)
        if rate != 16000:
            from daemon.audio_io import resample_linear

            audio = resample_linear(audio, rate, 16000)
        result = runtime.transcribe(audio, languages=["en"])
        words = result.text.lower().split()
        assert len(words) >= 80, f"boundary loss: only {len(words)} words"
        assert "foxtrot" in result.text.lower()
    finally:
        runtime.close()
