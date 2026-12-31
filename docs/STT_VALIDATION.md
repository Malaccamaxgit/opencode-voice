# STT validation record

## Current evidence

The standard unit gate uses fake recognizers and proves contracts, confidence gates, language policy, and fallback guards. It does not measure recognition accuracy.

Confidence thresholds for both engines come from 400 real FLEURS development clips, 200 French and 200 English, split into 100 calibration clips and 100 held-out validation clips per language. Details and false-readback counts are in `docs/CONFIGURATION.md`.

A reproducible validation run is stored in `docs/validation/fleurs-validation.json`. It evaluates the first 200 validation clips per language from the public `google/fleurs` datasets server on 2026-12-30, in memory:

- Phonon-2.5 CPU fast path: 400 clips, WER 6.16 percent, language accuracy 100 percent.
- Whisper large-v3-turbo, CUDA float16: 400 clips, WER 5.33 percent, language accuracy 100 percent.

The report contains no audio, transcript text, or reference text.

Physical microphone observations with the Logitech BRIO and Phonon in both-language mode are manual observations, not automated gates. The counts are in `docs/CONFIGURATION.md`.

A reproducible evaluator reads a local FLEURS manifest with 16 kHz WAV paths, or fetches validation audio in memory from the public datasets server:

```powershell
.\.venv\Scripts\python.exe scripts\eval_fleurs.py --hf-fleurs 200 --engines phonon,whisper --output docs\validation\fleurs-validation.json
```

The report stores only derived metrics and word-error counts. It never stores audio or transcript text. A published report must name the FLEURS revision and split order used to build it.

## Reproducible gates

- Standard gate: `.\scripts\check.ps1`
- Local privacy gate: `.\.venv\Scripts\python.exe -m pytest -q -m integration tests\test_audio_privacy.py`
- Explicit Whisper gate: `.\.venv\Scripts\python.exe -m pytest -q -m integration tests\test_whisper_gate.py --require-whisper`
- Boundary probe: `.\.venv\Scripts\python.exe -m pytest -q -m integration tests\test_stt_boundary.py`

## Validation limits

- The FLEURS evaluation uses public data in memory and does not replace a microphone test in the user's room.
- The physical microphone observations are manual checks on one machine and one microphone.
- The boundary probe checks speech crossing the 28-second Phonon decode boundary on synthetic speech. It does not measure general recognition accuracy.
