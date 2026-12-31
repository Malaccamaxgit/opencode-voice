"""Test-only write audit for the Phonon sidecar process."""

import json
import os
import sys

_REPORT = os.environ.get("OPENCODE_VOICE_PRIVACY_REPORT", "")
_CONTROL = os.environ.get("OPENCODE_VOICE_PRIVACY_CONTROL", "")
_BUSY = False


def _record(event, args):
    global _BUSY
    if event != "open" or not _REPORT or _BUSY:
        return
    path, mode, flags = args
    writes = (isinstance(mode, str) and any(letter in mode for letter in "wax+")) or (
        isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT)
    )
    text_path = str(path)
    if not writes or text_path.lower() in ("nul", os.devnull) or os.path.abspath(text_path) == os.path.abspath(_REPORT):
        return
    _BUSY = True
    try:
        fd = os.open(_REPORT, os.O_WRONLY | os.O_CREAT | os.O_APPEND)
        os.write(fd, (json.dumps({"path": text_path}) + "\n").encode("utf-8"))
        os.close(fd)
    finally:
        _BUSY = False


if _REPORT:
    sys.addaudithook(_record)
    if _CONTROL:
        with open(_CONTROL, "wb") as handle:
            handle.write(b"x")
