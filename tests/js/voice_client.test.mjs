import test from "node:test";
import assert from "node:assert/strict";
import {
  createVoiceClient,
  doctorLines,
  formatBytes,
  speedChoiceValue,
  speedLabel,
  speedOptions,
} from "../../gui/voice_client.ts";
import { shorten } from "../../gui/voice_text.ts";

function health(overrides = {}) {
  return {
    ok: true,
    protocol: 7,
    ready: true,
    finished: true,
    stt_ready: true,
    tts_ready: true,
    ...overrides,
  };
}

function idleHost(overrides = {}) {
  return {
    base: "http://127.0.0.1:8765",
    async request() {
      throw new Error("unexpected daemon request");
    },
    async spawnDaemon() {},
    async sleep() {},
    async readToken() {
      return "token";
    },
    toast() {},
    trace() {},
    ...overrides,
  };
}

test("starts the daemon once and accepts an already running one", async () => {
  let up = false;
  let spawns = 0;
  const client = createVoiceClient(
    idleHost({
      async request(method, path) {
        if (!up) throw new Error("connect ECONNREFUSED");
        if (path === "/health") return health();
        throw new Error("unexpected " + path);
      },
      async spawnDaemon() {
        spawns += 1;
        up = true;
      },
      isBusy: () => true,
      setStatus() {},
    }),
  );
  assert.equal(await client.ensureDaemon(), true);
  assert.equal(spawns, 1);
  assert.equal(await client.ensureDaemonUp(), true);
  assert.equal(spawns, 1);
});

test("a model failure is reported and stops before the models are ready", async () => {
  const toasts = [];
  const statuses = [];
  const error = "TTS load failed: Phonon model is missing";
  const client = createVoiceClient(
    idleHost({
      async request(method, path) {
        if (path === "/health") {
          return health({ ready: false, finished: true, tts_ready: false, tts_error: error });
        }
        throw new Error("unexpected " + path);
      },
      isBusy: () => true,
      setStatus(next, detail) {
        statuses.push({ next, detail });
      },
      toast(message, variant) {
        toasts.push({ message, variant });
      },
    }),
  );
  assert.equal(await client.ensureDaemon(), false);
  assert.ok(toasts.some((item) => item.variant === "error" && /Voice models failed/.test(item.message)));
  assert.ok(toasts.some((item) => item.message.includes("Phonon model is missing")));
  assert.deepEqual(statuses.at(-1), { next: "error", detail: shorten(error, 60) });
});

test("a 401 response refreshes the token and retries once", async () => {
  const seen = [];
  const tokens = [];
  const client = createVoiceClient(
    idleHost({
      async request(method, path, body, timeoutMs) {
        seen.push({ method, path, body, timeoutMs });
        if (seen.length === 1) {
          throw Object.assign(new Error("missing or invalid voice client token"), { status: 401 });
        }
        return { config: { autoSend: true } };
      },
      async readToken(refresh) {
        tokens.push(Boolean(refresh));
        return "token";
      },
    }),
  );
  assert.equal(await client.shouldAutoSend(), true);
  assert.equal(seen.length, 2);
  assert.equal(seen[0].path, "/config");
  assert.deepEqual(tokens, [true]);
});

test("a response-proof failure never replays a completed POST", async () => {
  const seen = [];
  const client = createVoiceClient(
    idleHost({
      async request(method, path, body, timeoutMs) {
        seen.push({ method, path, body, timeoutMs });
        throw Object.assign(new Error("response proof failed"), {
          status: 401,
          code: "untrusted",
          phase: "response",
        });
      },
    }),
  );
  await assert.rejects(() => client.listen({ clientId: "c", generation: 1 }), /response proof failed/);
  assert.equal(seen.length, 1);
  assert.equal(seen[0].path, "/listen");
});

test("a disposed output test never starts playback", async () => {
  const paths = [];
  const client = createVoiceClient(
    idleHost({
      async request(method, path) {
        paths.push(path);
        if (path === "/config") return { config: { languages: ["en"] } };
        throw new Error("playback must not start");
      },
    }),
  );
  await client.outputTest("desktop-1", () => true);
  assert.deepEqual(paths, ["/config"]);
});

