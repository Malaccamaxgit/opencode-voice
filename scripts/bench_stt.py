"""In-memory synthetic STT benchmark for the configured engines.

Synthesizes the shared phrase set with the local Phonon TTS in memory, then
runs each requested STT engine through SttRuntime. Writes no audio or transcript
files. Prints one JSON line per phrase and a summary line.

Usage:
    .venv/Scripts/python.exe scripts/bench_stt.py --engines whisper,phonon
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from daemon import audio_io  # noqa: E402
from daemon.config import normalize_config  # noqa: E402
from daemon.stt import SttRuntime  # noqa: E402
from daemon.tts import TtsRuntime  # noqa: E402

PHRASES = [
    ("fr", "Oui."),
    ("fr", "Non."),
    ("en", "Yes."),
    ("en", "Stop."),
    ("fr", "Lance les tests du projet voix maintenant."),
    ("fr", "L'assistant demande d'executer la commande qui supprime le dossier de construction temporaire."),
    (
        "en",
        "The assistant wants to run the shell command to delete the temporary build folder and then restart the service.",
    ),
    ("fr", "Rappelle-moi le rendez-vous a vingt-deux heures quarante-quatre."),
    ("en", "Noémie, open the settings page and check the microphone."),
    ("fr", "Annule."),
    ("en", "Cancel."),
    ("fr", "Bonjour."),
    ("en", "Hello."),
    ("fr", "D'accord."),
    ("en", "No."),
]


def log(message: str) -> None:
    print(message, flush=True)


def synthesize(cfg: dict, tts: TtsRuntime) -> list[dict]:
    items: list[dict] = []
    for idx, (lang, phrase) in enumerate(PHRASES):
        samples, sr = tts.synthesize(phrase, language=lang)
        pcm = audio_io.resample_linear(np.asarray(samples, dtype=np.float32), int(sr), 16000)
        pcm = np.ascontiguousarray(pcm, dtype=np.float32)
        pcm = np.concatenate([np.zeros(8000, dtype=np.float32), pcm, np.zeros(8000, dtype=np.float32)])
        items.append(
            {
                "id": idx,
                "lang": lang,
                "phrase": phrase,
                "duration_ms": int(round(len(pcm) / 16)),
                "pcm": pcm,
            }
        )
    return items


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--engines", default="whisper,phonon")
    parser.add_argument("--repeat", type=int, default=2)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    base = normalize_config({})
    tts = TtsRuntime(base, lambda _: None)
    tts.load()
    items = synthesize(base, tts)
    del tts
    log(f"synthesized {len(items)} phrases in memory")

    results: dict[str, dict] = {}
    for engine_name in [name.strip() for name in args.engines.split(",") if name.strip()]:
        config = dict(base)
        config["sttEngine"] = engine_name
        config["spokenLanguages"] = ["fr", "en"]
        config["languages"] = ["fr", "en"]
        runtime = SttRuntime(config, lambda message: log(f"[{engine_name}] {message}"))
        started = time.time()
        try:
            runtime.load()
        except Exception as exc:
            log(json.dumps({"engine": engine_name, "load_failed": str(exc)}))
            continue
        load_s = round(time.time() - started, 2)
        description = runtime.describe()
        rows = []
        for item in items:
            last = None
            for run in range(1, args.repeat + 1):
                t0 = time.time()
                result = runtime.transcribe(item["pcm"], languages=["fr", "en"])
                wall_ms = int(round((time.time() - t0) * 1000))
                last = {
                    "engine": engine_name,
                    "model": description.get("model"),
                    "device": description.get("device"),
                    "id": item["id"],
                    "phrase": item["phrase"],
                    "truth_lang": item["lang"],
                    "language": result.language,
                    "detected_language": result.detected_language,
                    "detected_probability": result.detected_probability,
                    "wall_ms": wall_ms,
                    "transcribe_ms": result.transcribe_ms,
                    "text": result.text,
                    "min_word_probability": result.min_word_probability,
                    "requires_readback": runtime.capabilities().requires_readback,
                    "run": run,
                }
            assert last is not None
            rows.append(last)
            if args.json:
                log(json.dumps(last, ensure_ascii=False))
        runtime.close()
        times = [row["wall_ms"] for row in rows]
        summary = {
            "engine": engine_name,
            "description": description,
            "load_s": load_s,
            "phrases": len(rows),
            "language_correct": sum(1 for row in rows if row["language"] == row["truth_lang"]),
            "mean_ms": round(statistics.mean(times), 1) if times else None,
            "median_ms": round(statistics.median(times), 1) if times else None,
            "min_ms": min(times) if times else None,
            "max_ms": max(times) if times else None,
        }
        results[engine_name] = {"summary": summary, "rows": rows}
        log(json.dumps(summary, ensure_ascii=False))

    return 0 if len(results) == len([name for name in args.engines.split(",") if name.strip()]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
