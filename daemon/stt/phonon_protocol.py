"""Bounds shared by the Phonon sidecar parent and worker."""

from typing import Any

MAX_REQUEST_HEADER_BYTES = 64 * 1024
MAX_RESPONSE_HEADER_BYTES = 1024 * 1024
# 180 seconds of 16 kHz float32 mono audio is 11,520,000 bytes. Keep framing headroom.
MAX_AUDIO_PAYLOAD_BYTES = 16 * 1024 * 1024


def _read_exact(stream: Any, size: int) -> bytes:
    chunks = []
    remaining = size
    while remaining > 0:
        chunk = stream.read(remaining)
        if not chunk:
            break
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)
