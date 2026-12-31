"""Manual microphone validation for default Phonon and optional Whisper STT.

Run this script yourself while speaking into the configured microphone. It
prints each expected phrase and the transcript or readback decision. It writes
no audio or transcript files and is not part of the automated test gate.
"""

from __future__ import annotations

import argparse
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from daemon import audio_io  # noqa: E402
from daemon.config import load_config, normalize_config  # noqa: E402
from daemon.stt import SttRuntime, confidence_threshold, is_uncertain_result  # noqa: E402

PHRASES = {
    "minimal": {
        "fr": [
            "Oui.",
            "Non.",
            "Bonjour.",
            "Lance les tests du projet voix maintenant.",
            "Rappelle-moi le rendez-vous à vingt-deux heures quarante-quatre.",
        ],
        "en": [
            "Yes.",
            "No.",
            "Stop.",
            "Hello.",
            "Open the settings page and check the microphone.",
        ],
    },
    "broad": {
        "fr": [
            "Oui.",
            "Non.",
            "Bonjour.",
            "Lance les tests du projet voix maintenant.",
            "Rappelle-moi le rendez-vous à vingt-deux heures quarante-quatre.",
            "Noémie, ouvre les paramètres et vérifie le microphone.",
            "Arrête le mode vocal.",
            "L'assistant demande d'exécuter la commande qui supprime le dossier de construction temporaire.",
        ],
        "en": [
            "Yes.",
            "No.",
            "Stop.",
            "Hello.",
            "Open the settings page and check the microphone.",
            "Remind me at twenty-two forty-four.",
            "The assistant wants to run the shell command to delete the temporary build folder.",
            "Cancel.",
        ],
    },
    "short": {
        "fr": ["Oui.", "Non.", "Bonjour.", "Merci."],
        "en": ["Yes.", "No.", "Stop.", "Hello."],
    },
}


def language_scores(runtime: SttRuntime, audio, spoken: list[str]) -> dict[str, float]:
    caps = runtime.capabilities()
    source = (
        runtime.recognizer if caps.has_language_id and hasattr(runtime.recognizer, "identify") else runtime.identifier
    )
    if source is None or len(spoken) < 2:
        return {}
    try:
        raw = source.identify(audio, spoken)
    except Exception:
        return {}
    return {str(code): float(value) for code, value in raw.items()} if isinstance(raw, dict) else {}


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True)
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine", choices=("phonon", "whisper"), default="phonon")
    parser.add_argument("--language", choices=("fr", "en", "both"), default="both")
    parser.add_argument("--suite", choices=("minimal", "broad", "short"), default="minimal")
    parser.add_argument("--count", type=int, default=5)
    args = parser.parse_args(argv)
    phrases = PHRASES[args.suite]

    if args.language == "both":
        spoken = ["fr", "en"]
        sequence = []
        for i in range(args.count):
            lang = "fr" if i % 2 == 0 else "en"
            current = phrases[lang]
            sequence.append(current[(i // 2) % len(current)])
    else:
        spoken = [args.language]
        sequence = [phrases[args.language][i % len(phrases[args.language])] for i in range(args.count)]

    base = load_config()
    config = normalize_config(
        {
            **base,
            "sttEngine": args.engine,
            "spokenLanguages": spoken,
        }
    )
    print(
        f"engine={args.engine} spokenLanguages={spoken} phrases={len(sequence)} inputDevice={config.get('inputDevice')}",
        flush=True,
    )
    runtime = SttRuntime(config, lambda message: print(f"[stt] {message}", flush=True))
    runtime.load()
    print(runtime.describe(), flush=True)
    for index, expected in enumerate(sequence, 1):
        print(f"\n[{index}/{len(sequence)}] Say: {expected}", flush=True)
        result = audio_io.record_utterance(
            config,
            threading.Event(),
            lambda message: print(f"  [capture] {message}", flush=True),
        )
        if result.cancelled or result.reason or result.audio is None:
            print(f"  no transcript: {result.reason or 'cancelled'}")
            continue
        heard = runtime.transcribe(result.audio, languages=spoken)
        scores = language_scores(runtime, result.audio, spoken)
        caps = runtime.capabilities()
        threshold = confidence_threshold(caps, heard.language)
        uncertain = is_uncertain_result(caps, heard.language, heard.min_word_probability)
        print(f"  heard: {heard.text}")
        score_text = " ".join(f"{code}={value:.3f}" for code, value in sorted(scores.items())) or "none"
        print(
            f"  language={heard.language} detected={heard.detected_language} "
            f"detected_probability={heard.detected_probability:.3f} scores={score_text} "
            f"threshold={threshold:.2f} min_word={heard.min_word_probability} "
            f"readback={uncertain} ms={heard.transcribe_ms} duration_ms={result.duration_ms}"
        )
    runtime.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
