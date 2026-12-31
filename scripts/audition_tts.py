"""Synthesize the same sentences across the Phonon 40m voices.

No audio files are written. With --play, the first sentence is played through
the configured output device for each voice in listed order.
"""

from __future__ import annotations

import argparse
import statistics
import sys
import threading
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from daemon import audio_io  # noqa: E402
from daemon.catalog import TTS_ENGINES  # noqa: E402
from daemon.config import load_config  # noqa: E402
from daemon.tts import TtsRuntime  # noqa: E402

VOICES = {
    language: {voice.id: voice.label for voice in voices} for language, voices in TTS_ENGINES["phonon"].voices.items()
}

SENTENCES = {
    "fr": [
        "Bonjour Marcel Dupont. Voici un test de la voix française.",
        "Le train pour Montréal partira dans dix minutes.",
        "Pouvez-vous ouvrir le fichier de configuration ?",
        "Aujourd'hui, le temps est nuageux mais doux.",
        "Les données restent sur cet ordinateur, sans appel au nuage.",
    ],
    "en": [
        "Hello Marcel Dupont. This is a local voice test.",
        "The train to Montreal leaves in ten minutes.",
        "Can you open the configuration file?",
        "Today the weather is cloudy but mild.",
        "The data stays on this computer, with no cloud call.",
    ],
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--play", action="store_true", help="play sentence 1 through the configured output")
    parser.add_argument("--language", default="fr", choices=["fr", "en"])
    args = parser.parse_args()

    base_cfg = load_config()
    base_cfg["speed"] = 1.0
    base_cfg["languages"] = ["fr", "en"]

    engine = TtsRuntime(base_cfg, lambda message: None)
    t0 = time.perf_counter()
    engine.load()
    load_ms = int((time.perf_counter() - t0) * 1000)

    voices = list(VOICES[args.language])
    sentences = SENTENCES[args.language]
    print(f"load_ms phonon={load_ms} engine={engine.engine} mode={engine.mode}")
    print(f"voices={len(voices)} sentences={len(sentences)} language={args.language}")

    playback: list[tuple[str, np.ndarray, int]] = []
    for voice in voices:
        label = VOICES[args.language][voice]
        # Warm up one synthesis so measurements show steady-state latency.
        engine.synthesize("Bonjour." if args.language == "fr" else "Hello.", language=args.language, voice=voice)
        latencies: list[float] = []
        durations: list[float] = []
        first_audio = None
        for index, sentence in enumerate(sentences):
            started = time.perf_counter()
            samples, rate = engine.synthesize(sentence, language=args.language, voice=voice)
            latency_ms = (time.perf_counter() - started) * 1000.0
            latencies.append(latency_ms)
            durations.append(len(samples) / float(rate))
            if index == 0:
                first_audio = (samples, rate)
        rtf = sum(latencies) / sum(durations) / 1000.0
        print(
            f"RESULT voice={voice!r} style={label!r} median_ms={statistics.median(latencies):.0f} "
            f"max_ms={max(latencies):.0f} audio_s={sum(durations):.1f} rtf={rtf:.3f}"
        )
        if first_audio is not None:
            playback.append((label, first_audio[0], first_audio[1]))

    if args.play:
        stop_event = threading.Event()
        for index, (label, samples, rate) in enumerate(playback, start=1):
            print(f"PLAY {index}/{len(playback)} {label}", flush=True)
            result = audio_io.play_audio(samples, rate, base_cfg, stop_event, lambda message: None)
            print(f"PLAYED device={result.get('device')} fallback={result.get('fallback')}", flush=True)
            time.sleep(0.8)
    print("done: no audio files written")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
