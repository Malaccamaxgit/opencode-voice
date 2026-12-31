"""Localhost HTTP API: request guards, routes and the server."""

from __future__ import annotations

import json
import logging
import re
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING, Any, Callable
from urllib.parse import urlparse

from . import __version__
from .auth import AuthError, proof_matches, rotate_token, sign
from .errors import ConflictError, ServiceUnavailable
from .service import PROTOCOL_VERSION

if TYPE_CHECKING:
    from .service import VoiceService

NONCE_RE = re.compile(r"[0-9a-f]{64}")
MAX_BODY_BYTES = 2_000_000
NONCE_TTL_SECONDS = 15 * 60
NONCE_MAX_ENTRIES = 65536


class NonceCache:
    """Remember used request nonces so a captured proof cannot be replayed."""

    def __init__(
        self,
        ttl_seconds: float = NONCE_TTL_SECONDS,
        max_entries: int = NONCE_MAX_ENTRIES,
        clock=time.monotonic,
    ):
        self.ttl_seconds = float(ttl_seconds)
        self.max_entries = int(max_entries)
        self.clock = clock
        self._lock = threading.Lock()
        self._seen: dict[str, float] = {}

    def claim(self, nonce: str) -> bool:
        now = self.clock()
        with self._lock:
            cutoff = now - self.ttl_seconds
            while self._seen:
                oldest_nonce, seen_at = next(iter(self._seen.items()))
                if seen_at <= cutoff:
                    del self._seen[oldest_nonce]
                else:
                    break
            if nonce in self._seen:
                return False
            if len(self._seen) >= self.max_entries:
                raise ServiceUnavailable("too many requests")
            self._seen[nonce] = now
            return True


