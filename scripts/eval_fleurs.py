"""Evaluate local STT engines on a local FLEURS manifest without writing audio.

Manifest: JSON Lines with id, language (fr/en), transcript, and audio (path to a 16 kHz WAV).
Example:
  .venv/Scripts/python.exe scripts/eval_fleurs.py --manifest fleurs.jsonl --engines phonon,whisper --output report.json
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from daemon.config import normalize_config  # noqa: E402
from daemon.stt import SttRuntime  # noqa: E402


def words(text: str) -> list[str]:
    return "".join(ch.lower() if ch.isalnum() or ch.isspace() else " " for ch in text).split()


def edit_distance(reference: list[str], hypothesis: list[str]) -> int:
    previous = list(range(len(hypothesis) + 1))
    for i, ref in enumerate(reference, 1):
        current = [i]
        for j, hyp in enumerate(hypothesis, 1):
            current.append(min(previous[j] + 1, current[-1] + 1, previous[j - 1] + (ref != hyp)))
        previous = current
    return previous[-1]


def _fetch_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=60) as response:
        return json.load(response)


def hf_rows(per_language: int) -> list[dict]:
    rows: list[dict] = []
    for config, language in (("fr_fr", "fr"), ("en_us", "en")):
        offset = 0
        while offset < per_language:
            length = min(100, per_language - offset)
            query = urllib.parse.urlencode(
                {
                    "dataset": "google/fleurs",
                    "config": config,
                    "split": "validation",
                    "offset": offset,
                    "length": length,
                }
            )
            payload = _fetch_json(f"https://datasets-server.huggingface.co/rows?{query}")
            for item in payload["rows"]:
                row = item["row"]
                rows.append(
                    {
                        "id": f"{config}-{row['id']}",
                        "language": language,
                        "transcript": row["raw_transcription"],
                        "audio_url": row["audio"][0]["src"],
                    }
                )
            offset += length
    return rows


def _read_row(row: dict) -> np.ndarray:
    if row.get("audio_url"):
        with urllib.request.urlopen(row["audio_url"], timeout=60) as response:
            data = response.read()
        audio, rate = sf.read(io.BytesIO(data), dtype="float32")
        source = row["audio_url"]
    else:
        audio, rate = sf.read(row["audio"], dtype="float32")
        source = row["audio"]
    if rate != 16000:
        raise ValueError(f"expected 16 kHz audio: {source} is {rate} Hz")
    return np.asarray(audio, dtype=np.float32)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--hf-fleurs", type=int, help="fetch this many validation clips per language in memory")
    parser.add_argument("--engines", default="phonon,whisper")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    if bool(args.manifest) == bool(args.hf_fleurs):
        parser.error("choose exactly one of --manifest or --hf-fleurs")
    if args.hf_fleurs:
        rows = hf_rows(args.hf_fleurs)
        dataset_name = f"google/fleurs validation, first {args.hf_fleurs} clips per language"
    else:
        rows = [json.loads(line) for line in args.manifest.read_text(encoding="utf-8").splitlines() if line.strip()]
        dataset_name = f"local manifest {args.manifest}"
    base = normalize_config({})
    report = {"dataset": dataset_name, "engines": {}}
    for engine in [name.strip() for name in args.engines.split(",") if name.strip()]:
        config = {**base, "sttEngine": engine, "spokenLanguages": ["fr", "en"], "languages": ["fr", "en"]}
        runtime = SttRuntime(config, lambda _message: None)
        try:
            runtime.load()
            results = []
            for row in rows:
                audio = _read_row(row)
                result = runtime.transcribe(audio, languages=["fr", "en"])
                ref, hyp = words(str(row["transcript"])), words(result.text)
                errors = edit_distance(ref, hyp)
                results.append(
                    {
                        "id": row["id"],
                        "truth_lang": row["language"],
                        "language": result.language,
                        "min_word_probability": result.min_word_probability,
                        "word_errors": errors,
                        "reference_words": len(ref),
                    }
                )
            errors = sum(item["word_errors"] for item in results)
            ref_words = sum(item["reference_words"] for item in results)
            report["engines"][engine] = {
                "description": runtime.describe(),
                "clips": len(results),
                "wer": errors / ref_words if ref_words else None,
                "language_accuracy": sum(item["truth_lang"] == item["language"] for item in results) / len(results)
                if results
                else None,
                "rows": results,
            }
        finally:
            runtime.close()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
