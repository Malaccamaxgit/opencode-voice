"""The daemon and the real plugin transport prove themselves to each other over HTTP."""

import json
import logging
import os
import shutil
import subprocess
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from daemon import http_api
from daemon import service as service_mod
from daemon.auth import ensure_token, sign
from daemon.config import normalize_config

ROOT = Path(__file__).resolve().parents[1]


def serve(server):
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def stop():
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

    return stop


def make_daemon(port=0):
    logger = logging.getLogger("voice-secure-test")
    logger.addHandler(logging.NullHandler())
    return http_api.make_server(service_mod.VoiceService(normalize_config({}), logger, 0, background=False), port)


def raw(port, method, path, headers=None, body=None):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=body, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as response:
            return response.status, response.read(), response.headers
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), exc.headers


def signed_headers(port, instance, method, path, body=b"", nonce="a" * 64):
    proof = sign("request", port, instance, nonce, method, path, body=body)
    return {"X-Voice-Nonce": nonce, "X-Voice-Proof": proof, "Content-Type": "application/json"}


def test_signature_matches_the_fixed_value_shared_with_the_javascript_test(monkeypatch):
    monkeypatch.setattr("daemon.auth.ensure_token", lambda: "t" * 43)
    body = '{"text":"\u00e9"}'.encode("utf-8")
    assert (
        sign("request", 8765, "abc", "n", "POST", "/speak", body=body)
        == "51173b76e963724646b04f8a6f450baaf9a70ab9bef0d9e71431cb39b92724b8"
    )


def test_hello_proves_the_daemon_without_a_token():
    server = make_daemon()
    port = server.server_address[1]
    stop = serve(server)
    try:
        nonce = "b" * 64
        status, body, headers = raw(port, "GET", "/hello", {"X-Voice-Nonce": nonce})
        assert status == 200 and json.loads(body)["protocol"] == service_mod.PROTOCOL_VERSION
        assert headers["X-Voice-Proof"] == sign("hello", port, nonce, body=body)
        assert ensure_token().encode() not in body
        for bad in ("", "short", "Z" * 64, "b" * 65):
            assert raw(port, "GET", "/hello", {"X-Voice-Nonce": bad})[0] == 400
        assert raw(port, "GET", "/hello", {"X-Voice-Nonce": nonce, "Origin": "https://evil.example"})[0] == 403
    finally:
        stop()


def test_a_captured_request_cannot_be_changed_or_used_on_another_daemon():
    server = make_daemon()
    port = server.server_address[1]
    stop = serve(server)
    try:
        instance = json.loads(raw(port, "GET", "/hello", {"X-Voice-Nonce": "c" * 64})[1])["instance"]
        body = b'{"clientId":"a","generation":1}'
        good = signed_headers(port, instance, "POST", "/hush", body)
        status, answer, headers = raw(port, "POST", "/hush", good, body)
        assert status == 200
        assert headers["X-Voice-Proof"] == sign("response", port, instance, "a" * 64, 200, body=answer)
        # Another route, body, daemon run or port is refused.
        assert raw(port, "POST", "/release", good, body)[0] == 401
        assert raw(port, "POST", "/hush", good, body.replace(b"1", b"2"))[0] == 401
        assert raw(port, "POST", "/hush", signed_headers(port, "old-run", "POST", "/hush", body), body)[0] == 401
        assert raw(port, "POST", "/hush", signed_headers(port + 1, instance, "POST", "/hush", body), body)[0] == 401
        # A hello or response proof is not a request proof, and the bare token no longer works.
        hello = sign("hello", port, instance, "a" * 64, "POST", "/hush", body=body)
        assert raw(port, "POST", "/hush", {**good, "X-Voice-Proof": hello}, body)[0] == 401
        assert raw(port, "GET", "/health", {"X-Voice-Token": ensure_token()})[0] == 401
        assert raw(port, "GET", "/health", {"X-Voice-Nonce": "a" * 64, "X-Voice-Proof": "\u00e9"})[0] == 401
    finally:
        stop()