test("an answer on page 3 is found by following the cursor", async () => {
  const cursors = [];
  const message = (id, type, extra = {}) => ({ id, type, ...extra });
  const pages = {
    "": { data: [message("a9", "assistant", { finish: "tool-calls", content: [] })], next: "cursor-2" },
    "cursor-2": { data: [message("a8", "assistant", { finish: "tool-calls", content: [] })], next: "cursor-3" },
    "cursor-3": {
      data: [
        message("a2", "assistant", { finish: "stop", content: [{ type: "text", text: "Deep answer." }] }),
        message("u1", "user", { text: "voice prompt" }),
        message("a0", "assistant", { finish: "stop", content: [{ type: "text", text: "Old answer." }] }),
        message("u0", "user", { text: "old prompt" }),
      ],
      next: "cursor-4",
    },
    "cursor-4": { data: [message("z", "assistant", { finish: "stop", content: [] })], next: "" },
  };
  const client = createVoiceClient(
    idleHost({
      async listMessages(session, cursor) {
        cursors.push(cursor);
        return pages[cursor];
      },
    }),
  );
  const turn = { promptId: "u1", text: "voice prompt", baselineIds: ["u0", "a0"], sent: true };
  assert.equal(await client.fetchAnswer({ id: "ses_test" }, turn), "Deep answer.");
  assert.deepEqual(cursors, ["", "cursor-2", "cursor-3"]);
});

test("an unreadable config fails closed to review", async () => {
  const traces = [];
  const client = createVoiceClient(
    idleHost({
      trace(event, detail) {
        traces.push({ event, detail });
      },
    }),
  );
  assert.equal(await client.shouldAutoSend(), false);
  assert.ok(traces.some((item) => item.event === "autosend-config-fail"));
});

test("only an explicit true sends voice prompts automatically", async () => {
  for (const [value, expected] of [
    [true, true],
    [false, false],
    ["true", false],
    [undefined, false],
  ]) {
    const client = createVoiceClient(
      idleHost({
        async request() {
          return { config: { autoSend: value } };
        },
      }),
    );
    assert.equal(await client.shouldAutoSend(), expected, String(value));
  }
});

test("speech rewrite is on unless the config explicitly disables it", async () => {
  for (const [value, expected] of [
    [true, true],
    [false, false],
    ["false", true],
    [undefined, true],
  ]) {
    const client = createVoiceClient(
      idleHost({
        async request() {
          return { config: { speechRewrite: value } };
        },
      }),
    );
    assert.equal(await client.shouldRewriteSpeech(), expected, String(value));
  }
  const traces = [];
  const failing = createVoiceClient(
    idleHost({
      trace(event, detail) {
        traces.push({ event, detail });
      },
    }),
  );
  assert.equal(await failing.shouldRewriteSpeech(), false);
  assert.ok(traces.some((item) => item.event === "speech-rewrite-config-fail"));
});

test("lock stop follows stopOnLock and workstation_locked", async () => {
  for (const [configValue, locked, expected] of [
    [true, true, true],
    [undefined, true, true],
    [false, true, false],
    [true, false, false],
    [true, null, false],
    [true, undefined, false],
  ]) {
    const paths = [];
    const client = createVoiceClient(
      idleHost({
        async request(method, path) {
          paths.push(path);
          if (path === "/config") return { config: { stopOnLock: configValue } };
          if (path === "/health") return health({ workstation_locked: locked });
          throw new Error("unexpected " + path);
        },
      }),
    );
    assert.equal(await client.shouldStopForLock(), expected, `${String(configValue)}:${String(locked)}`);
    if (configValue === false) assert.deepEqual(paths, ["/config"]);
  }
});

test("an unreadable stopOnLock setting keeps the default on", async () => {
  const paths = [];
  const traces = [];
  const client = createVoiceClient(
    idleHost({
      async request(method, path) {
        paths.push(path);
        if (path === "/config") throw new Error("config unreadable");
        if (path === "/health") return health({ workstation_locked: true });
        throw new Error("unexpected " + path);
      },
      trace(event) {
        traces.push(event);
      },
    }),
  );
  assert.equal(await client.shouldStopForLock(), true);
  assert.deepEqual(paths, ["/config", "/health"]);
  assert.ok(traces.includes("lock-config-fail"));
});

