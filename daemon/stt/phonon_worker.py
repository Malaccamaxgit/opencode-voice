"""Phonon-2.5 CPU sidecar worker.

Runs only in the phonon sidecar environment. It decodes Phonon's own TDT loop
so per-token softmax scores are available, and serves tinylid language scores.

The decoder uses the pinned fermion-research 0.3.46 model layout. This is an
explicit compatibility boundary, not a monkeypatch. Review this file when the
pinned version changes.

Modification notice: this file adapts decoder logic from fermion-research
0.3.46, Copyright Fermion Research, Inc., under the Apache License 2.0. The
upstream text and NOTICE are in `licenses/fermion-research-0.3.46/`.
"""

from __future__ import annotations

import json
import os
import struct
import sys
from typing import Any

import numpy as np

from .phonon_protocol import MAX_AUDIO_PAYLOAD_BYTES, MAX_REQUEST_HEADER_BYTES, _read_exact
from .tinylid import TinylidNative

PINNED_FERMION_VERSION = "0.3.46"
SAMPLE_RATE = 16000
CHUNK_SECONDS = 28.0


class FastPathScorer:
    """Scores tokens from the fast C encoder/TDT path using dequantized decoder and joint weights."""

    def __init__(self, model: Any):
        import torch

        ctdt = getattr(model, "_ctdt", None)
        if ctdt is None:
            raise RuntimeError("fast path has no C TDT decoder")
        keep = list(ctdt._keep)
        if len(keep) < 20:
            raise RuntimeError("fast path C TDT weights are incomplete")

        def dequant(q: np.ndarray, scale: np.ndarray) -> torch.Tensor:
            return torch.from_numpy((q.astype(np.float32) * scale.astype(np.float32)[:, None]).astype(np.float32))

        self.embedding = dequant(keep[0], keep[1])
        hidden = self.embedding.shape[1]
        lstm = torch.nn.LSTM(hidden, hidden, num_layers=2, batch_first=True)
        with torch.no_grad():
            lstm.weight_ih_l0.copy_(dequant(keep[2], keep[3]))
            lstm.bias_ih_l0.copy_(torch.from_numpy(keep[4].astype(np.float32)))
            lstm.weight_hh_l0.copy_(dequant(keep[5], keep[6]))
            lstm.bias_hh_l0.copy_(torch.from_numpy(keep[7].astype(np.float32)))
            lstm.weight_ih_l1.copy_(dequant(keep[8], keep[9]))
            lstm.bias_ih_l1.copy_(torch.from_numpy(keep[10].astype(np.float32)))
            lstm.weight_hh_l1.copy_(dequant(keep[11], keep[12]))
            lstm.bias_hh_l1.copy_(torch.from_numpy(keep[13].astype(np.float32)))
        self.lstm = lstm
        self.proj_w = dequant(keep[14], keep[15])
        self.proj_b = torch.from_numpy(keep[16].astype(np.float32))
        self.head_w = dequant(keep[17], keep[18])
        self.head_b = torch.from_numpy(keep[19].astype(np.float32))
        self.durations = len(getattr(model, "_durations", []))
        self.vocab_size = int(self.head_w.shape[0] - self.durations)
        self.blank_token_id = self.vocab_size - 1
        self.layers = 2
        self.hidden = hidden

    def score(self, encp: Any, ids: list[int], frames: list[int]) -> list[float]:
        import torch
        import torch.nn.functional as F

        h = torch.zeros(self.layers, 1, self.hidden)
        c = torch.zeros(self.layers, 1, self.hidden)
        last = self.blank_token_id
        scores: list[float] = []
        with torch.inference_mode():
            for token_id, frame in zip(ids, frames):
                emb = F.embedding(torch.tensor([[last]]), self.embedding)
                out, (h, c) = self.lstm(emb, (h, c))
                dec = F.linear(out[0], self.proj_w, self.proj_b)
                logits = F.linear(torch.relu(encp[frame] + dec[0]), self.head_w, self.head_b)
                probs = torch.softmax(logits[: self.vocab_size].float(), dim=-1)
                scores.append(float(probs[token_id].item()))
                last = token_id
        return scores


def _text_and_min(model: Any, ids: list[int], scores: list[float]) -> tuple[str, float | None]:
    vocab = model._vocab
    pieces: list[str] = []
    lowest: float | None = None
    for token_id, probability in zip(ids, scores):
        if token_id >= len(vocab) or _special(vocab[token_id]):
            continue
        pieces.append(vocab[token_id])
        value = float(probability)
        lowest = value if lowest is None else min(lowest, value)
    return "".join(pieces).replace("\u2581", " ").strip(), lowest


