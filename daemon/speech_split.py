"""Sentence and word splitting for low-latency speech synthesis."""

from __future__ import annotations

import re

SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")


def _split_long(sentence: str, limit: int) -> list[str]:
    parts: list[str] = []
    piece = ""
    for original in sentence.split(" "):
        word = original
        while len(word) > limit:
            if piece:
                parts.append(piece)
                piece = ""
            parts.append(word[:limit])
            word = word[limit:]
        if piece and len(piece) + 1 + len(word) > limit:
            parts.append(piece)
            piece = word
        else:
            piece = f"{piece} {word}".strip()
    if piece:
        parts.append(piece)
    return parts


def split_speech(text: str, max_chars: int = 220, first_chunk_chars: int = 90) -> list[str]:
    """Split cleaned prose into sentence chunks that synthesize quickly.

    The first chunk stays short so speech starts within the latency target.
    Later chunks may be larger because the previous chunk is already playing.
    """
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return []
    max_chars = max(1, int(max_chars))
    first_limit = max(1, min(first_chunk_chars, max_chars))
    sentences = [s.strip() for s in SENTENCE_RE.split(text) if s.strip()]
    units: list[str] = []
    for index, sentence in enumerate(sentences):
        limit = first_limit if index == 0 else max_chars
        if len(sentence) > limit:
            units.extend(_split_long(sentence, limit))
        else:
            units.append(sentence)
    chunks: list[str] = []
    buf = ""
    for unit in units:
        limit = first_limit if not chunks else max_chars
        if not buf:
            buf = unit
        elif len(buf) + 1 + len(unit) <= limit:
            buf = f"{buf} {unit}"
        else:
            chunks.append(buf)
            buf = unit
    if buf:
        chunks.append(buf)
    return chunks