test("a failed lock check never stops voice mode", async () => {
  const traces = [];
  const client = createVoiceClient(
    idleHost({
      trace(event) {
        traces.push(event);
      },
    }),
  );
  assert.equal(await client.shouldStopForLock(), false);
  assert.ok(traces.includes("lock-config-fail"));
  assert.ok(traces.includes("lock-check-fail"));
});

test("voice mode timeout reads the live config and falls back to 15 minutes", async () => {
  for (const [value, expected] of [
    [0, 0],
    [5, 5],
    [30, 30],
    [240, 240],
    [300, 240],
    [-1, 15],
    [undefined, 15],
    ["30", 15],
  ]) {
    const client = createVoiceClient(
      idleHost({
        async request() {
          return { config: { voiceModeTimeoutMinutes: value } };
        },
      }),
    );
    assert.equal(await client.voiceModeTimeoutMinutes(), expected, String(value));
  }
});

test("an unreadable voice mode timeout falls back to 15 minutes", async () => {
  const traces = [];
  const client = createVoiceClient(
    idleHost({
      trace(event) {
        traces.push(event);
      },
    }),
  );
  assert.equal(await client.voiceModeTimeoutMinutes(), 15);
  assert.ok(traces.includes("voice-timeout-config-fail"));
});

test("doctor lines name the failed model and both voices without any transcript", () => {
  const lines = doctorLines(
    {
      version: "0.1.0",
      protocol: 3,
      ready: false,
      stt_model: "large-v3-turbo",
      stt_device: "cpu",
      stt_compute: "int8",
      stt_warning: "CUDA load failed",
      tts_engine: null,
      tts_error: "TTS load failed: Phonon model is missing",
      owner_state: "none",
      active_owner: null,
      last_error: "TTS load failed",
      log_path: "C:\\tmp\\voice.log",
      log_bytes: 2048,
    },
    {
      phononVoiceFr: "noemie",
      phononVoiceEn: "easton",
      phononModel: "dedicated",
      sttEngine: "phonon",
      inputDevice: "default",
      outputDevice: "default",
    },
    { path: "C:\\tmp\\trace.log", bytes: 1024 },
    {
      voicesByLanguage: {},
      configKeysByLanguage: { fr: "phononVoiceFr", en: "phononVoiceEn" },
      defaults: { fr: "noemie", en: "easton" },
    },
    null,
  );
  const text = lines.join("\n");
  assert.match(text, /not ready/);
  assert.match(text, /STT: phonon \| large-v3-turbo on cpu\/int8 \| language \? \| CUDA load failed/);
  assert.doesNotMatch(text, /STT error:/);
  assert.match(text, /TTS: \? \| FR noemie \| EN easton/);
  assert.match(text, /TTS error: TTS load failed: Phonon model is missing/);
  assert.match(text, /Daemon log: C:\\tmp\\voice\.log \(2\.0 KiB\)/);
  assert.match(text, /Plugin trace: C:\\tmp\\trace\.log \(1\.0 KiB\)/);
});

test("doctor lines show the TTS engine and configured language voices from the catalogue", () => {
  const voices = {
    voicesByLanguage: {
      fr: [{ value: "coralie", label: "Coralie", name: "Coralie", gender: "female" }],
      en: [{ value: "easton", label: "Easton", name: "Easton", gender: "male" }],
    },
    configKeysByLanguage: { fr: "phononVoiceFr", en: "phononVoiceEn", de: "phononVoiceDe" },
    defaults: { fr: "noemie", en: "easton" },
  };
  const engines = {
    stt: { active: "phonon", engines: [] },
    tts: { active: "phonon", engines: [] },
    settings: [],
  };
  const lines = doctorLines(
    {
      version: "0.8.1",
      protocol: 7,
      ready: true,
      stt_engine: "phonon",
      stt_model: "phonon-2.5",
      stt_device: "cpu",
      stt_compute: "fp32",
      stt_language_id: "tinylid",
      tts_engine: null,
      owner_state: "none",
      active_owner: null,
    },
    { languages: ["fr"], phononVoiceFr: "coralie", ttsEngine: "phonon" },
    null,
    voices,
    engines,
  );
  const text = lines.join("\n");
  assert.match(text, /TTS: phonon \| FR coralie/);
  assert.doesNotMatch(text, /TTS: \?/);
  assert.doesNotMatch(text, /EN /);
  const missingEngineHealth = doctorLines(
    { protocol: 7, ready: false, stt_engine: "phonon", stt_model: "phonon-2.5", stt_device: "cpu", stt_compute: "fp32", stt_language_id: "tinylid", tts_engine: null },
    { languages: ["en"], phononVoiceEn: "easton" },
    null,
    voices,
    engines,
  ).join("\n");
  assert.match(missingEngineHealth, /TTS: phonon \| EN easton/);
});