def _decode_fast_chunk(model: Any, scorer: FastPathScorer, audio: np.ndarray) -> tuple[str, float | None]:
    import torch
    import torch.nn.functional as F

    pad = float(getattr(model, "lead_pad_s", 0.0) or 0.0)
    if pad > 0:
        audio = np.concatenate([np.zeros(int(round(pad * SAMPLE_RATE)), dtype=np.float32), audio])
    with torch.inference_mode():
        feats, _attention_mask = model._log_mel(audio)
        enc = torch.from_numpy(model._cenc.forward(feats[0].float().numpy()))[None]
        frames_total = int(enc.shape[1])
        encp = F.linear(enc, model._proj_w, model._proj_b)[0]
        ids, frames, _durs = model._ctdt.decode_timed(encp[:frames_total].float().numpy())
        scores = scorer.score(encp, ids, frames)
    return _text_and_min(model, ids, scores)


def _read_request(stdin: Any) -> tuple[dict[str, Any], bytes] | None:
    raw_len = _read_exact(stdin, 4)
    if len(raw_len) != 4:
        return None
    length = struct.unpack("<I", raw_len)[0]
    if length <= 0 or length > MAX_REQUEST_HEADER_BYTES:
        return None
    header = _read_exact(stdin, length)
    if len(header) != length:
        return None
    message = json.loads(header.decode("utf-8"))
    if not isinstance(message, dict):
        return None
    raw_payload_len = message.get("payload_bytes", 0)
    if isinstance(raw_payload_len, bool) or not isinstance(raw_payload_len, int):
        return None
    if raw_payload_len < 0 or raw_payload_len > MAX_AUDIO_PAYLOAD_BYTES:
        return None
    payload = _read_exact(stdin, raw_payload_len) if raw_payload_len else b""
    if len(payload) != raw_payload_len:
        return None
    return message, payload


def _send(stdout: Any, message: dict[str, Any]) -> None:
    header = json.dumps(message, ensure_ascii=False).encode("utf-8")
    stdout.write(struct.pack("<I", len(header)) + header)
    stdout.flush()


def _special(piece: str) -> bool:
    return (piece.startswith("<|") and piece.endswith("|>")) or piece in ("<unk>", "<pad>")


def _require_complete_decode(decoded_frames: int, total_frames: int) -> None:
    if decoded_frames < total_frames:
        raise RuntimeError(f"Phonon decode incomplete: {decoded_frames} of {total_frames} frames")


def _decode_chunk(model: Any, audio: np.ndarray) -> tuple[str, float | None]:
    import torch

    m = getattr(model, "model", None)
    if m is None:
        raise RuntimeError("Phonon-2.5 fp32 model graph is unavailable")
    pad = float(getattr(model, "lead_pad_s", 0.0) or 0.0)
    if pad > 0:
        audio = np.concatenate([np.zeros(int(round(pad * SAMPLE_RATE)), dtype=np.float32), audio])
    with (
        torch.inference_mode(),
        torch.autocast("cpu", dtype=torch.bfloat16, enabled=bool(getattr(model, "_bf16", False))),
    ):
        feats, attention_mask = model._log_mel(audio)
        enc = m.encoder(input_features=feats, attention_mask=attention_mask).last_hidden_state
        frames_total = int(m._get_subsampling_output_length(attention_mask.sum(-1))[0])
        encp = m.encoder_projector(enc)[0]
        cfg = m.config
        blank, vocab_size = cfg.blank_token_id, cfg.vocab_size
        max_symbols = int(getattr(model, "_max_sym", 10) or 10)
        durations = list(model._durations)
        t = 0
        last = blank
        ids: list[int] = []
        scores: list[float] = []
        nsym = 0
        iterations = 0
        h = torch.zeros(m.decoder.lstm.num_layers, 1, m.decoder.lstm.hidden_size)
        c = torch.zeros_like(h)
        while t < frames_total and iterations < max_symbols * frames_total + 16:
            emb = m.decoder.embedding(torch.tensor([[last]]))
            out, (h2, c2) = m.decoder.lstm(emb, (h, c))
            dec = m.decoder.decoder_projector(out[0])
            logits = m.joint.head(m.joint.activation(encp[t][None] + dec))[0]
            token_logits = logits[:vocab_size].float()
            token = int(token_logits.argmax())
            probabilities = torch.softmax(token_logits, dim=-1)
            probability = float(probabilities[token].item())
            duration = int(durations[int(logits[vocab_size:].argmax())])
            iterations += 1
            if token == blank and duration == 0:
                duration = 1
            if token != blank:
                ids.append(token)
                scores.append(probability)
                last = token
                h, c = h2, c2
            if duration == 0:
                nsym += 1
                if nsym >= max_symbols:
                    duration = 1
                    nsym = 0
            else:
                nsym = 0
            t += duration
    _require_complete_decode(t, frames_total)
    return _text_and_min(model, ids, scores)


