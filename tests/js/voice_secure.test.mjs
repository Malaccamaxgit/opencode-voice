import test from "node:test";
import assert from "node:assert/strict";
import { createHash, createHmac } from "node:crypto";
import { createDaemonTransport, hmacHex, sign } from "../../gui/voice_secure.ts";

const TOKEN = "t".repeat(43);
const PORT = 8765;

test("the written-out HMAC-SHA256 equals node:crypto", () => {
  const samples = ["", "abc", "Arrête la voix \u{1F399}", "lone \ud800 surrogate"];
  for (let length = 50; length < 135; length += 1) samples.push("x".repeat(length));
  samples.push("é".repeat(70000));
  for (const key of ["k", TOKEN, "long".repeat(40)]) {
    for (const text of samples) assert.equal(hmacHex(key, text), createHmac("sha256", key).update(text).digest("hex"));
  }
});

test("the signature matches the fixed value shared with the Python test", () => {
  assert.equal(
    sign(TOKEN, "request", [8765, "abc", "n", "POST", "/speak"], '{"text":"é"}'),
    createHmac("sha256", TOKEN)
      .update(`opencode-voice/4\nrequest\n8765\nabc\nn\nPOST\n/speak\n${createHash("sha256").update('{"text":"é"}').digest("hex")}`)
      .digest("hex"),
  );
  assert.equal(sign(TOKEN, "request", [8765, "abc", "n", "POST", "/speak"], '{"text":"é"}'), "51173b76e963724646b04f8a6f450baaf9a70ab9bef0d9e71431cb39b92724b8");
});

/** A daemon that answers correctly, except for what `change` replaces. */
function fakeDaemon(change = {}) {
  const sent = [];
  const send = async (method, path, headers, body) => {
    sent.push({ method, path, headers, body });
    const nonce = headers["X-Voice-Nonce"];
    if (path === "/hello") {
      const text = JSON.stringify({ protocol: 4, instance: "one" });
      return { status: 200, text, proof: sign(TOKEN, "hello", [PORT, nonce], text), ...change.hello };
    }
    const status = change.status || 200;
    const text = JSON.stringify(change.data || { ok: true });
    return { status, text, proof: sign(TOKEN, "response", [PORT, "one", nonce, status], text), ...change.reply };
  };
  return { sent, request: createDaemonTransport({ port: PORT, token: () => TOKEN, send }) };
}

test("a proven daemon gets a signed request, and the token is never sent", async () => {
  const daemon = fakeDaemon();
  assert.deepEqual(await daemon.request("POST", "/speak", { text: "Bonjour" }), { ok: true });
  assert.deepEqual(daemon.sent.map((item) => item.path), ["/hello", "/speak"]);
  assert.equal(JSON.stringify(daemon.sent).includes(TOKEN), false);
  await daemon.request("GET", "/health");
  assert.notEqual(daemon.sent[0].headers["X-Voice-Nonce"], daemon.sent[2].headers["X-Voice-Nonce"]);
});

for (const [name, hello] of [
  ["no proof", { proof: "" }],
  ["a wrong proof", { proof: "0".repeat(64) }],
  ["a changed body", { text: '{"protocol":4,"instance":"two"}' }],
  ["an old daemon", { status: 401, text: '{"error":"missing or invalid voice client token"}', proof: "" }],
]) {
  test(`a program answering hello with ${name} never receives the request`, async () => {
    const daemon = fakeDaemon({ hello });
    await assert.rejects(daemon.request("POST", "/speak", { text: "private answer" }), { code: "untrusted", status: 401 });
    assert.deepEqual(daemon.sent.map((item) => item.path), ["/hello"]);
  });
}

test("a forged or altered answer is refused", async () => {
  for (const reply of [{ proof: "" }, { text: '{"text":"rm -rf"}' }, { status: 201 }]) {
    await assert.rejects(fakeDaemon({ reply }).request("POST", "/listen", {}), { code: "untrusted" });
  }
});

test("a signed error keeps its status and code", async () => {
  const daemon = fakeDaemon({ status: 409, data: { error: "another window is using voice", code: "not_owner" } });
  await assert.rejects(daemon.request("POST", "/listen", {}), { status: 409, code: "not_owner", message: "another window is using voice" });
});