test("doctor lines use engine voice keys when /voices is missing", () => {
  const engines = {
    stt: { active: "phonon", configured: "phonon", engines: [] },
    tts: { active: "phonon", configured: "phonon", engines: [] },
    settings: [
      {
        key: "phononVoiceFr",
        component: "tts",
        engine: "phonon",
        startupOnly: false,
        language: "fr",
        choices: [],
        label: {},
        hint: {},
      },
      {
        key: "phononVoiceEn",
        component: "tts",
        engine: "phonon",
        startupOnly: false,
        language: "en",
        choices: [],
        label: {},
        hint: {},
      },
    ],
  };
  const health = {
    protocol: 7,
    ready: true,
    stt_engine: "phonon",
    stt_model: "phonon-2.5",
    stt_device: "cpu",
    stt_compute: "fp32",
    stt_language_id: "fixed",
    tts_engine: "phonon",
  };
  const text = doctorLines(
    health,
    { languages: ["fr"], phononVoiceFr: "coralie" },
    null,
    null,
    engines,
  ).join("\n");
  assert.match(text, /TTS: phonon \| FR coralie/);
  assert.doesNotMatch(text, /FR \?/);
  const withoutLanguages = doctorLines(health, { phononVoiceFr: "coralie" }, null, null, engines).join("\n");
  assert.match(withoutLanguages, /TTS: phonon \| FR coralie \| EN \?/);
});

test("doctor lines show the active TTS engine voice when /voices is missing", () => {
  const setting = (key, component, engine, language) => ({
    key,
    component,
    engine,
    startupOnly: false,
    language,
    choices: [],
    label: {},
    hint: {},
  });
  const activeHealth = {
    protocol: 7,
    ready: true,
    stt_engine: "phonon",
    stt_model: "phonon-2.5",
    tts_engine: "one",
  };
  const one = setting("oneVoiceFr", "tts", "one", "fr");
  const two = setting("twoVoiceFr", "tts", "two", "fr");
  const stt = setting("sttLanguageFr", "stt", "phonon", "fr");
  for (const settings of [
    [one, two, stt],
    [stt, two, one],
  ]) {
    const engines = {
      stt: { active: "phonon", engines: [] },
      tts: { active: "one", engines: [] },
      settings,
    };
    const text = doctorLines(
      activeHealth,
      { languages: ["fr"], oneVoiceFr: "voice_one", twoVoiceFr: "voice_two", sttLanguageFr: "voice_stt" },
      null,
      null,
      engines,
    ).join("\n");
    assert.match(text, /TTS: one \| FR voice_one/);
  }
});

test("doctor lines show TTS device and warning only when health has them", () => {
  const health = {
    protocol: 7,
    ready: true,
    stt_engine: "phonon",
    stt_model: "phonon-2.5",
    tts_engine: "phonon",
  };
  const ttsLine = (info) =>
    doctorLines(info, {}, null, null, null)
      .join("\n")
      .split("\n")
      .find((line) => line.startsWith("TTS:"));
  const plain = ttsLine(health);
  assert.match(plain, /^TTS: phonon$/);
  const withFacts = ttsLine({ ...health, tts_device: "cuda", tts_warning: "CUDA load failed" });
  assert.match(withFacts, /cuda/);
  assert.match(withFacts, /CUDA load failed/);
});