def _decode_with_scores(
    model: Any,
    audio: np.ndarray,
    fast_scorer: FastPathScorer | None = None,
) -> tuple[str, float | None]:
    pcm = np.ascontiguousarray(audio, dtype=np.float32).reshape(-1)
    if pcm.size == 0:
        return "", None
    chunk_samples = int(CHUNK_SECONDS * SAMPLE_RATE)
    texts: list[str] = []
    lowest: float | None = None
    for start in range(0, pcm.size, chunk_samples):
        chunk = pcm[start : start + chunk_samples]
        if fast_scorer is not None:
            text, score = _decode_fast_chunk(model, fast_scorer, chunk)
        else:
            text, score = _decode_chunk(model, chunk)
        if text:
            texts.append(text)
        if score is not None:
            lowest = score if lowest is None else min(lowest, score)
    return " ".join(texts).strip(), lowest


def _load_model() -> Any:
    from importlib.metadata import PackageNotFoundError, version

    try:
        installed = version("fermion-research")
    except PackageNotFoundError as exc:
        raise RuntimeError(
            "Phonon STT dependencies are missing. Install with: uv sync --locked --extra dev --extra phonon"
        ) from exc
    if installed != PINNED_FERMION_VERSION:
        raise RuntimeError(
            f"Phonon STT is pinned to fermion-research {PINNED_FERMION_VERSION}, found {installed}. "
            "Review daemon/stt/phonon_worker.py before upgrading."
        )
    try:
        import fermion
    except Exception as exc:
        raise RuntimeError(
            f"Phonon STT dependencies failed to import ({exc}). Install with: uv sync --locked --extra dev --extra phonon"
        ) from exc
    try:
        model = fermion.load_speech("phonon-2.5", quiet=True)
    except Exception as exc:
        raise RuntimeError(
            f"Phonon-2.5 model is not available in the local cache ({exc}). "
            "Run scripts/install-phonon-stt.ps1 after installing the phonon extra."
        ) from exc
    if getattr(model, "model", None) is None and not (
        getattr(model, "_ctdt", None) is not None and getattr(model, "_cenc", None) is not None
    ):
        raise RuntimeError("Phonon-2.5 loaded without a score-capable backend; token scores are unavailable")
    return model


def main() -> int:
    stdin = sys.stdin.buffer
    stdout = sys.stdout.buffer
    try:
        model = _load_model()
        fast_scorer = None
        if getattr(model, "model", None) is None:
            fast_scorer = FastPathScorer(model)
    except Exception as exc:
        _send(stdout, {"kind": "ready", "ok": False, "error": str(exc)})
        return 1
    tinylid: TinylidNative | None = None
    tinylid_error = ""
    try:
        tinylid = TinylidNative()
    except Exception as exc:
        tinylid_error = str(exc)
    _send(
        stdout,
        {
            "kind": "ready",
            "ok": True,
            "decoder": "owned-token-score-fast" if fast_scorer is not None else "owned-token-score-fp32",
            "tinylid": tinylid is not None,
            "tinylid_error": tinylid_error,
        },
    )
    trim_default = os.environ.get("OPENCODE_VOICE_PHONON_TRIM", "1") != "0"
    try:
        while True:
            request = _read_request(stdin)
            if request is None:
                break
            message, payload = request
            command = str(message.get("cmd") or "")
            request_id = message.get("request_id")

            def reply(fields: dict[str, Any]) -> None:
                _send(stdout, {"request_id": request_id, **fields})

            try:
                if command == "shutdown":
                    reply({"ok": True})
                    break
                if command == "identify":
                    if tinylid is None:
                        raise RuntimeError(tinylid_error or "tinylid is not installed")
                    audio = np.frombuffer(payload, dtype=np.float32)
                    candidates = [str(code) for code in (message.get("candidates") or [])]
                    scores = tinylid.identify(audio, candidates)
                    reply({"ok": True, "scores": scores})
                elif command == "transcribe":
                    audio = np.frombuffer(payload, dtype=np.float32)
                    decode_audio = audio
                    if tinylid is not None and trim_default:
                        speech = tinylid.extract_speech(audio)
                        if speech is not None and speech.size >= int(0.05 * SAMPLE_RATE):
                            decode_audio = speech
                    text, lowest = _decode_with_scores(model, decode_audio, fast_scorer)
                    reply(
                        {
                            "ok": True,
                            "text": text,
                            "min_word_probability": lowest,
                            "duration_s": round(audio.size / SAMPLE_RATE, 3),
                        }
                    )
                else:
                    raise RuntimeError(f"unknown sidecar command: {command}")
            except Exception as exc:
                reply({"ok": False, "error": str(exc)})
    finally:
        if tinylid is not None:
            tinylid.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