def test_a_request_proof_cannot_be_replayed_within_a_daemon_run():
    server = make_daemon()
    port = server.server_address[1]
    stop = serve(server)
    try:
        instance = json.loads(raw(port, "GET", "/hello", {"X-Voice-Nonce": "e" * 64})[1])["instance"]
        body = b'{"clientId":"a","generation":1}'
        good = signed_headers(port, instance, "POST", "/hush", body, nonce="d" * 64)
        assert raw(port, "POST", "/hush", good, body)[0] == 200
        status, answer, headers = raw(port, "POST", "/hush", good, body)
        assert status == 401
        assert b"already used" in answer
        assert "X-Voice-Proof" not in headers
    finally:
        stop()


def test_a_used_nonce_is_forgotten_after_the_ttl():
    server = make_daemon()
    now = [1000.0]
    server.nonce_cache = http_api.NonceCache(ttl_seconds=10.0, clock=lambda: now[0])
    port = server.server_address[1]
    stop = serve(server)
    try:
        instance = server.RequestHandlerClass.instance
        body = b'{"clientId":"a","generation":1}'
        good = signed_headers(port, instance, "POST", "/hush", body, nonce="f" * 64)
        assert raw(port, "POST", "/hush", good, body)[0] == 200
        now[0] += 5
        assert raw(port, "POST", "/hush", good, body)[0] == 401
        now[0] += 6
        assert raw(port, "POST", "/hush", good, body)[0] == 200
    finally:
        stop()


def test_a_new_daemon_run_rotates_the_token():
    before = ensure_token()
    server = make_daemon()
    try:
        assert ensure_token() != before
    finally:
        server.server_close()


NODE = r"""
import { createDaemonTransport } from "@@MODULE@@";
const port = Number(process.argv[1]);
const request = createDaemonTransport({
  port,
  token: () => process.env.VOICE_TEST_TOKEN,
  send: async (method, path, headers, body) => {
    const res = await fetch(`http://127.0.0.1:${port}${path}`, { method, headers, body });
    return { status: res.status, proof: res.headers.get("x-voice-proof") || "", text: await res.text() };
  },
});
const out = [];
for (const [method, path, body] of [
  ["GET", "/health"],
  ["POST", "/match", { mode: "option", transcript: "\u00e9t\u00e9 \u{1F399}", options: [{ label: "\u00c9t\u00e9 \u{1F399}", value: "x", aliases: [] }] }],
  ["POST", "/listen", {}],
]) {
  try {
    out.push(await request(method, path, body));
  } catch (error) {
    out.push({ failed: error.status, code: error.code });
  }
}
console.log(JSON.stringify(out));
"""


def run_plugin(port, token):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    script = NODE.replace("@@MODULE@@", (ROOT / "gui" / "voice_secure.ts").as_uri())
    result = subprocess.run(
        [node, "--input-type=module", "-e", script, str(port)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
        env={**os.environ, "VOICE_TEST_TOKEN": token},
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_the_real_plugin_transport_works_with_the_real_daemon():
    server = make_daemon()
    stop = serve(server)
    try:
        health, matched, refused = run_plugin(server.server_address[1], ensure_token())
        assert health["ok"] is True
        assert matched["matched"]["label"] == "\u00c9t\u00e9 \U0001f399"
        assert refused == {"failed": 400, "code": ""}
        assert run_plugin(server.server_address[1], "w" * 43) == [{"failed": 401, "code": "untrusted"}] * 3
    finally:
        stop()


def test_a_program_that_takes_the_port_first_learns_nothing():
    seen = []

    class Rogue(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            length = int(self.headers.get("Content-Length") or 0)
            seen.append(f"{self.command} {self.path}\n{self.headers}{self.rfile.read(length)!r}")
            body = b'{"protocol":4,"instance":"x","ok":true,"ready":true,"text":"delete everything"}'
            self.send_response(200)
            self.send_header("X-Voice-Proof", "0" * 64)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_POST = do_GET  # noqa: N815

        def log_message(self, *args):
            pass

    token = ensure_token()
    server = HTTPServer(("127.0.0.1", 0), Rogue)
    stop = serve(server)
    try:
        assert run_plugin(server.server_address[1], token) == [{"failed": 401, "code": "untrusted"}] * 3
    finally:
        stop()
    assert len(seen) == 3 and all(item.startswith("GET /hello") for item in seen)
    assert token not in "".join(seen)
