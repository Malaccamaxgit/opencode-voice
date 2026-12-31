import test from "node:test";
import assert from "node:assert/strict";
import { createVoiceAdapter } from "../../gui/voice_adapter.ts";
import { speechRewritePrompt } from "../../gui/voice_text.ts";

function makeShared() {
  const calls = [];
  const client = {
    shouldAutoSend: async (...args) => {
      calls.push(["shouldAutoSend", args]);
      return true;
    },
    shouldRewriteSpeech: async (...args) => {
      calls.push(["shouldRewriteSpeech", args]);
      return true;
    },
    shouldStopForLock: async (...args) => {
      calls.push(["shouldStopForLock", args]);
      return true;
    },
    voiceModeTimeoutMinutes: async (...args) => {
      calls.push(["voiceModeTimeoutMinutes", args]);
      return 15;
    },
    readConfig: async (...args) => {
      calls.push(["readConfig", args]);
      return { languages: ["fr"] };
    },
    saveConfig: async (...args) => {
      calls.push(["saveConfig", args]);
      return {};
    },
    saveStartupConfig: async (...args) => {
      calls.push(["saveStartupConfig", args]);
      return {};
    },
    saveConfigTransaction: async (...args) => {
      calls.push(["saveConfigTransaction", args]);
      return { config: {} };
    },
    readDevices: async (...args) => {
      calls.push(["readDevices", args]);
      return { inputs: [], outputs: [] };
    },
    readVoices: async (...args) => {
      calls.push(["readVoices", args]);
      return {};
    },
    readEngines: async (...args) => {
      calls.push(["readEngines", args]);
      return { stt: {}, tts: {}, settings: [] };
    },
    healthCheck: async (...args) => {
      calls.push(["healthCheck", args]);
      return { ok: true };
    },
    beep: async (...args) => {
      calls.push(["beep", args]);
      return { played: true };
    },
    listen: async (...args) => {
      calls.push(["listen", args]);
      return { text: "hello" };
    },
    speak: async (...args) => {
      calls.push(["speak", args]);
      return { spoken: "hello" };
    },
    match: async (...args) => {
      calls.push(["match", args]);
      return { matched: null };
    },
    beginTurn: async (...args) => {
      calls.push(["beginTurn", args]);
    },
    fetchAnswer: async (...args) => {
      calls.push(["fetchAnswer", args]);
      return "answer";
    },
    reconcileTurn: async (...args) => {
      calls.push(["reconcileTurn", args]);
      return "reconciled";
    },
    claim: async (...args) => {
      calls.push(["claim", args]);
      return { claimed: true };
    },
    hush: async (...args) => {
      calls.push(["hush", args]);
      return { hushed: true };
    },
    release: async (...args) => {
      calls.push(["release", args]);
      return { released: true };
    },
  };
  const generated = [];
  const generateText = async (session, prompt, traceTokensOnEmpty) => {
    generated.push({ session, prompt, traceTokensOnEmpty });
    return "generated";
  };
  return { calls, generated, adapter: createVoiceAdapter(client, generateText), generateText };
}