test("an output test that collides with a running conversation reports voice in use", async () => {
  const requests = [];
  const toasts = [];
  const client = createVoiceClient(
    idleHost({
      async request(method, path, body) {
        requests.push({ method, path, body });
        if (path === "/config") return { config: { languages: ["fr", "en"] } };
        if (path === "/speak") {
          throw Object.assign(new Error("another window is using voice"), { status: 409, code: "not_owner" });
        }
        if (path === "/release") return { released: true };
        throw new Error("unexpected " + path);
      },
      toast(message, variant, title) {
        toasts.push({ message, variant, title });
      },
    }),
  );
  await client.outputTest("tui-client");
  const speak = requests.find((item) => item.path === "/speak");
  assert.equal(speak.body.clientId, "tui-client-test");
  assert.ok(speak.body.generation > 0);
  assert.ok(speak.body.text.startsWith("Bonjour"));
  assert.equal(speak.body.language, "fr");
  const release = requests.find((item) => item.path === "/release");
  assert.equal(release.body.clientId, "tui-client-test");
  assert.equal(toasts.length, 1);
  assert.equal(toasts[0].variant, "warning");
  assert.match(toasts[0].message, /Voice is in use/);
});

test("a successful output test reports the device actually used", async () => {
  const toasts = [];
  const client = createVoiceClient(
    idleHost({
      async request(method, path) {
        if (path === "/config") return { config: { languages: ["en", "fr"] } };
        if (path === "/speak") return { output_device: "Speakers (FiiO K11)", output_fallback: false };
        if (path === "/release") return { released: true };
        throw new Error("unexpected " + path);
      },
      toast(message, variant) {
        toasts.push({ message, variant });
      },
    }),
  );
  await client.outputTest("desktop-1");
  assert.equal(toasts.length, 1);
  assert.equal(toasts[0].variant, "success");
  assert.match(toasts[0].message, /Speakers \(FiiO K11\)/);
});

test("listen, speak and match use the daemon routes and pass the owner", async () => {
  const requests = [];
  const client = createVoiceClient(
    idleHost({
      async request(method, path, body, timeoutMs) {
        requests.push({ method, path, body, timeoutMs });
        return {};
      },
    }),
  );
  const owner = { clientId: "c", generation: 2 };
  await client.listen(owner);
  await client.speak("Bonjour.", "fr", owner);
  await client.beep(owner);
  await client.match("confirm", "oui", null);
  assert.deepEqual(
    requests.map((item) => [item.method, item.path]),
    [
      ["POST", "/listen"],
      ["POST", "/speak"],
      ["POST", "/beep"],
      ["POST", "/match"],
    ],
  );
  assert.deepEqual(requests[0].body, owner);
  assert.deepEqual(requests[1].body, { text: "Bonjour.", language: "fr", ...owner });
  assert.deepEqual(requests[2].body, owner);
  assert.deepEqual(requests[3].body, { mode: "confirm", transcript: "oui" });
  assert.ok(requests.every((item) => item.timeoutMs > 0));
});

test("listen sends wake_gate false only when the caller asks", async () => {
  const bodies = [];
  const client = createVoiceClient(
    idleHost({
      async request(method, path, body) {
        bodies.push({ method, path, body });
        return {};
      },
    }),
  );
  const owner = { clientId: "c", generation: 2 };
  await client.listen(owner);
  await client.listen(owner, {});
  await client.listen(owner, { wakeGate: true });
  await client.listen(owner, { wakeGate: false });
  assert.deepEqual(bodies[0].body, owner);
  assert.deepEqual(bodies[1].body, owner);
  assert.deepEqual(bodies[2].body, owner);
  assert.deepEqual(bodies[3].body, { wake_gate: false, ...owner });
  assert.equal("wake_gate" in bodies[0].body, false);
});

test("readConfig returns the config, an empty object, or rejects", async () => {
  const client = createVoiceClient(
    idleHost({
      async request() {
        return { config: { speed: 1.1 } };
      },
    }),
  );
  assert.deepEqual(await client.readConfig(), { speed: 1.1 });
  const empty = createVoiceClient(
    idleHost({
      async request() {
        return {};
      },
    }),
  );
  assert.deepEqual(await empty.readConfig(), {});
  const failing = createVoiceClient(
    idleHost({
      async request() {
        throw new Error("offline");
      },
    }),
  );
  await assert.rejects(() => failing.readConfig(), /offline/);
});

