// Mutual proof between the plugins and the voice daemon. The client token never leaves this
// window: each side sends an HMAC made with it. A program that takes the daemon port first
// therefore learns nothing it can use, and cannot fake an answer.
// The Desktop runtime has no crypto and no TextEncoder, so SHA-256 is written out here.
// tests/js/voice_secure.test.mjs compares it with node:crypto. daemon/auth.py is the other half.

const LABEL = "opencode-voice/4";
const HELLO_TIMEOUT_MS = 5000;

const K = new Uint32Array(64);
const H0 = new Uint32Array(8);
(function fillConstants() {
  // First 32 bits of the fractional parts of the cube and square roots of the first primes.
  const fraction = (value: number) => ((value - Math.floor(value)) * 0x100000000) >>> 0;
  let count = 0;
  for (let candidate = 2; count < 64; candidate += 1) {
    let prime = true;
    for (let divisor = 2; divisor * divisor <= candidate; divisor += 1) if (candidate % divisor === 0) prime = false;
    if (!prime) continue;
    if (count < 8) H0[count] = fraction(Math.sqrt(candidate));
    K[count] = fraction(Math.cbrt(candidate));
    count += 1;
  }
})();

function utf8(text: string): Uint8Array {
  const out: number[] = [];
  for (const character of text) {
    let code = character.codePointAt(0)!;
    if (code >= 0xd800 && code <= 0xdfff) code = 0xfffd; // a lone surrogate, as TextEncoder does
    if (code < 0x80) out.push(code);
    else if (code < 0x800) out.push(0xc0 | (code >> 6), 0x80 | (code & 63));
    else if (code < 0x10000) out.push(0xe0 | (code >> 12), 0x80 | ((code >> 6) & 63), 0x80 | (code & 63));
    else out.push(0xf0 | (code >> 18), 0x80 | ((code >> 12) & 63), 0x80 | ((code >> 6) & 63), 0x80 | (code & 63));
  }
  return Uint8Array.from(out);
}

function sha256(data: Uint8Array): Uint8Array {
  const padded = new Uint8Array(Math.ceil((data.length + 9) / 64) * 64);
  padded.set(data);
  padded[data.length] = 0x80;
  const view = new DataView(padded.buffer);
  view.setUint32(padded.length - 8, Math.floor(data.length / 0x20000000));
  view.setUint32(padded.length - 4, (data.length << 3) >>> 0);
  const hash = Uint32Array.from(H0);
  const w = new Uint32Array(64);
  const rotate = (value: number, bits: number) => (value >>> bits) | (value << (32 - bits));
  for (let offset = 0; offset < padded.length; offset += 64) {
    for (let i = 0; i < 16; i += 1) w[i] = view.getUint32(offset + i * 4);
    for (let i = 16; i < 64; i += 1) {
      const s0 = rotate(w[i - 15], 7) ^ rotate(w[i - 15], 18) ^ (w[i - 15] >>> 3);
      const s1 = rotate(w[i - 2], 17) ^ rotate(w[i - 2], 19) ^ (w[i - 2] >>> 10);
      w[i] = w[i - 16] + s0 + w[i - 7] + s1;
    }
    let [a, b, c, d, e, f, g, h] = hash;
    for (let i = 0; i < 64; i += 1) {
      const s1 = rotate(e, 6) ^ rotate(e, 11) ^ rotate(e, 25);
      const t1 = (h + s1 + ((e & f) ^ (~e & g)) + K[i] + w[i]) | 0;
      const s0 = rotate(a, 2) ^ rotate(a, 13) ^ rotate(a, 22);
      const t2 = (s0 + ((a & b) ^ (a & c) ^ (b & c))) | 0;
      h = g;
      g = f;
      f = e;
      e = (d + t1) | 0;
      d = c;
      c = b;
      b = a;
      a = (t1 + t2) | 0;
    }
    [a, b, c, d, e, f, g, h].forEach((value, i) => {
      hash[i] += value;
    });
  }
  const out = new Uint8Array(32);
  hash.forEach((value, i) => new DataView(out.buffer).setUint32(i * 4, value));
  return out;
}

