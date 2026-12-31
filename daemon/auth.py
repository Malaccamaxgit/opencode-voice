"""Per-install client token, and the proofs made with it. The token itself is never sent.

gui/voice_secure.ts is the other half. The token file and its folder get an
owner-only ACL on Windows and mode 0600 on POSIX.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import sys
import tempfile
import time
from pathlib import Path

from . import win_acl
from .paths import config_dir

TOKEN_FILENAME = "client-token"
MIN_TOKEN_LENGTH = 32
PROOF_LABEL = "opencode-voice/4"


class AuthError(RuntimeError):
    pass


def token_path() -> Path:
    return config_dir() / TOKEN_FILENAME


def _valid(token: str) -> bool:
    return len(token) >= MIN_TOKEN_LENGTH and all(character not in " \t\r\n" for character in token)


def _protect(path: Path) -> None:
    try:
        win_acl.protect_path(path)
    except OSError as exc:
        raise AuthError(f"cannot restrict access to {path}: {exc}") from exc


def _prepare_dir() -> None:
    path = token_path().parent
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise AuthError(f"cannot create client token folder {path}: {exc}") from exc
    _protect(path)


def ensure_token() -> str:
    path = token_path()
    _prepare_dir()
    try:
        token = secrets.token_urlsafe(32)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        try:
            fd = os.open(str(path), flags, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(fd, "w", encoding="ascii", newline="\n") as handle:
                handle.write(token + "\n")
                handle.flush()
                os.fsync(handle.fileno())
            _protect(path)
            return token
    except OSError as exc:
        raise AuthError(f"cannot create client token {path}: {exc}") from exc
    _protect(path)
    try:
        token = path.read_text(encoding="ascii").strip()
        # Another process may have created the file and not written it yet.
        for _attempt in range(20):
            if token:
                break
            time.sleep(0.05)
            token = path.read_text(encoding="ascii").strip()
    except OSError as exc:
        raise AuthError(f"cannot read client token {path}: {exc}") from exc
    if not _valid(token):
        raise AuthError(f"client token {path} is empty or invalid. Delete it and restart the daemon.")
    return token


def rotate_token() -> None:
    """Replace the token atomically with a new random value."""
    path = token_path()
    _prepare_dir()
    token = secrets.token_urlsafe(32)
    temp_path: Path | None = None
    try:
        fd, temp_name = tempfile.mkstemp(prefix=".client-token-", dir=str(path.parent))
        temp_path = Path(temp_name)
        with os.fdopen(fd, "w", encoding="ascii", newline="\n") as handle:
            handle.write(token + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        _protect(temp_path)
        os.replace(temp_path, path)
        temp_path = None
        _protect(path)
    except OSError as exc:
        raise AuthError(f"cannot rotate client token {path}: {exc}") from exc
    finally:
        if temp_path is not None:
            try:
                temp_path.unlink()
            except OSError:
                pass


def sign(purpose: str, *fields: str | int, body: bytes = b"") -> str:
    """HMAC of one message. `purpose` keeps a hello, a request and a response apart."""
    message = "\n".join([PROOF_LABEL, purpose, *map(str, fields), hashlib.sha256(body).hexdigest()])
    return hmac.new(ensure_token().encode("utf-8"), message.encode("utf-8"), hashlib.sha256).hexdigest()


def proof_matches(candidate: str, purpose: str, *fields: str | int, body: bytes = b"") -> bool:
    try:
        expected = sign(purpose, *fields, body=body)
    except AuthError:
        return False
    return hmac.compare_digest(candidate.encode("utf-8"), expected.encode("utf-8"))


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        if args == ["--rotate"]:
            rotate_token()
            print("rotated")
            return 0
        if args:
            print("usage: python -m daemon.auth [--rotate]", file=sys.stderr)
            return 2
        print(ensure_token())
    except AuthError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