test("saveConfig posts the patch and returns the updated config", async () => {
  const requests = [];
  const client = createVoiceClient(
    idleHost({
      async request(method, path, body, timeoutMs) {
        requests.push({ method, path, body, timeoutMs });
        return { config: { speed: 1.3 } };
      },
    }),
  );
  assert.deepEqual(await client.saveConfig({ speed: 1.3 }, 15000), { speed: 1.3 });
  assert.deepEqual(
    requests.map((item) => [item.method, item.path, item.body]),
    [["POST", "/config", { speed: 1.3 }]],
  );
  assert.equal(requests[0].timeoutMs, 15000);
  const empty = createVoiceClient(
    idleHost({
      async request() {
        return {};
      },
    }),
  );
  assert.deepEqual(await empty.saveConfig({ speed: 1.3 }), {});
});

test("saveConfigTransaction posts live and startup patches once", async () => {
  const requests = [];
  const client = createVoiceClient(
    idleHost({
      async request(method, path, body, timeoutMs) {
        requests.push({ method, path, body, timeoutMs });
        return { config: { autoSend: false, sttEngine: "whisper" }, restart_required: true };
      },
    }),
  );
  const reply = await client.saveConfigTransaction({ autoSend: false }, { sttEngine: "whisper" }, 15000);
  assert.equal(reply.restart_required, true);
  assert.deepEqual(requests, [
    {
      method: "POST",
      path: "/config/transaction",
      body: { live: { autoSend: false }, startup: { sttEngine: "whisper" } },
      timeoutMs: 15000,
    },
  ]);
});

test("listen sends the start timeout and overrides only when set", async () => {
  const bodies = [];
  const client = createVoiceClient(
    idleHost({
      async request(method, path, body) {
        bodies.push(body);
        return {};
      },
    }),
  );
  const owner = { clientId: "c", generation: 2 };
  await client.listen(owner);
  await client.listen(owner, {});
  await client.listen(owner, { startTimeoutMs: 20000 });
  await client.listen(owner, { overrides: {} });
  await client.listen(owner, { overrides: { speed: 1.4 } });
  await client.listen(owner, { wakeGate: false, startTimeoutMs: 20000, overrides: { phononVoiceFr: "jules" } });
  assert.deepEqual(bodies[0], owner);
  assert.deepEqual(bodies[1], owner);
  assert.deepEqual(bodies[2], { start_timeout_ms: 20000, ...owner });
  assert.deepEqual(bodies[3], owner);
  assert.deepEqual(bodies[4], { overrides: { speed: 1.4 }, ...owner });
  assert.deepEqual(bodies[5], {
    wake_gate: false,
    start_timeout_ms: 20000,
    overrides: { phononVoiceFr: "jules" },
    ...owner,
  });
  assert.equal("start_timeout_ms" in bodies[0], false);
  assert.equal("overrides" in bodies[0], false);
});

test("speak sends overrides only when set", async () => {
  const bodies = [];
  const client = createVoiceClient(
    idleHost({
      async request(method, path, body) {
        bodies.push(body);
        return {};
      },
    }),
  );
  const owner = { clientId: "c", generation: 2 };
  await client.speak("Bonjour.", "fr", owner);
  await client.speak("Bonjour.", "fr", owner, false, {});
  await client.speak("Bonjour.", "fr", owner, true, { speed: 1.4 });
  assert.deepEqual(bodies[0], { text: "Bonjour.", language: "fr", ...owner });
  assert.deepEqual(bodies[1], { text: "Bonjour.", language: "fr", ...owner });
  assert.deepEqual(bodies[2], {
    text: "Bonjour.",
    language: "fr",
    watch_stop: true,
    overrides: { speed: 1.4 },
    ...owner,
  });
  assert.equal("overrides" in bodies[0], false);
});

test("match supports exact mode and the setup reads send their routes", async () => {
  const requests = [];
  const client = createVoiceClient(
    idleHost({
      async request(method, path, body, timeoutMs) {
        requests.push({ method, path, body, timeoutMs });
        if (path === "/devices") return { inputs: [], outputs: [], effectiveSetup: "headphones" };
        if (path === "/voices") {
          return {
            voicesByLanguage: { fr: [{ value: "noemie", label: "Noémie", name: "Noémie", gender: "female" }] },
          };
        }
        return { matched: { label: "Retour", value: "back", aliases: ["retour"] } };
      },
    }),
  );
  const options = [{ label: "Retour", value: "back", aliases: ["retour"] }];
  const matched = await client.match("exact", "Retour, s'il vous plaît.", options);
  assert.deepEqual(matched.matched, options[0]);
  assert.deepEqual(requests[0].body, { mode: "exact", transcript: "Retour, s'il vous plaît.", options });
  assert.deepEqual(await client.readDevices(), { inputs: [], outputs: [], effectiveSetup: "headphones" });
  assert.equal((await client.readVoices()).voicesByLanguage.fr[0].gender, "female");
  assert.deepEqual(
    requests.map((item) => [item.method, item.path]),
    [
      ["POST", "/match"],
      ["GET", "/devices"],
      ["GET", "/voices"],
    ],
  );
});