class VoiceHandler(BaseHTTPRequestHandler):
    service: VoiceService  # set on the subclass created by make_server
    instance: str  # random for each daemon run, so a captured request dies with that run
    nonce = ""  # set once the request is proven; the answer is then signed
    raw_body = b""
    timeout = 30
    server_version = f"opencode-voice/{__version__}"

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        if self.service.logger.isEnabledFor(logging.DEBUG):
            self.service.logger.debug("http %s - %s", self.address_string(), fmt % args)

    def _send(self, status: int, payload: dict[str, Any], proof: str = "") -> None:
        # ASCII only, so the text a plugin reads has exactly the bytes that were signed.
        body = json.dumps(payload).encode("ascii")
        if self.nonce:
            port = self.server.server_address[1]
            proof = sign("response", port, self.instance, self.nonce, status, body=body)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if proof:
            self.send_header("X-Voice-Proof", proof)
        self.end_headers()
        try:
            self.wfile.write(body)
        except ConnectionError:
            pass

    def _json_body(self) -> dict[str, Any]:
        if not self.raw_body:
            return {}
        try:
            data = json.loads(self.raw_body.decode("utf-8"))
        except Exception as exc:
            raise ValueError(f"invalid JSON body: {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError("JSON body must be an object")
        return data

    def _discard_request_body(self) -> None:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if 0 < length <= MAX_BODY_BYTES:
            try:
                self.rfile.read(length)
            except Exception:
                self.close_connection = True
        elif length > MAX_BODY_BYTES or length < 0:
            self.close_connection = True

    def _guard(self, method: str, hello: bool = False) -> bool:
        """Reject untrusted hosts, browser origins, non-JSON posts, and requests without a proof."""

        def reject(status: int, error: str) -> bool:
            if method == "POST":
                self._discard_request_body()
            self._send(status, {"error": error})
            return False

        port = int(self.server.server_address[1])
        allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}
        host = str(self.headers.get("Host") or "").strip().lower()
        if host not in allowed:
            return reject(403, "unexpected Host header")
        origin = str(self.headers.get("Origin") or "").strip().lower()
        if origin and origin not in {f"http://{item}" for item in allowed}:
            return reject(403, "unexpected Origin header")
        if method == "POST":
            content_type = str(self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
            if content_type != "application/json":
                return reject(415, "Content-Type must be application/json")
        if hello:
            return True
        nonce = str(self.headers.get("X-Voice-Nonce") or "")
        proof = str(self.headers.get("X-Voice-Proof") or "")
        denied = "missing or invalid voice client proof"
        if not NONCE_RE.fullmatch(nonce) or not proof:
            return reject(401, denied)
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if not 0 <= length <= MAX_BODY_BYTES:
            return reject(400, "invalid request body length")
        self.raw_body = self.rfile.read(length)
        if not proof_matches(proof, "request", port, self.instance, nonce, method, self.path, body=self.raw_body):
            self._send(401, {"error": denied})
            return False
        try:
            claimed = self.server.nonce_cache.claim(nonce)
        except ServiceUnavailable as exc:
            self._send(503, {"error": str(exc)})
            return False
        if not claimed:
            self._send(401, {"error": "voice client proof already used"})
            return False
        self.nonce = nonce
        return True

    def _dispatch(self, handler: Callable[[], None]) -> None:
        try:
            handler()
        except ConflictError as exc:
            self._send(409, {"error": str(exc), "code": exc.code})
        except ServiceUnavailable as exc:
            self._send(503, {"error": str(exc)})
        except ValueError as exc:
            self._send(400, {"error": str(exc)})
        except Exception as exc:
            # Type and route only. An exception message can hold transcript or answer text.
            self.service.logger.error(
                "unhandled error: method=%s route=%s type=%s",
                self.command,
                urlparse(self.path).path,
                type(exc).__name__,
            )
            self._send(500, {"error": str(exc)})

    def _hello(self) -> None:
        """Prove to a plugin that this daemon knows the token, before the plugin sends anything."""
        if not self._guard("GET", hello=True):
            return
        nonce = str(self.headers.get("X-Voice-Nonce") or "")
        if not NONCE_RE.fullmatch(nonce):
            self._send(400, {"error": "a 64 character hex nonce is required"})
            return
        payload = {"protocol": PROTOCOL_VERSION, "instance": self.instance}
        port = self.server.server_address[1]
        self._send(200, payload, sign("hello", port, nonce, body=json.dumps(payload).encode("ascii")))

    def do_OPTIONS(self) -> None:  # noqa: N802
        self._send(405, {"error": "method not allowed"})

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/hello":
            self._hello()
            return
        if not self._guard("GET"):
            return
        path = urlparse(self.path).path.rstrip("/") or "/"
        svc = self.service

        def handle() -> None:
            if path == "/health":
                self._send(200, svc.health())
            elif path == "/config":
                self._send(200, {"config": svc.get_config()})
            elif path == "/devices":
                self._send(200, svc.devices())
            elif path == "/voices":
                self._send(200, svc.voices())
            elif path == "/engines":
                self._send(200, svc.engines())
            else:
                self._send(404, {"error": f"unknown route GET {path}"})

        self._dispatch(handle)

    def do_POST(self) -> None:  # noqa: N802
        if not self._guard("POST"):
            return
        path = urlparse(self.path).path.rstrip("/") or "/"
        svc = self.service

        def owner_from(body: dict[str, Any]) -> dict[str, Any]:
            return svc.coerce_owner({"clientId": body.get("clientId"), "generation": body.get("generation")})

        def handle() -> None:
            if path == "/listen":
                body = self._json_body()
                wake_gate = body.get("wake_gate") is not False
                start_timeout_ms = body.get("start_timeout_ms")
                if start_timeout_ms is not None and (
                    isinstance(start_timeout_ms, bool)
                    or not isinstance(start_timeout_ms, int)
                    or not 5000 <= start_timeout_ms <= 60000
                ):
                    raise ValueError("start_timeout_ms must be an integer from 5000 to 60000")
                self._send(
                    200,
                    svc.listen(
                        owner_from(body),
                        wake_gate=wake_gate,
                        overrides=body.get("overrides"),
                        start_timeout_ms=start_timeout_ms,
                    ),
                )
            elif path == "/beep":
                body = self._json_body()
                self._send(200, svc.beep(owner_from(body)))
            elif path == "/claim":
                body = self._json_body()
                self._send(200, svc.claim(owner_from(body)))
            elif path == "/hush":
                body = self._json_body()
                self._send(200, svc.hush(owner_from(body)))
            elif path == "/release":
                body = self._json_body()
                self._send(200, svc.release(owner_from(body)))
            elif path == "/speak":
                body = self._json_body()
                text = body.get("text")
                if not isinstance(text, str):
                    self._send(400, {"error": "text is required"})
                    return
                language = body.get("language")
                if language is not None and not isinstance(language, str):
                    self._send(400, {"error": "language must be a string"})
                    return
                watch_stop = body.get("watch_stop") is True
                self._send(
                    200,
                    svc.speak(
                        text,
                        language=language,
                        owner=owner_from(body),
                        watch_stop=watch_stop,
                        overrides=body.get("overrides"),
                    ),
                )
            elif path == "/config":
                body = self._json_body()
                self._send(200, {"config": svc.update_config(body)})
            elif path == "/config/startup":
                body = self._json_body()
                self._send(200, svc.persist_startup_config(body))
            elif path == "/config/transaction":
                body = self._json_body()
                self._send(200, svc.apply_config_transaction(body.get("live"), body.get("startup")))
            elif path == "/match":
                body = self._json_body()
                self._send(200, svc.match(body))
            else:
                self._send(404, {"error": f"unknown route POST {path}"})

        self._dispatch(handle)


class VoiceServer(ThreadingHTTPServer):
    # On Windows, SO_REUSEADDR lets two daemons share one port. Refuse that.
    allow_reuse_address = False
    daemon_threads = True

    def __init__(self, *args: Any, **kwargs: Any):
        self.nonce_cache = NonceCache()
        super().__init__(*args, **kwargs)

    def server_bind(self) -> None:
        # No other program may bind this port beside the daemon.
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def make_server(service: VoiceService, port: int) -> ThreadingHTTPServer:
    handler = type("BoundVoiceHandler", (VoiceHandler,), {"service": service, "instance": secrets.token_hex(16)})
    server = VoiceServer(("127.0.0.1", port), handler)
    try:
        # A new daemon run starts with a new token. Running shells re-read it on a 401 retry.
        rotate_token()
    except AuthError:
        server.server_close()
        raise
    service.server = server
    return server