test("shared adapter functions pass every argument through unchanged", async () => {
  const { calls, generated, adapter } = makeShared();
  const session = { id: "ses_1", serverId: "local" };
  const turn = { startedAt: 1, text: "hi", promptId: "p1", baselineIds: null, sent: true };
  const owner = { clientId: "client", generation: 3 };
  const ownerFields = { clientId: "client", generation: 3 };
  const options = { wakeGate: false, startTimeoutMs: 20000, overrides: { speed: 1.3 } };
  const overrides = { speed: 1.4, languages: ["fr"] };
  const choices = [{ label: "Yes", value: "yes", aliases: ["yes"] }];
  const patchA = { speed: 1.2 };
  const patchB = { sttEngine: "whisper" };
  const live = { autoSend: false };
  const startup = { sttEngine: "whisper" };

  assert.equal(adapter.sessionId(session), "ses_1");
  assert.equal(adapter.sessionId({}), "");
  await adapter.shouldAutoSend(session);
  await adapter.shouldRewriteSpeech(session);
  assert.equal(await adapter.rewriteSpeech(session, "Bonjour."), "generated");

  await adapter.setup.readConfig();
  await adapter.setup.saveConfig(patchA);
  await adapter.setup.saveStartupConfig(patchB);
  await adapter.setup.saveConfigTransaction(live, startup);
  await adapter.setup.readDevices();
  await adapter.setup.readVoices();
  await adapter.setup.readEngines();
  await adapter.setup.readHealth();
  assert.equal(await adapter.setup.generate(session, "prompt"), "generated");

  await adapter.shouldStopForLock();
  await adapter.voiceModeTimeoutMinutes();
  await adapter.beep(owner);
  await adapter.listen(owner, options);
  await adapter.speak("Bonjour.", "fr", owner, true, overrides);
  await adapter.speak("Bonjour.", "fr", owner, false, undefined);
  await adapter.match("option", "yes", choices);
  await adapter.beginTurn(session, turn);
  assert.equal(await adapter.fetchAnswer(session, turn), "answer");
  assert.equal(await adapter.reconcileTurn(session, turn), "reconciled");
  await adapter.claimDaemon(owner);
  await adapter.hushDaemon(owner);
  await adapter.releaseDaemon(owner);

  assert.deepEqual(
    calls.map(([name]) => name),
    [
      "shouldAutoSend",
      "shouldRewriteSpeech",
      "readConfig",
      "saveConfig",
      "saveStartupConfig",
      "saveConfigTransaction",
      "readDevices",
      "readVoices",
      "readEngines",
      "healthCheck",
      "shouldStopForLock",
      "voiceModeTimeoutMinutes",
      "beep",
      "listen",
      "speak",
      "speak",
      "match",
      "beginTurn",
      "fetchAnswer",
      "reconcileTurn",
      "claim",
      "hush",
      "release",
    ],
  );
  const byName = (name) => calls.filter(([item]) => item === name).map(([, args]) => args);
  assert.deepEqual(byName("shouldAutoSend"), [[]]);
  assert.deepEqual(byName("shouldRewriteSpeech"), [[]]);
  assert.deepEqual(byName("readConfig"), [[3000]]);
  assert.deepEqual(byName("saveConfig"), [[patchA]]);
  assert.equal(byName("saveConfig")[0][0], patchA);
  assert.deepEqual(byName("saveStartupConfig"), [[patchB]]);
  assert.deepEqual(byName("saveConfigTransaction"), [[live, startup]]);
  assert.equal(byName("saveConfigTransaction")[0][0], live);
  assert.equal(byName("saveConfigTransaction")[0][1], startup);
  assert.deepEqual(byName("readDevices"), [[]]);
  assert.deepEqual(byName("readVoices"), [[]]);
  assert.deepEqual(byName("readEngines"), [[]]);
  assert.deepEqual(byName("healthCheck"), [[3000]]);
  assert.deepEqual(byName("shouldStopForLock"), [[]]);
  assert.deepEqual(byName("voiceModeTimeoutMinutes"), [[]]);
  assert.deepEqual(byName("beep"), [[ownerFields]]);
  assert.deepEqual(byName("listen"), [[ownerFields, options]]);
  assert.equal(byName("listen")[0][1], options);
  assert.deepEqual(byName("speak"), [
    ["Bonjour.", "fr", ownerFields, true, overrides],
    ["Bonjour.", "fr", ownerFields, false, undefined],
  ]);
  assert.equal(byName("speak")[0][0], "Bonjour.");
  assert.equal(byName("speak")[0][4], overrides);
  assert.deepEqual(byName("match"), [["option", "yes", choices]]);
  assert.equal(byName("match")[0][2], choices);
  assert.deepEqual(byName("beginTurn"), [[session, turn]]);
  assert.equal(byName("beginTurn")[0][0], session);
  assert.equal(byName("beginTurn")[0][1], turn);
  assert.equal(byName("fetchAnswer")[0][0], session);
  assert.equal(byName("fetchAnswer")[0][1], turn);
  assert.equal(byName("reconcileTurn")[0][0], session);
  assert.equal(byName("reconcileTurn")[0][1], turn);
  assert.deepEqual(byName("claim"), [[ownerFields]]);
  assert.deepEqual(byName("hush"), [[ownerFields]]);
  assert.deepEqual(byName("release"), [[ownerFields]]);
  assert.deepEqual(generated, [
    { session, prompt: speechRewritePrompt("Bonjour."), traceTokensOnEmpty: true },
    { session, prompt: "prompt", traceTokensOnEmpty: false },
  ]);
});