test("formatBytes formats bounded log sizes", () => {
  assert.equal(formatBytes(512), "512 B");
  assert.equal(formatBytes(2048), "2.0 KiB");
  assert.equal(formatBytes(3 * 1024 * 1024), "3.0 MiB");
});

test("speech speed choices include the default and any current custom value once", () => {
  const values = speedOptions(1.2).map((item) => item.value);
  assert.deepEqual(values, ["0.9", "1", "1.1", "1.15", "1.2", "1.3", "1.4", "1.5"]);
  assert.equal(speedChoiceValue(1), "1");
  assert.equal(speedChoiceValue(1.2), "1.2");
  assert.equal(speedLabel(1), "1.0x (normal)");
  assert.equal(speedLabel(1.2), "1.2x (default)");
  assert.equal(speedLabel(1.15), "1.15x");
  const custom = speedOptions(1.05).map((item) => item.value);
  assert.deepEqual(custom, ["0.9", "1", "1.05", "1.1", "1.15", "1.2", "1.3", "1.4", "1.5"]);
});

test("a daemon with another protocol or token is named and never started twice", async () => {
  const cases = [
    [async () => ({ ok: true, protocol: 2, ready: true }), /another version/],
    [async () => { throw Object.assign(new Error("denied"), { status: 401 }); }, /could not prove itself/],
  ];
  for (const [request, expected] of cases) {
    const toasts = [];
    let spawned = 0;
    const client = createVoiceClient({
      base: "http://127.0.0.1:8765",
      request,
      readToken: async () => "token",
      spawnDaemon: async () => { spawned += 1; },
      sleep: async () => {},
      toast: (message) => toasts.push(message),
    });
    assert.equal(await client.ensureDaemonUp(), false);
    assert.equal(spawned, 0);
    assert.equal(toasts.length, 1);
    assert.match(toasts[0], expected);
  }
});

test("a protocol 6 daemon is refused with the present message", async () => {
  const toasts = [];
  let spawned = 0;
  const client = createVoiceClient({
    base: "http://127.0.0.1:8765",
    request: async () => ({ ok: true, protocol: 6, ready: true }),
    readToken: async () => "token",
    spawnDaemon: async () => {
      spawned += 1;
    },
    sleep: async () => {},
    toast: (message) => toasts.push(message),
  });
  assert.equal(await client.ensureDaemonUp(), false);
  assert.equal(spawned, 0);
  assert.equal(toasts.length, 1);
  assert.match(toasts[0], /runs another version/);
  assert.match(toasts[0], /Stop its pythonw process/);
});

test("readEngines reads the engine catalogue route", async () => {
  const requests = [];
  const catalogue = {
    stt: { active: "phonon", engines: [] },
    tts: { active: "phonon", engines: [] },
    settings: [],
  };
  const client = createVoiceClient(
    idleHost({
      async request(method, path, body, timeoutMs) {
        requests.push({ method, path, body, timeoutMs });
        return catalogue;
      },
    }),
  );
  assert.deepEqual(await client.readEngines(), catalogue);
  assert.deepEqual(
    requests.map((item) => [item.method, item.path]),
    [["GET", "/engines"]],
  );
  assert.ok(requests[0].timeoutMs > 0);
});

test("only a watched answer asks the daemon to keep the microphone open", async () => {
  const bodies = [];
  const client = createVoiceClient({
    request: async (method, path, body) => {
      bodies.push(body);
      return {};
    },
  });
  const owner = { clientId: "a", generation: 1 };
  await client.speak("Hi", undefined, owner);
  await client.speak("Hi", "en", owner, true);
  assert.deepEqual(bodies, [
    { text: "Hi", clientId: "a", generation: 1 },
    { text: "Hi", language: "en", watch_stop: true, clientId: "a", generation: 1 },
  ]);
});