const hex = (bytes: Uint8Array): string => Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");

function hmacHex(key: string, message: string): string {
  let keyBytes = utf8(key);
  if (keyBytes.length > 64) keyBytes = sha256(keyBytes);
  const body = utf8(message);
  const inner = new Uint8Array(64 + body.length).fill(0x36, 0, 64);
  const outer = new Uint8Array(96).fill(0x5c, 0, 64);
  keyBytes.forEach((byte, i) => {
    inner[i] ^= byte;
    outer[i] ^= byte;
  });
  inner.set(body, 64);
  outer.set(sha256(inner), 64);
  return hex(sha256(outer));
}

/** The same value as daemon/auth.py sign(). Fields never contain a line break. */
function sign(token: string, purpose: string, fields: Array<string | number>, body: string): string {
  return hmacHex(token, [LABEL, purpose, ...fields, hex(sha256(utf8(body)))].join("\n"));
}

function sameText(left: string, right: string): boolean {
  if (left.length !== right.length) return false;
  let difference = 0;
  for (let i = 0; i < left.length; i += 1) difference |= left.charCodeAt(i) ^ right.charCodeAt(i);
  return difference === 0;
}

interface DaemonReply {
  status: number;
  /** The X-Voice-Proof header, or an empty string. */
  proof: string;
  text: string;
}

interface TransportHost {
  port: number;
  token(): string | Promise<string>;
  /** Sends one HTTP request. Rejects only when nothing answered. */
  send(method: "GET" | "POST", path: string, headers: Record<string, string>, body: string | undefined, timeoutMs?: number): Promise<DaemonReply>;
}

let nonceCount = 0;

// Keyed with the token, so a nonce is unpredictable even where Math.random is weak.
function newNonce(token: string): string {
  nonceCount += 1;
  return hmacHex(token, `${LABEL}\nnonce\n${Date.now()}\n${nonceCount}\n${Math.random()}\n${Math.random()}`);
}

function untrusted(phase: "hello" | "response"): Error {
  return Object.assign(new Error("the program on the voice port could not prove it is this voice daemon"), {
    code: "untrusted",
    status: 401,
    phase,
  });
}

function decode(text: string): Record<string, unknown> {
  try {
    const value: unknown = JSON.parse(text);
    return value && typeof value === "object" ? (value as Record<string, unknown>) : {};
  } catch {
    return {};
  }
}

/** Every call first makes the daemon prove itself, and only then sends the request. */
function createDaemonTransport(host: TransportHost) {
  return async function request(method: "GET" | "POST", path: string, body: unknown, timeoutMs?: number): Promise<Record<string, unknown>> {
    const token = await host.token();
    const nonce = newNonce(token);
    const helloTimeout = Math.min(timeoutMs || HELLO_TIMEOUT_MS, HELLO_TIMEOUT_MS);
    const hello = await host.send("GET", "/hello", { "X-Voice-Nonce": nonce }, undefined, helloTimeout);
    if (hello.status !== 200 || !sameText(hello.proof, sign(token, "hello", [host.port, nonce], hello.text))) {
      throw untrusted("hello");
    }
    const instance = String(decode(hello.text).instance || "");

    const text = method === "POST" ? JSON.stringify(body || {}) : "";
    const headers: Record<string, string> = {
      "X-Voice-Nonce": nonce,
      "X-Voice-Proof": sign(token, "request", [host.port, instance, nonce, method, path], text),
    };
    if (method === "POST") headers["Content-Type"] = "application/json";
    const reply = await host.send(method, path, headers, method === "POST" ? text : undefined, timeoutMs);
    if (!sameText(reply.proof, sign(token, "response", [host.port, instance, nonce, reply.status], reply.text))) {
      throw untrusted("response");
    }
    const data = decode(reply.text);
    if (reply.status < 200 || reply.status > 299) {
      throw Object.assign(new Error(String(data.error || `HTTP ${reply.status}`).slice(0, 300)), {
        code: String(data.code || ""),
        status: reply.status,
        phase: "http",
      });
    }
    return data;
  };
}

export { createDaemonTransport, hmacHex, sign };
