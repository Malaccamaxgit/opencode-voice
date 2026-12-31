import test from "node:test";
import assert from "node:assert/strict";
import * as coreModule from "../../gui/voice_core.ts";

const { DAEMON_PROTOCOL, DEFAULT_PORT, STATES, createVoiceCore, isVoiceHealth, selectTurnAnswer } = coreModule;

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function tick(ms = 0) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function waitFor(predicate, timeoutMs = 1500) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (predicate()) return;
    await tick(5);
  }
  throw new Error("condition timed out");
}

function makeFakeClock() {
  let now = 0;
  let nextId = 1;
  const timers = new Map();
  return {
    now: () => now,
    setTimeout(fn, ms) {
      const id = nextId++;
      timers.set(id, { at: now + Math.max(0, Number(ms) || 0), fn });
      return id;
    },
    clearTimeout(id) {
      timers.delete(id);
    },
    async advance(ms) {
      const target = now + ms;
      for (;;) {
        let chosen = null;
        for (const entry of timers) {
          if (entry[1].at > target) continue;
          if (!chosen || entry[1].at < chosen[1].at || (entry[1].at === chosen[1].at && entry[0] < chosen[0])) {
            chosen = entry;
          }
        }
        if (!chosen) break;
        timers.delete(chosen[0]);
        now = chosen[1].at;
        chosen[1].fn();
        await tick(0);
      }
      now = target;
      await tick(0);
    },
  };
}

function makeHarness(overrides = {}) {
  const session = { id: "ses_test", serverId: "local" };
  const calls = {
    ensureSession: 0,
    ensureDaemon: 0,
    listen: [],
    listenOwners: [],
    listenOptions: [],
    speak: [],
    speakOwners: [],
    prompts: [],
    turnTexts: [],
    fetch: 0,
    replies: [],
    hush: 0,
    release: 0,
    claimOwners: [],
    hushOwners: [],
    releaseOwners: [],
    draft: [],
    clearedDrafts: 0,
    reviewed: [],
    sent: [],
    pendingPolls: 0,
  };
  const stateHistory = [];
  const traces = [];
  const toasts = [];
  let pendingListen = null;
  let listenIndex = 0;
  let core;
  const adapter = {
    clientId: "test-client",
    ensureSession: async () => {
      calls.ensureSession += 1;
      return session;
    },
    sessionId: (value) => value.id,
    isRouteCurrent: async (target) =>
      overrides.isRouteCurrent ? await overrides.isRouteCurrent(target) : true,
    ensureDaemon: async () => {
      calls.ensureDaemon += 1;
      return overrides.ensureDaemon ? await overrides.ensureDaemon() : true;
    },
    shouldAutoSend: async () => true,
    shouldRewriteSpeech: overrides.shouldRewriteSpeech,
    rewriteSpeech: overrides.rewriteSpeech
      ? async (target, text) => await overrides.rewriteSpeech({ target, text, calls, adapter })
      : undefined,
    voiceModeTimeoutMinutes: async () => {
      if (typeof overrides.voiceModeTimeoutMinutes === "function") return await overrides.voiceModeTimeoutMinutes();
      return overrides.voiceModeTimeoutMinutes === undefined ? 15 : overrides.voiceModeTimeoutMinutes;
    },
    shouldStopForLock: overrides.shouldStopForLock,
    beep: overrides.beep ? async (owner) => overrides.beep({ owner, calls }) : undefined,
    listen: async (owner, options) => {
      calls.listenOwners.push(owner);
      calls.listenOptions.push(options);
      const next = calls.listen[listenIndex];
      listenIndex += 1;
      const withUncertainty = (value) =>
        value && typeof value === "object" && !Array.isArray(value) && value.uncertain === undefined
          ? { uncertain: false, ...value }
          : value;
      if (typeof next === "function") return withUncertainty(await next());
      if (next && typeof next === "object" && next.promise) {
        pendingListen = next;
        return await next.promise;
      }
      if (next !== undefined) return withUncertainty(next);
      const blocked = deferred();
      pendingListen = blocked;
      return await blocked.promise;
    },
    speak: async (text, language, owner) => {
      calls.speak.push({ text, language });
      calls.speakOwners.push(owner);
      const verbatim = overrides.verbatim ? overrides.verbatim(text) : true;
      return { engine: "fake", chunks: 1, spoken_chunks: 1, speak_ms: 1, interrupted: false, truncated: false, verbatim };
    },
    match: async (mode, transcript, options) => {
      if (overrides.match) return overrides.match(mode, transcript, options);
      if (mode === "confirm") return { mode, answer: transcript === "yes" ? "yes" : "no" };
      return { mode, matched: options && options[0] ? options[0] : null };
    },
    replyPermission: async (target, data, decision) => {
      calls.replies.push({ kind: "permission", data, decision });
    },
    replyForm: async (target, form, key, value) => {
      calls.replies.push({ kind: "form", form, key, value });
    },
    beginTurn: async (target, turn) => {
      if (overrides.beginTurn) await overrides.beginTurn({ core, adapter, target, turn, calls });
      turn.baseline = "assistant-baseline";
    },
    sendPrompt: async (target, text, turn) => {
      calls.prompts.push(text);
      calls.turnTexts.push(turn && turn.text);
      if (overrides.sendPrompt) return await overrides.sendPrompt({ core, adapter, target, text, turn, calls });
      return { promptId: "prompt-1" };
    },
    fetchAnswer: async (target, turn) => {
      calls.fetch += 1;
      if (overrides.fetchAnswer) return await overrides.fetchAnswer({ core, adapter, target, turn, calls });
      return "Final answer.";
    },
    reconcileTurn: async (target, turn) => {
      if (overrides.reconcileTurn) return await overrides.reconcileTurn({ core, adapter, target, turn, calls });
      return null;
    },
    pendingPrompts: async (target) => {
      calls.pendingPolls += 1;
      return overrides.pendingPrompts ? await overrides.pendingPrompts({ target, calls }) : [];
    },
    isSessionBusy: async () => (overrides.isSessionBusy ? overrides.isSessionBusy() : false),
    isPermissionPending: async (target, data) =>
      overrides.isPermissionPending ? await overrides.isPermissionPending({ target, data, calls }) : true,
    reviewTranscript: async (text, target) => {
      if (overrides.reviewTranscript) return await overrides.reviewTranscript({ text, target, calls });
      return { action: "send", text };
    },
    keepDraft: async (target, text) => {
      calls.draft.push({ target, text });
    },
    readPendingDraft: async (target) =>
      overrides.readPendingDraft ? await overrides.readPendingDraft({ target, calls }) : undefined,
    clearPendingDraft: async () => {
      calls.clearedDrafts += 1;
    },
    reviewDictation: async (text, target) => {
      calls.reviewed.push({ text, target });
      return overrides.reviewDictation ? await overrides.reviewDictation({ text, target, calls }) : { action: "done" };
    },
    sendDictation: async (target, text) => {
      calls.sent.push({ target, text });
    },
    claimDaemon: async (owner) => {
      calls.claimOwners.push(owner);
      if (overrides.claimDaemon) await overrides.claimDaemon();
    },
    releaseDaemon: async (owner) => {
      calls.release += 1;
      calls.releaseOwners.push(owner);
      if (pendingListen) {
        const waited = pendingListen;
        pendingListen = null;
        waited.resolve({ cancelled: true, text: "" });
      }
    },
    hushDaemon: async (owner) => {
      calls.hush += 1;
      calls.hushOwners.push(owner);
    },
    toast: (message, variant, title) => {
      toasts.push({ message, variant, title });
    },
    trace: (event, value) => {
      traces.push({ event, value });
    },
    onState: (state, detail) => {
      stateHistory.push({ state, detail });
    },
    onPreview: () => {},
  };
  core = createVoiceCore(adapter, {
    turnPollMs: 5,
    idleTimeoutMs: 300,
    transientDelayMs: 5,
    maxTransientFailures: 2,
    permissionGraceMs: 5,
    routePollMs: 1000,
    ...(overrides.options || {}),
  });
  return { core, adapter, calls, session, stateHistory, traces, toasts };
}

test("both shells share the default daemon port and protocol", () => {
  assert.equal(DEFAULT_PORT, 8765);
  assert.equal(DAEMON_PROTOCOL, 7);
  assert.equal(isVoiceHealth({ ok: true, protocol: 7, ready: true }), true);
  assert.equal(isVoiceHealth({ ok: true, protocol: 6, ready: true }), false);
  assert.equal(isVoiceHealth({ ok: true, protocol: 1, ready: true }), false);
  assert.equal(isVoiceHealth({ ok: true, ready: true }), false);
  assert.equal(isVoiceHealth({ ok: true, protocol: 7, ready: "yes" }), false);
  assert.equal(isVoiceHealth(null), false);
});

test("normal voice turn speaks one answer and guards against a double start", async () => {
  const h = makeHarness({
    sendPrompt: ({ core, target }) => {
      setTimeout(() => {
        core.handleEvent({ type: "session.execution.succeeded", data: { sessionID: target.id } });
      }, 0);
      return { promptId: "p1" };
    },
  });
  h.calls.listen.push({ text: "Bonjour" });
  const first = h.core.startVoice();
  const second = await h.core.startVoice();
  assert.equal(second, false);
  assert.equal(h.calls.ensureSession, 1);
  await waitFor(() => h.calls.speak.some((item) => item.text === "Final answer."));
  assert.deepEqual(h.calls.prompts, ["Bonjour"]);
  assert.deepEqual(h.calls.turnTexts, ["Bonjour"]);
  assert.equal(h.calls.fetch, 1);
  const transcriptTrace = h.traces.find((item) => item.event === "transcript");
  assert.ok(transcriptTrace);
  assert.equal(transcriptTrace.value.includes("Bonjour"), false);
  assert.match(transcriptTrace.value, /^chars=/);
  const generation = h.core.getOperation().run;
  assert.deepEqual(h.calls.listenOwners[0], { clientId: "test-client", generation });
  assert.deepEqual(h.calls.speakOwners[0], { clientId: "test-client", generation });
  h.core.stop("test");
  await first;
  assert.equal(h.core.getState(), STATES.OFF);
  await tick();
  assert.equal(h.calls.claimOwners[0].generation, generation);
  assert.equal(h.calls.releaseOwners.at(-1).generation, generation);
});

test("a plain answer skips the speech rewrite", async () => {
  let rewriteCalls = 0;
  const h = makeHarness({
    sendPrompt: ({ core, target }) => {
      setTimeout(() => core.handleEvent({ type: "session.execution.succeeded", data: { sessionID: target.id } }), 0);
      return { promptId: "p1" };
    },
    shouldRewriteSpeech: async () => true,
    rewriteSpeech: async () => {
      rewriteCalls += 1;
      return "Should not be used.";
    },
  });
  h.calls.listen.push({ text: "Bonjour" });
  const started = h.core.startVoice();
  await waitFor(() => h.calls.speak.length === 1);
  assert.equal(rewriteCalls, 0);
  assert.equal(h.calls.speak[0].text, "Final answer.");
  assert.equal(h.traces.some((item) => item.event === "speech-rewrite-start"), false);
  h.core.stop("test");
  await started;
});

test("the session model rewrites a final answer with code before speech", async () => {
  const rewritten = [];
  const h = makeHarness({
    sendPrompt: ({ core, target }) => {
      setTimeout(() => core.handleEvent({ type: "session.execution.succeeded", data: { sessionID: target.id } }), 0);
      return { promptId: "p1" };
    },
    fetchAnswer: async () => "Le fichier est ici : `D:\\Downloads\\Document.txt`.",
    shouldRewriteSpeech: async () => true,
    rewriteSpeech: async ({ target, text }) => {
      rewritten.push({ sessionId: target.id, text });
      return "Le fichier Document.txt se trouve dans le dossier Downloads sur le disque D.";
    },
  });
  h.calls.listen.push({ text: "Où est le fichier ?" });
  const started = h.core.startVoice();
  await waitFor(() => h.calls.speak.length === 1);
  assert.deepEqual(rewritten, [
    { sessionId: "ses_test", text: "Le fichier est ici : `D:\\Downloads\\Document.txt`." },
  ]);
  assert.equal(
    h.calls.speak[0].text,
    "Le fichier Document.txt se trouve dans le dossier Downloads sur le disque D.",
  );
  assert.ok(h.traces.some((item) => item.event === "speech-rewrite-done"));
  h.core.stop("test");
  await started;
});

test("an answer longer than 1000 characters skips the speech rewrite", async () => {
  let rewriteCalls = 0;
  const longAnswer = "Le fichier `D:\\Downloads\\Document.txt` est prêt. " + "Phrase de remplissage. ".repeat(45);
  assert.ok(longAnswer.length > 1000);
  const h = makeHarness({
    sendPrompt: ({ core, target }) => {
      setTimeout(() => core.handleEvent({ type: "session.execution.succeeded", data: { sessionID: target.id } }), 0);
      return { promptId: "p1" };
    },
    fetchAnswer: async () => longAnswer,
    shouldRewriteSpeech: async () => true,
    rewriteSpeech: async () => {
      rewriteCalls += 1;
      return "Should not be used.";
    },
  });
  h.calls.listen.push({ text: "Où est le fichier ?" });
  const started = h.core.startVoice();
  await waitFor(() => h.calls.speak.length === 1);
  assert.equal(rewriteCalls, 0);
  assert.equal(h.calls.speak[0].text, longAnswer);
  assert.equal(h.traces.some((item) => item.event === "speech-rewrite-start"), false);
  assert.ok(h.traces.some((item) => item.event === "speech-rewrite-skip" && item.value === `chars=${longAnswer.length}`));
  h.core.stop("test");
  await started;
});

test("an answer of exactly 1000 characters is still rewritten", async () => {
  let rewriteCalls = 0;
  const atLimit = "a".repeat(997) + "`x`";
  assert.equal(atLimit.length, 1000);
  const h = makeHarness({
    sendPrompt: ({ core, target }) => {
      setTimeout(() => core.handleEvent({ type: "session.execution.succeeded", data: { sessionID: target.id } }), 0);
      return { promptId: "p1" };
    },
    fetchAnswer: async () => atLimit,
    shouldRewriteSpeech: async () => true,
    rewriteSpeech: async () => {
      rewriteCalls += 1;
      return "Version orale.";
    },
  });
  h.calls.listen.push({ text: "Lis-le." });
  const started = h.core.startVoice();
  await waitFor(() => h.calls.speak.length === 1);
  assert.equal(rewriteCalls, 1);
  assert.equal(h.calls.speak[0].text, "Version orale.");
  h.core.stop("test");
  await started;
});

test("a failed or empty speech rewrite speaks the original answer", async () => {
  for (const rewriteSpeech of [
    async () => {
      throw new Error("model unavailable");
    },
    async () => "",
  ]) {
    const h = makeHarness({
      sendPrompt: ({ core, target }) => {
        setTimeout(() => core.handleEvent({ type: "session.execution.succeeded", data: { sessionID: target.id } }), 0);
        return { promptId: "p1" };
      },
      fetchAnswer: async () => "Run `print()` now.",
      shouldRewriteSpeech: async () => true,
      rewriteSpeech,
    });
    h.calls.listen.push({ text: "Bonjour" });
    const started = h.core.startVoice();
    await waitFor(() => h.calls.speak.length === 1);
    assert.equal(h.calls.speak[0].text, "Run `print()` now.");
    assert.ok(
      h.traces.some((item) => item.event === "speech-rewrite-fail" || item.event === "speech-rewrite-empty"),
    );
    h.core.stop("test");
    await started;
  }
});

test("a disabled or timed-out speech rewrite speaks the original answer", async () => {
  let rewriteCalls = 0;
  const disabled = makeHarness({
    sendPrompt: ({ core, target }) => {
      setTimeout(() => core.handleEvent({ type: "session.execution.succeeded", data: { sessionID: target.id } }), 0);
      return { promptId: "p1" };
    },
    fetchAnswer: async () => "Run `print()` now.",
    shouldRewriteSpeech: async () => false,
    rewriteSpeech: async () => {
      rewriteCalls += 1;
      return "Should not be used.";
    },
  });
  disabled.calls.listen.push({ text: "Bonjour" });
  const started = disabled.core.startVoice();
  await waitFor(() => disabled.calls.speak.length === 1);
  assert.equal(rewriteCalls, 0);
  assert.equal(disabled.calls.speak[0].text, "Run `print()` now.");
  disabled.core.stop("test");
  await started;

  const timedOut = makeHarness({
    sendPrompt: ({ core, target }) => {
      setTimeout(() => core.handleEvent({ type: "session.execution.succeeded", data: { sessionID: target.id } }), 0);
      return { promptId: "p1" };
    },
    fetchAnswer: async () => "Run `print()` now.",
    shouldRewriteSpeech: async () => true,
    rewriteSpeech: () => new Promise(() => {}),
    options: { rewriteTimeoutMs: 5 },
  });
  timedOut.calls.listen.push({ text: "Bonjour" });
  const second = timedOut.core.startVoice();
  await waitFor(() => timedOut.calls.speak.length === 1);
  assert.equal(timedOut.calls.speak[0].text, "Run `print()` now.");
  assert.ok(timedOut.traces.some((item) => item.event === "speech-rewrite-timeout"));
  timedOut.core.stop("test");
  await second;
});

test("failed and interrupted turns never call speech", async () => {
  for (const eventType of ["session.execution.failed", "session.execution.interrupted"]) {
    const h = makeHarness({
      sendPrompt: ({ core, target }) => {
        setTimeout(() => {
          core.handleEvent({
            type: eventType,
            data: { sessionID: target.id, error: { message: "boom" }, reason: "user" },
          });
        }, 0);
        return { promptId: "p1" };
      },
    });
    h.calls.listen.push({ text: "Do the thing" });
    const started = h.core.startVoice();
    const traceName = eventType.endsWith("failed") ? "turn-failed" : "turn-interrupted";
    await waitFor(() => h.traces.some((item) => item.event === traceName));
    assert.equal(h.calls.speak.length, 0);
    assert.equal(h.calls.fetch, 0);
    assert.equal(h.core.isVoiceActive(), true);
    h.core.stop("test");
    await started;
  }
});

test("a completion emitted before a permission reply returns is not lost", async () => {
  const h = makeHarness({
    sendPrompt: ({ core, target }) => {
      setTimeout(() => {
        core.handleEvent({
          type: "permission.asked",
          data: {
            id: "perm-1",
            sessionID: target.id,
            action: "bash",
            resources: ["rm -rf"],
            save: [],
          },
        });
      }, 0);
      return { promptId: "p1" };
    },
    fetchAnswer: async () => "Approved and completed.",
  });
  const originalReply = h.adapter.replyPermission;
  h.adapter.replyPermission = async (target, data, decision) => {
    await originalReply(target, data, decision);
    // The host can finish the turn before the reply HTTP call returns.
    h.core.handleEvent({ type: "session.execution.succeeded", data: { sessionID: target.id } });
  };
  h.calls.listen.push({ text: "allow" });
  h.calls.listen.push({ text: "allow" });
  h.calls.listen.push({ text: "yes" });
  h.adapter.match = async (mode, transcript, options) => {
    if (mode === "confirm") return { answer: transcript === "yes" ? "yes" : "no" };
    return { matched: options[0] };
  };
  const started = h.core.startVoice();
  await waitFor(() => h.calls.speak.some((item) => item.text === "Approved and completed."));
  assert.equal(h.calls.replies.length, 1);
  assert.equal(h.calls.replies[0].decision, "once");
  assert.equal(h.calls.speak[0].language, "fr");
  assert.match(h.calls.speak[0].text, /^Autorisation demandée/);
  h.core.stop("test");
  await started;
  // The loop may arm its 15-minute idle timer in the same turn; dispose releases it so the test process can exit.
  h.core.dispose();
});

test("a dropped completion event is recovered by reconciliation", async () => {
  let reconcileCalls = 0;
  const h = makeHarness({
    sendPrompt: () => ({ promptId: "p1" }),
    reconcileTurn: ({ target }) => {
      reconcileCalls += 1;
      if (reconcileCalls === 1) {
        return { type: "session.execution.succeeded", data: { sessionID: target.id } };
      }
      return null;
    },
    fetchAnswer: async () => "Recovered answer.",
  });
  h.calls.listen.push({ text: "check status" });
  const started = h.core.startVoice();
  await waitFor(() => h.calls.speak.some((item) => item.text === "Recovered answer."));
  assert.ok(reconcileCalls >= 1);
  h.core.stop("test");
  await started;
});

test("answers to a permission and dictation skip the wake gate, the main loop does not", async () => {
  let busy = false;
  const permission = { id: "perm-gate", sessionID: "ses_test", action: "bash", resources: ["ls"], save: [] };
  const h = makeHarness({
    isSessionBusy: () => busy,
    sendPrompt: ({ core }) => {
      busy = true;
      setTimeout(() => core.handleEvent({ type: "permission.asked", data: permission }), 0);
      return { promptId: "p1" };
    },
    options: { promptPollMs: 5, turnPollMs: 5 },
  });
  const originalReply = h.adapter.replyPermission;
  h.adapter.replyPermission = async (target, data, decision) => {
    await originalReply(target, data, decision);
    busy = false;
    h.core.handleEvent({ type: "session.execution.succeeded", data: { sessionID: target.id } });
  };
  h.calls.listen.push({ text: "go", language: "en" }, { text: "yes", language: "en" }, { text: "yes", language: "en" });
  const started = h.core.startVoice();
  try {
    await waitFor(() => h.calls.replies.length === 1);
    await waitFor(() => h.calls.speak.some((item) => item.text === "Final answer."));
    assert.equal(h.calls.listenOptions[0], undefined);
    assert.deepEqual(h.calls.listenOptions[1], { wakeGate: false });
    assert.deepEqual(h.calls.listenOptions[2], { wakeGate: false });
  } finally {
    h.core.stop("test");
    await started;
  }
  const dictation = makeHarness({ reviewDictation: async () => ({ action: "done" }) });
  dictation.calls.listen.push({ text: "dictate me", language: "en" });
  await dictation.core.startDictation();
  assert.deepEqual(dictation.calls.listenOptions, [{ wakeGate: false }]);
});

test("an English voice prompt receives an English permission announcement", async () => {
  const h = makeHarness({
    sendPrompt: ({ core, target }) => {
      setTimeout(() => {
        core.handleEvent({
          type: "permission.asked",
          data: { id: "perm-en", sessionID: target.id, action: "bash", resources: ["ls"], save: [] },
        });
      }, 0);
      return { promptId: "p1" };
    },
  });
  h.calls.listen.push({ text: "allow", language: "en" });
  const started = h.core.startVoice();
  await waitFor(() => h.calls.speak.some((item) => /^Permission requested/.test(item.text)));
  const prompt = h.calls.speak.find((item) => /^Permission requested/.test(item.text));
  assert.equal(prompt.language, "en");
  h.core.stop("test");
  await started;
});

test("a prompt starts in the configured primary language before any speech is heard", async () => {
  const h = makeHarness({
    sendPrompt: ({ core, target }) => {
      setTimeout(() => {
        core.handleEvent({
          type: "permission.asked",
          data: { id: "perm-primary", sessionID: target.id, action: "bash", resources: ["ls"], save: [] },
        });
      }, 0);
      return { promptId: "p1" };
    },
  });
  h.adapter.primaryLanguage = () => "en";
  h.calls.listen.push({ text: "allow" });
  const started = h.core.startVoice();
  try {
    await waitFor(() => h.calls.speak.some((item) => /^Permission requested/.test(item.text)));
    const prompt = h.calls.speak.find((item) => /^Permission requested/.test(item.text));
    assert.equal(prompt.language, "en");
  } finally {
    h.core.stop("test");
    await started;
  }
});

test("a form answer is resolved and completed even if completion races the reply", async () => {
  const h = makeHarness({
    sendPrompt: ({ core, target }) => {
      setTimeout(() => {
        core.handleEvent({
          type: "form.created",
          data: {
            form: {
              id: "form-1",
              sessionID: target.id,
              title: "Continue?",
              fields: [{ key: "confirm", type: "boolean" }],
            },
          },
        });
      }, 0);
      return { promptId: "p1" };
    },
    fetchAnswer: async () => "Form completed.",
  });
  const originalReply = h.adapter.replyForm;
  h.adapter.replyForm = async (target, form, key, value) => {
    await originalReply(target, form, key, value);
    h.core.handleEvent({ type: "session.execution.succeeded", data: { sessionID: target.id } });
  };
  h.calls.listen.push({ text: "please ask" });
  h.calls.listen.push({ text: "yes" });
  h.calls.listen.push({ text: "yes" });
  h.adapter.match = async (mode, transcript, options) => {
    if (mode === "confirm") return { answer: transcript === "yes" ? "yes" : "no" };
    return { matched: options[0] };
  };
  const started = h.core.startVoice();
  await waitFor(() => h.calls.speak.some((item) => item.text === "Form completed."));
  assert.equal(h.calls.replies.length, 1);
  assert.equal(h.calls.replies[0].kind, "form");
  assert.equal(h.calls.replies[0].key, "confirm");
  assert.equal(h.calls.replies[0].value, true);
  h.core.stop("test");
  await started;
});

test("a route change before send stops without submitting the transcript", async () => {
  let routeCurrent = true;
  const h = makeHarness();
  h.adapter.isRouteCurrent = async () => routeCurrent;
  h.calls.listen.push({ text: "should not send" });
  const originalListen = h.adapter.listen;
  h.adapter.listen = async (owner) => {
    const result = await originalListen(owner);
    routeCurrent = false;
    return result;
  };
  const started = h.core.startVoice();
  await waitFor(() => h.traces.some((item) => item.event === "route-changed"));
  await started;
  assert.equal(h.calls.prompts.length, 0);
  assert.equal(h.core.isVoiceActive(), false);
  assert.equal(h.core.getState(), STATES.OFF);
});

test("a route change during listening stops the operation and releases the daemon", async () => {
  let routeCurrent = true;
  const h = makeHarness({ isRouteCurrent: async () => routeCurrent, options: { routePollMs: 5 } });
  const waiting = deferred();
  h.calls.listen.push({ promise: waiting.promise });
  const started = h.core.startVoice();
  await waitFor(() => h.calls.listenOwners.length === 1);
  routeCurrent = false;
  await waitFor(() => h.core.getState() === STATES.OFF);
  waiting.resolve({ cancelled: true, text: "" });
  await started;
  assert.deepEqual(h.calls.prompts, []);
  assert.ok(h.calls.release >= 1);
  assert.ok(h.traces.some((item) => item.event === "route-changed"));
});

test("the route monitor uses injected timers and clears its timer on stop", async () => {
  const clock = makeFakeClock();
  let sets = 0;
  let clears = 0;
  const setTimeout = (fn, ms) => {
    sets += 1;
    return clock.setTimeout(fn, ms);
  };
  const clearTimeout = (id) => {
    clears += 1;
    clock.clearTimeout(id);
  };
  const h = makeHarness({
    voiceModeTimeoutMinutes: async () => 0,
    options: { setTimeout, clearTimeout, now: clock.now, routePollMs: 1000 },
  });
  const waiting = deferred();
  h.calls.listen.push({ promise: waiting.promise });
  const started = h.core.startVoice();
  await waitFor(() => h.calls.listenOwners.length === 1);
  assert.equal(sets, 1);
  await clock.advance(1000);
  await waitFor(() => sets === 2);
  h.core.stop("test");
  waiting.resolve({ cancelled: true, text: "" });
  await started;
  assert.equal(clears, 1);
});

test("a route change while thinking prevents answer fetch and speech", async () => {
  let routeCurrent = true;
  const h = makeHarness({
    isRouteCurrent: async () => routeCurrent,
    sendPrompt: () => ({ promptId: "p1" }),
    options: { routePollMs: 5 },
  });
  h.calls.listen.push({ text: "think" });
  const started = h.core.startVoice();
  await waitFor(() => h.calls.prompts.length === 1);
  routeCurrent = false;
  await waitFor(() => h.core.getState() === STATES.OFF);
  await started;
  assert.equal(h.calls.fetch, 0);
  assert.deepEqual(h.calls.speak, []);
  assert.ok(h.calls.release >= 1);
});

test("a route change inside beginTurn stops the prompt before send", async () => {
  let routeCurrent = true;
  const h = makeHarness({
    isRouteCurrent: async () => routeCurrent,
    beginTurn: () => {
      routeCurrent = false;
    },
  });
  h.calls.listen.push({ text: "must not send" });
  const started = h.core.startVoice();
  await waitFor(() => h.traces.some((item) => item.event === "route-changed"));
  await started;
  assert.deepEqual(h.calls.prompts, []);
  assert.ok(h.calls.release >= 1);
});

test("a route change at permission confirmation prevents the reply", async () => {
  let routeCurrent = true;
  const h = makeHarness({
    isRouteCurrent: async () => routeCurrent,
    sendPrompt: askPermission,
    match: async (mode, transcript, options) => {
      if (mode === "confirm" && transcript === "yes") {
        routeCurrent = false;
        return { mode, answer: "yes" };
      }
      if (mode === "confirm") return { mode, answer: "yes" };
      return { mode, matched: (options || [])[0] || null };
    },
  });
  h.calls.listen.push({ text: "go" }, { text: "allow" }, { text: "yes" });
  const started = h.core.startVoice();
  await waitFor(() => h.traces.some((item) => item.event === "route-changed"));
  await started;
  assert.deepEqual(h.calls.replies, []);
  assert.ok(h.calls.release >= 1);
});

test("a pending draft is reviewed and delivered by the core without losing an edit on route change", async () => {
  let routeCurrent = true;
  const reviewed = deferred();
  const h = makeHarness({
    isRouteCurrent: async () => routeCurrent,
    readPendingDraft: async () => "kept text",
    reviewDictation: async () => await reviewed.promise,
  });
  const started = h.core.startDictation();
  await waitFor(() => h.calls.reviewed.length === 1);
  routeCurrent = false;
  reviewed.resolve({ action: "send", text: "edited kept text" });
  await started;
  assert.deepEqual(h.calls.sent, []);
  assert.equal(h.calls.clearedDrafts, 1);
  assert.deepEqual(h.calls.draft.map((item) => item.text), ["edited kept text"]);
});

test("cancelling dictation while review is open stores exactly one draft", async () => {
  const reviewed = deferred();
  const h = makeHarness({ reviewDictation: async () => await reviewed.promise });
  h.calls.listen.push({ text: "one dictation", language: "en" });
  const started = h.core.startDictation();
  await waitFor(() => h.calls.reviewed.length === 1);
  h.core.cancelDictation();
  reviewed.resolve({ action: "stop" });
  await started;
  assert.deepEqual(h.calls.sent, []);
  assert.deepEqual(h.calls.draft.map((item) => item.text), ["one dictation"]);
});

test("a route change during dictation review prevents sending", async () => {
  let routeCurrent = true;
  const reviewed = deferred();
  const h = makeHarness({
    isRouteCurrent: async () => routeCurrent,
    reviewDictation: async () => await reviewed.promise,
  });
  h.calls.listen.push({ text: "dictated text" });
  const started = h.core.startDictation();
  await waitFor(() => h.calls.reviewed.length === 1);
  routeCurrent = false;
  reviewed.resolve({ action: "send", text: "edited text" });
  await started;
  assert.deepEqual(h.calls.sent, []);
  assert.equal(h.calls.draft.length, 1);
});

test("dispose cancels an active run but an inactive dispose sends nothing", async () => {
  const inactive = makeHarness();
  inactive.core.dispose();
  await tick();
  assert.equal(inactive.calls.hush, 0);
  assert.equal(inactive.calls.release, 0);
  assert.equal(await inactive.core.startVoice(), false);

  const h = makeHarness({
    sendPrompt: () => ({ promptId: "p1" }),
    reconcileTurn: () => null,
  });
  h.calls.listen.push({ text: "thinking..." });
  const started = h.core.startVoice();
  await waitFor(() => h.core.getState() === STATES.THINKING);
  h.core.dispose();
  await started;
  assert.equal(h.core.getState(), STATES.OFF);
  assert.equal(h.calls.release, 1);
});

test("stop during thinking exits without interrupting or speaking", async () => {
  const h = makeHarness({
    sendPrompt: () => ({ promptId: "p1" }),
    reconcileTurn: () => null,
  });
  h.calls.listen.push({ text: "long task" });
  const started = h.core.startVoice();
  await waitFor(() => h.core.getState() === STATES.THINKING);
  h.core.stop("toggle-off");
  await started;
  assert.equal(h.core.getState(), STATES.OFF);
  assert.equal(h.core.isVoiceActive(), false);
  assert.equal(h.calls.fetch, 0);
  assert.equal(h.calls.speak.length, 0);
  assert.equal(h.calls.hush, 0);
  assert.equal(h.calls.release, 1);
});

test("a stale dictation completion cannot clear a newer voice run", async () => {
  const firstSession = deferred();
  const secondSession = deferred();
  let ensureCalls = 0;
  const h = makeHarness();
  h.adapter.ensureSession = async () => {
    ensureCalls += 1;
    return ensureCalls === 1 ? await firstSession.promise : await secondSession.promise;
  };
  const dictation = h.core.startDictation();
  await tick();
  assert.equal(h.core.isDictating(), true);
  assert.equal(await h.core.startVoice(), false);
  h.core.cancelDictation();
  assert.equal(h.core.getState(), STATES.OFF);
  const voice = h.core.startVoice();
  assert.equal(h.core.isVoiceActive(), true);
  assert.equal(h.core.getState(), STATES.STARTING);
  firstSession.resolve({ id: "ses_old" });
  await dictation;
  await tick(10);
  assert.equal(h.core.isVoiceActive(), true);
  assert.equal(h.core.getOperation().sessionId, "");
  secondSession.resolve({ id: "ses_new" });
  await waitFor(() => h.core.getOperation() && h.core.getOperation().sessionId === "ses_new");
  h.core.stop("test");
  await voice;
});

test("review preference failures fail closed and keep the transcript as a draft", async () => {
  const h = makeHarness();
  h.adapter.shouldAutoSend = async () => {
    throw new Error("config unreadable");
  };
  h.adapter.reviewTranscript = async ({ text }) => {
    return { action: "stop" };
  };
  h.calls.listen.push({ text: "Do not auto send" });
  const started = h.core.startVoice();
  await waitFor(() => h.calls.draft.length === 1);
  assert.equal(h.calls.prompts.length, 0);
  assert.equal(h.calls.draft[0].text, "Do not auto send");
  await started;
  assert.equal(h.core.getState(), STATES.OFF);
});

test("voice mode stops after the configured idle timeout and releases the daemon", async () => {
  const clock = makeFakeClock();
  const h = makeHarness({
    voiceModeTimeoutMinutes: async () => 15,
    options: {
      setTimeout: clock.setTimeout,
      clearTimeout: clock.clearTimeout,
      now: clock.now,
      routePollMs: 7 * 24 * 60 * 60_000,
    },
  });
  const started = h.core.startVoice();
  await waitFor(() => h.calls.listenOwners.length === 1);
  assert.equal(h.core.getState(), STATES.LISTENING);
  await clock.advance(14 * 60_000);
  assert.equal(h.core.isVoiceActive(), true);
  await clock.advance(60_001);
  await waitFor(() => h.core.getState() === STATES.OFF);
  assert.equal(h.core.isVoiceActive(), false);
  assert.equal(h.calls.release, 1);
  const stopTrace = h.traces.find((item) => item.event === "voice-stop");
  assert.equal(stopTrace && stopTrace.value, "voice-timeout");
  assert.ok(h.toasts.some((item) => /stopped after 15 minutes without speech/.test(item.message)));
  assert.equal(h.calls.prompts.length, 0);
  await started;
});

test("a no-speech timeout keeps the same idle deadline", async () => {
  const clock = makeFakeClock();
  const h = makeHarness({
    voiceModeTimeoutMinutes: async () => 15,
    options: {
      setTimeout: clock.setTimeout,
      clearTimeout: clock.clearTimeout,
      now: clock.now,
      routePollMs: 7 * 24 * 60 * 60_000,
    },
  });
  let releasePending;
  const pending = { promise: new Promise((resolve) => (releasePending = resolve)) };
  h.calls.listen.push({ reason: "no_speech_timeout" }, pending);
  const started = h.core.startVoice();
  await waitFor(() => h.calls.listenOwners.length === 2);
  await clock.advance(10 * 60_000);
  assert.equal(h.core.isVoiceActive(), true);
  releasePending({ reason: "no_speech_timeout" });
  await waitFor(() => h.calls.listenOwners.length === 3);
  await clock.advance(5 * 60_000 + 1);
  await waitFor(() => h.core.getState() === STATES.OFF);
  assert.equal(h.core.isVoiceActive(), false);
  const stopTrace = h.traces.find((item) => item.event === "voice-stop");
  assert.equal(stopTrace && stopTrace.value, "voice-timeout");
  await started;
});

test("a wake word continues listening without sending a prompt", async () => {
  const h = makeHarness();
  h.calls.listen.push({ text: "", dropped: "wake", wake: true });
  const started = h.core.startVoice();
  await waitFor(() => h.calls.listenOwners.length === 2);
  assert.equal(h.core.isVoiceActive(), true);
  assert.equal(h.core.getState(), STATES.LISTENING);
  assert.equal(h.calls.prompts.length, 0);
  assert.ok(h.traces.some((item) => item.event === "listen-wake" && item.value === "heard"));
  h.core.stop("test");
  await started;
});

test("the idle timer does not run while the session is busy after a no-speech result", async () => {
  const clock = makeFakeClock();
  let busy = false;
  const h = makeHarness({
    voiceModeTimeoutMinutes: async () => 15,
    isSessionBusy: () => busy,
    options: {
      setTimeout: clock.setTimeout,
      clearTimeout: clock.clearTimeout,
      now: clock.now,
      transientDelayMs: 20 * 60_000,
      routePollMs: 7 * 24 * 60 * 60_000,
    },
  });
  h.calls.listen.push(() => {
    busy = true;
    return { reason: "no_speech_timeout" };
  });
  const started = h.core.startVoice();
  await waitFor(() => h.core.getDetail() === "session busy");
  await clock.advance(16 * 60_000);
  assert.equal(h.core.isVoiceActive(), true);
  assert.equal(h.core.getState(), STATES.LISTENING);
  h.core.stop("test");
  await started;
});

test("an accepted utterance resets the idle timeout", async () => {
  const clock = makeFakeClock();
  const h = makeHarness({
    voiceModeTimeoutMinutes: async () => 15,
    sendPrompt: ({ core, target }) => {
      setTimeout(() => {
        core.handleEvent({ type: "session.execution.succeeded", data: { sessionID: target.id } });
      }, 0);
      return { promptId: "p1" };
    },
    options: {
      setTimeout: clock.setTimeout,
      clearTimeout: clock.clearTimeout,
      now: clock.now,
      routePollMs: 7 * 24 * 60 * 60_000,
    },
  });
  let resolveListen;
  const first = { promise: new Promise((resolve) => (resolveListen = resolve)) };
  h.calls.listen.push(first);
  const started = h.core.startVoice();
  await waitFor(() => h.calls.listenOwners.length === 1);
  await clock.advance(10 * 60_000);
  assert.equal(h.core.isVoiceActive(), true);
  resolveListen({ text: "Bonjour" });
  await waitFor(() => h.calls.speak.length === 1);
  await waitFor(() => h.calls.listenOwners.length === 2);
  await clock.advance(10 * 60_000);
  assert.equal(h.core.isVoiceActive(), true);
  await clock.advance(5 * 60_000 + 1);
  await waitFor(() => h.core.getState() === STATES.OFF);
  assert.equal(h.core.isVoiceActive(), false);
  await started;
});

test("a zero voice mode timeout disables the timer", async () => {
  const clock = makeFakeClock();
  const h = makeHarness({
    voiceModeTimeoutMinutes: async () => 0,
    options: {
      setTimeout: clock.setTimeout,
      clearTimeout: clock.clearTimeout,
      now: clock.now,
      routePollMs: 7 * 24 * 60 * 60_000,
    },
  });
  const started = h.core.startVoice();
  await waitFor(() => h.calls.listenOwners.length === 1);
  await clock.advance(24 * 60 * 60_000);
  assert.equal(h.core.isVoiceActive(), true);
  assert.equal(h.core.getState(), STATES.LISTENING);
  h.core.stop("test");
  await started;
});

test("a live timeout change re-arms the idle timer", async () => {
  const clock = makeFakeClock();
  let minutes = 15;
  const h = makeHarness({
    voiceModeTimeoutMinutes: async () => minutes,
    options: {
      setTimeout: clock.setTimeout,
      clearTimeout: clock.clearTimeout,
      now: clock.now,
      routePollMs: 7 * 24 * 60 * 60_000,
    },
  });
  let releasePending;
  const pending = { promise: new Promise((resolve) => (releasePending = resolve)) };
  h.calls.listen.push(pending);
  const started = h.core.startVoice();
  await waitFor(() => h.calls.listenOwners.length === 1);
  await clock.advance(10 * 60_000);
  assert.equal(h.core.isVoiceActive(), true);
  minutes = 5;
  releasePending({ reason: "no_speech_timeout" });
  await waitFor(() => h.core.getState() === STATES.OFF);
  assert.equal(h.core.isVoiceActive(), false);
  const stopTrace = h.traces.find((item) => item.event === "voice-stop");
  assert.equal(stopTrace && stopTrace.value, "voice-timeout");
  assert.equal(h.calls.listenOwners.length, 1);
  await started;
});

test("a locked workstation stops voice mode and releases the daemon", async () => {
  const clock = makeFakeClock();
  const h = makeHarness({
    shouldStopForLock: async () => true,
    options: {
      setTimeout: clock.setTimeout,
      clearTimeout: clock.clearTimeout,
      now: clock.now,
      lockPollMs: 5000,
      routePollMs: 7 * 24 * 60 * 60_000,
    },
  });
  const started = h.core.startVoice();
  await waitFor(() => h.calls.listenOwners.length === 1);
  await clock.advance(5000);
  await waitFor(() => h.core.getState() === STATES.OFF);
  assert.equal(h.core.isVoiceActive(), false);
  assert.equal(h.calls.release, 1);
  const stopTrace = h.traces.find((item) => item.event === "voice-stop");
  assert.equal(stopTrace && stopTrace.value, "workstation-locked");
  assert.ok(h.traces.some((item) => item.event === "workstation-locked"));
  assert.ok(h.toasts.some((item) => /Windows was locked/.test(item.message)));
  assert.equal(h.calls.prompts.length, 0);
  await started;
});

test("lock polling keeps voice mode when stop is off and ends with voice mode", async () => {
  const clock = makeFakeClock();
  let checks = 0;
  const h = makeHarness({
    shouldStopForLock: async () => {
      checks += 1;
      return false;
    },
    options: {
      setTimeout: clock.setTimeout,
      clearTimeout: clock.clearTimeout,
      now: clock.now,
      lockPollMs: 1000,
      routePollMs: 7 * 24 * 60 * 60_000,
    },
  });
  const started = h.core.startVoice();
  await waitFor(() => h.calls.listenOwners.length === 1);
  await clock.advance(3500);
  assert.equal(checks, 3);
  assert.equal(h.core.isVoiceActive(), true);
  h.core.stop("test");
  await started;
  const afterStop = checks;
  await clock.advance(5000);
  assert.equal(checks, afterStop);
});

test("a lock check error is traced and keeps voice mode active", async () => {
  const clock = makeFakeClock();
  let checks = 0;
  const h = makeHarness({
    shouldStopForLock: async () => {
      checks += 1;
      if (checks === 1) throw new Error("daemon down");
      return false;
    },
    options: {
      setTimeout: clock.setTimeout,
      clearTimeout: clock.clearTimeout,
      now: clock.now,
      lockPollMs: 1000,
      routePollMs: 7 * 24 * 60 * 60_000,
    },
  });
  const started = h.core.startVoice();
  await waitFor(() => h.calls.listenOwners.length === 1);
  await clock.advance(1000);
  await waitFor(() => h.traces.some((item) => item.event === "lock-check-fail"));
  assert.equal(h.core.isVoiceActive(), true);
  await clock.advance(1000);
  assert.equal(checks, 2);
  assert.equal(h.core.isVoiceActive(), true);
  h.core.stop("test");
  await started;
});

test("voice mode plays the start beep before listening", async () => {
  let beepCount = 0;
  let resolveBeep;
  const beepGate = new Promise((resolve) => (resolveBeep = resolve));
  let listenAtBeep = -1;
  let beepOwner = null;
  const h = makeHarness({
    beep: async ({ owner, calls }) => {
      beepCount += 1;
      beepOwner = owner;
      listenAtBeep = calls.listenOwners.length;
      await beepGate;
      return { played: true, beep_ms: 140, output_device: "Speakers Test", output_fallback: false };
    },
  });
  const started = h.core.startVoice();
  await waitFor(() => beepCount === 1);
  assert.equal(h.calls.listenOwners.length, 0);
  resolveBeep();
  await waitFor(() => h.calls.listenOwners.length === 1);
  assert.equal(listenAtBeep, 0);
  assert.deepEqual(beepOwner, h.calls.claimOwners[0]);
  assert.ok(h.traces.some((item) => item.event === "beep-done" && /device=Speakers Test/.test(item.value)));
  h.core.stop("test");
  await started;
});

test("the start beep waits until the daemon reports models ready", async () => {
  let resolveReady;
  const readyGate = new Promise((resolve) => (resolveReady = resolve));
  let beepCount = 0;
  let readyResolved = false;
  const h = makeHarness({
    ensureDaemon: async () => {
      await readyGate;
      readyResolved = true;
      return true;
    },
    beep: async () => {
      beepCount += 1;
      assert.equal(readyResolved, true);
      return { played: true, beep_ms: 140, output_device: "Speakers Test", output_fallback: false };
    },
  });
  const started = h.core.startVoice();
  await tick(10);
  assert.equal(beepCount, 0);
  resolveReady();
  await waitFor(() => beepCount === 1);
  h.core.stop("test");
  await started;
});

test("a beep failure never stops voice mode", async () => {
  const h = makeHarness({
    beep: async () => {
      throw new Error("no output");
    },
  });
  const started = h.core.startVoice();
  await waitFor(() => h.calls.listenOwners.length === 1);
  assert.equal(h.core.isVoiceActive(), true);
  assert.ok(h.traces.some((item) => item.event === "beep-fail"));
  h.core.stop("test");
  await started;
});

test("a fatal recognition worker error stops without retrying", async () => {
  const h = makeHarness();
  h.calls.listen.push({ error: "inference worker timed out", fatal: true });
  const started = h.core.startVoice();
  await waitFor(() => h.core.getState() === STATES.ERROR);
  await started;
  assert.equal(h.calls.listenOwners.length, 1);
  assert.equal(h.core.isVoiceActive(), false);
});

test("a fatal speech worker error stops without replaying the answer", async () => {
  const h = makeHarness({
    sendPrompt: ({ core, target }) => {
      setTimeout(() => core.handleEvent({ type: "session.execution.succeeded", data: { sessionID: target.id } }), 0);
      return { promptId: "p1" };
    },
  });
  let attempts = 0;
  h.adapter.speak = async () => {
    attempts += 1;
    return { error: "inference worker timed out", fatal: true, spoken_chunks: 0 };
  };
  h.calls.listen.push({ text: "speak once" });
  const started = h.core.startVoice();
  await waitFor(() => h.core.getState() === STATES.ERROR);
  await started;
  assert.equal(attempts, 1);
});

test("a listen failure restarts a stopped daemon and keeps voice mode", async () => {
  const h = makeHarness({
    sendPrompt: ({ core, target }) => {
      setTimeout(() => {
        core.handleEvent({ type: "session.execution.succeeded", data: { sessionID: target.id } });
      }, 0);
      return { promptId: "p1" };
    },
  });
  h.calls.listen.push(() => {
    throw new Error("ECONNREFUSED");
  });
  h.calls.listen.push({ text: "try again" });
  const started = h.core.startVoice();
  await waitFor(() => h.calls.speak.length === 1);
  assert.deepEqual(h.calls.prompts, ["try again"]);
  assert.equal(h.calls.ensureDaemon, 3);
  assert.equal(h.toasts.some((item) => /Listening failed/.test(item.message)), false);
  h.core.stop("test");
  await started;
});

test("a listen failure still reports when the daemon cannot restart", async () => {
  let ensureCalls = 0;
  const h = makeHarness({
    ensureDaemon: async () => {
      ensureCalls += 1;
      return ensureCalls === 1;
    },
    options: { maxTransientFailures: 1, transientDelayMs: 5 },
  });
  h.calls.listen.push(() => {
    throw new Error("ECONNREFUSED");
  });
  const started = h.core.startVoice();
  await waitFor(() => h.core.getState() === STATES.ERROR);
  assert.ok(h.toasts.some((item) => /Listening failed/.test(item.message)));
  await started;
});

test("a busy session blocks capture until it becomes idle", async () => {
  let busy = true;
  const h = makeHarness({
    isSessionBusy: () => busy,
    sendPrompt: ({ core, target }) => {
      setTimeout(() => {
        core.handleEvent({ type: "session.execution.succeeded", data: { sessionID: target.id } });
      }, 0);
      return { promptId: "p1" };
    },
  });
  h.calls.listen.push({ text: "sent after idle" });
  const started = h.core.startVoice();
  await waitFor(() => h.core.getState() === STATES.LISTENING && h.core.getDetail() === "session busy");
  await tick(15);
  assert.equal(h.calls.listen.length, 1);
  assert.equal(h.calls.prompts.length, 0);
  busy = false;
  await waitFor(() => h.calls.speak.length === 1);
  assert.deepEqual(h.calls.prompts, ["sent after idle"]);
  h.core.stop("test");
  await started;
});

test("answer selection uses the prompt and baseline, never timestamps", () => {
  const baselineIds = ["u0", "a0"];
  const turn = { promptId: "u1", text: "voice prompt", baselineIds };
  const message = (id, type, extra = {}) => ({ id, type, ...extra });
  const answer = message("a2", "assistant", {
    finish: "stop",
    time: { created: 10 },
    content: [{ type: "text", text: "Exact voice answer" }],
  });
  const items = [
    answer,
    message("a1", "assistant", { finish: "tool-calls", content: [] }),
    message("u1", "user", { text: "voice prompt" }),
    message("a0", "assistant", { finish: "stop", content: [{ type: "text", text: "Old answer" }] }),
    message("u0", "user", { text: "old prompt" }),
  ];
  const found = selectTurnAnswer(items, turn);
  assert.equal(found.status, "found");
  assert.equal(found.text, "Exact voice answer");

  const streaming = [{ ...answer, finish: undefined }, items[1], items[2], items[3]];
  assert.equal(selectTurnAnswer(streaming, turn).status, "pending");

  const failed = [{ ...answer, finish: "error" }, items[1], items[2], items[3]];
  assert.equal(selectTurnAnswer(failed, turn).status, "invalid");

  const concurrent = [
    message("a3", "assistant", { finish: "stop", content: [{ type: "text", text: "Typed answer" }] }),
    message("u2", "user", { text: "typed prompt" }),
    answer,
    message("u1", "user", { text: "voice prompt" }),
    items[3],
  ];
  assert.equal(selectTurnAnswer(concurrent, turn).status, "ambiguous");

  const noPromptId = { ...turn, promptId: "" };
  assert.equal(selectTurnAnswer(items, noPromptId).status, "found");
  const wrongText = { ...noPromptId, text: "different prompt" };
  assert.equal(selectTurnAnswer(items, wrongText).status, "ambiguous");

  const oldOnly = items.slice(3);
  assert.equal(selectTurnAnswer(oldOnly, turn).status, "pending");
  const identicalTyped = [
    answer,
    message("u9", "user", { text: "voice prompt" }),
    items[3],
    items[4],
  ];
  assert.equal(selectTurnAnswer(identicalTyped, turn).status, "pending");
  const empty = [{ ...answer, content: [{ type: "reasoning", text: "hidden" }] }, items[1], items[2]];
  assert.equal(selectTurnAnswer(empty, turn).status, "empty");
});

test("turn timeout stops voice without speaking stale content", async () => {
  const h = makeHarness({
    sendPrompt: () => ({ promptId: "p1" }),
    reconcileTurn: () => null,
    options: { idleTimeoutMs: 30, turnPollMs: 5 },
  });
  h.calls.listen.push({ text: "never finishes" });
  const started = h.core.startVoice();
  await waitFor(() => h.core.getState() === STATES.ERROR);
  await started;
  assert.match(h.core.getDetail(), /timed out/);
  assert.equal(h.calls.speak.length, 0);
  assert.equal(h.calls.fetch, 0);
});

test("a session that keeps working never times out", async () => {
  let busy = false;
  const h = makeHarness({
    isSessionBusy: () => busy,
    sendPrompt: () => {
      busy = true;
      return { promptId: "p1" };
    },
    options: { idleTimeoutMs: 20, turnPollMs: 5 },
  });
  h.calls.listen.push({ text: "long task" });
  const started = h.core.startVoice();
  await waitFor(() => h.core.getState() === STATES.THINKING);
  await tick(120);
  assert.equal(h.core.getState(), STATES.THINKING);
  h.core.handleEvent({ type: "session.execution.succeeded", data: { sessionID: "ses_test" } });
  await waitFor(() => h.calls.speak.length === 1);
  h.core.stop("test");
  await started;
});

function succeedSoon({ core, target }) {
  setTimeout(() => core.handleEvent({ type: "session.execution.succeeded", data: { sessionID: target.id } }), 0);
  return { promptId: "p1" };
}

test("a partly spoken answer is not repeated", async () => {
  const h = makeHarness({ sendPrompt: succeedSoon });
  let speaks = 0;
  h.adapter.speak = async () => {
    speaks += 1;
    return { error: "device lost", chunks: 3, spoken_chunks: 1 };
  };
  h.calls.listen.push({ text: "hello" });
  const started = h.core.startVoice();
  await waitFor(() => h.calls.listenOwners.length === 2);
  assert.equal(speaks, 1);
  h.core.stop("test");
  await started;
});

test("losing voice to another window stops without retrying", async () => {
  const h = makeHarness({ sendPrompt: succeedSoon });
  let speaks = 0;
  h.adapter.speak = async () => {
    speaks += 1;
    throw Object.assign(new Error("another window is using voice"), { code: "not_owner" });
  };
  h.calls.listen.push({ text: "hello" });
  await h.core.startVoice();
  assert.equal(speaks, 1);
  assert.equal(h.core.getState(), STATES.OFF);
  assert.ok(h.toasts.some((item) => /another window/.test(item.message)));
});

test("the daemon is checked again before the answer is spoken", async () => {
  const h = makeHarness({ sendPrompt: succeedSoon });
  let checks = 0;
  h.adapter.ensureDaemon = async () => {
    checks += 1;
    return true;
  };
  h.calls.listen.push({ text: "hello" });
  const started = h.core.startVoice();
  await waitFor(() => h.calls.speak.length === 1);
  assert.equal(checks, 2);
  h.core.stop("test");
  await started;
});

function permissionOptions() {
  return async (mode, transcript, options) =>
    mode === "confirm" ? { answer: transcript === "yes" ? "yes" : "no" } : { matched: options ? options[0] : null };
}

test("a permission seen only by the poll is asked once, even if its event arrives late", async () => {
  let busy = false;
  const permission = { id: "perm-poll", sessionID: "ses_test", action: "bash", resources: ["ls"], save: [] };
  const h = makeHarness({
    isSessionBusy: () => busy,
    pendingPrompts: () => [{ type: "permission.asked", data: permission }],
    sendPrompt: () => {
      busy = true;
      return { promptId: "p1" };
    },
    options: { promptPollMs: 5, turnPollMs: 5 },
  });
  const originalReply = h.adapter.replyPermission;
  h.adapter.replyPermission = async (target, data, decision) => {
    await originalReply(target, data, decision);
    // The subscription event for the same permission arrives after the poll already handled it.
    h.core.handleEvent({ type: "permission.asked", data: permission });
    busy = false;
    h.core.handleEvent({ type: "session.execution.succeeded", data: { sessionID: target.id } });
  };
  h.adapter.match = permissionOptions();
  h.calls.listen.push({ text: "run it", language: "en" });
  h.calls.listen.push({ text: "yes" });
  h.calls.listen.push({ text: "yes" });
  const started = h.core.startVoice();
  try {
    await waitFor(() => h.calls.speak.some((item) => item.text === "Final answer."));
    await tick(20);
    assert.ok(h.calls.pendingPolls >= 1);
    assert.equal(h.calls.replies.length, 1);
    assert.equal(h.calls.replies[0].data.id, "perm-poll");
    assert.equal(h.calls.replies[0].decision, "once");
  } finally {
    h.core.stop("test");
    await started;
  }
});

test("a permission listed by the poll after its event was handled is not asked again", async () => {
  let busy = false;
  const permission = { id: "perm-both", sessionID: "ses_test", action: "bash", resources: ["ls"], save: [] };
  const h = makeHarness({
    isSessionBusy: () => busy,
    pendingPrompts: () => [{ type: "permission.asked", data: permission }],
    sendPrompt: ({ core }) => {
      busy = true;
      setTimeout(() => core.handleEvent({ type: "permission.asked", data: permission }), 0);
      return { promptId: "p1" };
    },
    options: { promptPollMs: 5, turnPollMs: 5 },
  });
  const originalReply = h.adapter.replyPermission;
  h.adapter.replyPermission = async (target, data, decision) => {
    await originalReply(target, data, decision);
    // The server still lists the permission for a moment after the reply.
    setTimeout(() => {
      busy = false;
      h.core.handleEvent({ type: "session.execution.succeeded", data: { sessionID: target.id } });
    }, 30);
  };
  h.adapter.match = permissionOptions();
  h.calls.listen.push({ text: "run it", language: "en" });
  h.calls.listen.push({ text: "yes" });
  h.calls.listen.push({ text: "yes" });
  const started = h.core.startVoice();
  try {
    await waitFor(() => h.calls.speak.some((item) => item.text === "Final answer."));
    assert.ok(h.calls.pendingPolls >= 1);
    assert.equal(h.calls.replies.length, 1);
    assert.equal(h.calls.replies[0].data.id, "perm-both");
  } finally {
    h.core.stop("test");
    await started;
  }
});

const askPermission = ({ core, target }) => {
  setTimeout(() => {
    core.handleEvent({ type: "permission.asked", data: { id: "perm-1", sessionID: target.id, action: "bash" } });
  }, 0);
  return { promptId: "p1" };
};

test("a stale completion does not end the next turn", async () => {
  let reconciles = 0;
  const h = makeHarness({
    sendPrompt: () => ({ promptId: "p1" }),
    reconcileTurn: ({ core, target }) => {
      reconciles += 1;
      if (reconciles > 1) return null;
      const event = { type: "session.execution.succeeded", data: { sessionID: target.id } };
      core.handleEvent(event);
      return event;
    },
    options: { idleTimeoutMs: 5000 },
  });
  h.calls.listen.push({ text: "one" }, { text: "two" });
  const started = h.core.startVoice();
  await waitFor(() => h.calls.prompts.length === 2);
  await tick(60);
  assert.equal(h.calls.fetch, 1);
  assert.equal(h.core.getState(), STATES.THINKING);
  h.core.stop("test");
  await started;
});

test("a failed send and a busy session keep the transcript", async () => {
  let busyChecks = 0;
  const failing = makeHarness({
    sendPrompt: () => {
      throw new Error("send failed");
    },
  });
  const busy = makeHarness({
    isSessionBusy: () => {
      busyChecks += 1;
      return busyChecks === 2;
    },
  });
  for (const h of [failing, busy]) {
    h.calls.listen.push({ text: "keep me" });
    const started = h.core.startVoice();
    await waitFor(() => h.calls.draft.length === 1);
    assert.equal(h.calls.draft[0].text, "keep me");
    assert.equal(h.core.isVoiceActive(), true);
    h.core.stop("test");
    await started;
  }
});

test("a review that fails keeps the transcript, and an inserted one is not kept twice", async () => {
  const outcomes = [
    [() => { throw new Error("no composer"); }, 1, STATES.ERROR],
    [() => ({ action: "inserted" }), 0, STATES.OFF],
  ];
  for (const [reviewTranscript, drafts, state] of outcomes) {
    const h = makeHarness({ reviewTranscript });
    h.adapter.shouldAutoSend = async () => false;
    h.calls.listen.push({ text: "review me" });
    await h.core.startVoice();
    assert.equal(h.calls.draft.length, drafts);
    assert.equal(h.core.getState(), state);
  }
});

test("a transcript is kept when the session changes after it was heard", async () => {
  let routes = 0;
  const h = makeHarness();
  h.adapter.isRouteCurrent = async () => {
    routes += 1;
    return routes === 1;
  };
  h.calls.listen.push({ text: "keep these words", language: "en" });
  await h.core.startVoice();
  assert.deepEqual(h.calls.draft.map((item) => item.text), ["keep these words"]);
  assert.equal(h.calls.prompts.length, 0);
  assert.equal(h.core.getState(), STATES.OFF);
});

test("a transcript is kept when the session changes while the review dialog is open", async () => {
  let routes = 0;
  const h = makeHarness();
  h.adapter.shouldAutoSend = async () => false;
  h.adapter.isRouteCurrent = async () => {
    routes += 1;
    return routes < 3;
  };
  h.adapter.reviewTranscript = async (text) => ({ action: "send", text: `${text} edited` });
  h.calls.listen.push({ text: "keep these words", language: "en" });
  await h.core.startVoice();
  assert.deepEqual(h.calls.draft.map((item) => item.text), ["keep these words edited"]);
  assert.equal(h.calls.prompts.length, 0);
  assert.equal(h.core.getState(), STATES.OFF);
});

test("a review finished after voice mode stopped keeps the edited text", async () => {
  const clock = makeFakeClock();
  const review = deferred();
  const h = makeHarness({
    shouldStopForLock: async () => true,
    options: {
      setTimeout: clock.setTimeout,
      clearTimeout: clock.clearTimeout,
      now: clock.now,
      lockPollMs: 1000,
      routePollMs: 7 * 24 * 60 * 60_000,
    },
  });
  h.adapter.shouldAutoSend = async () => false;
  h.adapter.reviewTranscript = async () => await review.promise;
  h.calls.listen.push({ text: "review me", language: "en" });
  const started = h.core.startVoice();
  await waitFor(() => h.core.getState() === STATES.REVIEWING);
  await clock.advance(1000);
  await waitFor(() => h.core.getState() === STATES.OFF);
  review.resolve({ action: "send", text: "review me edited" });
  await started;
  assert.deepEqual(h.calls.draft.map((item) => item.text), ["review me edited"]);
  assert.equal(h.calls.prompts.length, 0);
  assert.equal(h.core.getState(), STATES.OFF);
});

test("dictation keeps the transcript when the review fails or the send fails", async () => {
  const noComposer = makeHarness({
    reviewDictation: async () => {
      throw new Error("No active composer to insert into.");
    },
  });
  noComposer.calls.listen.push({ text: "dictate me", language: "en" });
  await noComposer.core.startDictation();
  assert.deepEqual(noComposer.calls.draft.map((item) => item.text), ["dictate me"]);
  assert.equal(noComposer.core.getState(), STATES.OFF);

  const sendFails = makeHarness({
    reviewDictation: async () => ({ action: "send", text: "dictate me edited" }),
  });
  sendFails.adapter.sendDictation = async () => {
    throw new Error("send failed");
  };
  sendFails.calls.listen.push({ text: "dictate me", language: "en" });
  await sendFails.core.startDictation();
  assert.deepEqual(sendFails.calls.draft.map((item) => item.text), ["dictate me edited"]);
  assert.equal(sendFails.core.getState(), STATES.OFF);

  const inserted = makeHarness({ reviewDictation: async () => ({ action: "done" }) });
  inserted.calls.listen.push({ text: "dictate me", language: "en" });
  await inserted.core.startDictation();
  assert.equal(inserted.calls.draft.length, 0);
});

test("a cancelled review keeps exactly one draft and a sent prompt keeps none", async () => {
  const cancelled = makeHarness({ reviewTranscript: async () => ({ action: "stop" }) });
  cancelled.adapter.shouldAutoSend = async () => false;
  cancelled.calls.listen.push({ text: "review me", language: "en" });
  await cancelled.core.startVoice();
  assert.deepEqual(cancelled.calls.draft.map((item) => item.text), ["review me"]);

  const sent = makeHarness();
  sent.calls.listen.push({ text: "send me", language: "en" });
  const started = sent.core.startVoice();
  await waitFor(() => sent.calls.prompts.length === 1);
  sent.core.stop("test");
  await started;
  assert.equal(sent.calls.draft.length, 0);
});

test("a permission wakes the daemon and notices that voice moved away", async () => {
  const h = makeHarness({ sendPrompt: askPermission });
  let ensured = 0;
  h.adapter.ensureDaemon = async () => {
    ensured += 1;
    return true;
  };
  h.adapter.speak = async () => {
    throw Object.assign(new Error("another window is using voice"), { code: "not_owner" });
  };
  h.calls.listen.push({ text: "go" });
  await h.core.startVoice();
  assert.equal(ensured, 2);
  assert.ok(h.toasts.some((item) => /moved to another window/.test(item.message)));
  assert.equal(h.core.getState(), STATES.OFF);
});

test("paused ends when the prompt was answered on screen", async () => {
  let sent = false;
  let pending = true;
  const permission = { type: "permission.asked", data: { id: "perm-1", sessionID: "ses_test", action: "bash" } };
  const h = makeHarness({
    sendPrompt: () => {
      sent = true;
      return { promptId: "p1" };
    },
    isSessionBusy: () => sent,
    pendingPrompts: () => (pending ? [permission] : []),
    match: () => ({ matched: null }),
    options: { promptPollMs: 5 },
  });
  h.calls.listen.push({ text: "go" }, { text: "hmm" });
  const started = h.core.startVoice();
  await waitFor(() => h.core.getState() === STATES.PAUSED);
  await tick(40);
  assert.equal(h.core.getState(), STATES.PAUSED);
  pending = false;
  await waitFor(() => h.core.getState() === STATES.THINKING);
  h.core.stop("test");
  await started;
});

test("question content never reaches a trace or a state detail", async () => {
  const h = makeHarness({
    sendPrompt: ({ core, target }) => {
      setTimeout(() => {
        const field = { key: "k", type: "string", options: [{ label: "SECRETLABEL", value: "v" }] };
        core.handleEvent({ type: "form.created", data: { form: { id: "f1", sessionID: target.id, fields: [field] } } });
      }, 0);
      return { promptId: "p1" };
    },
  });
  h.calls.listen.push({ text: "go" }, { text: "first" }, { text: "yes" });
  const started = h.core.startVoice();
  await waitFor(() => h.calls.replies.length === 1);
  await tick(5);
  assert.equal(JSON.stringify(h.traces).includes("SECRETLABEL"), false);
  assert.equal(JSON.stringify(h.stateHistory).includes("SECRETLABEL"), false);
  h.core.stop("test");
  await started;
});

for (const autoSend of [true, false]) {
  test(`a spoken stop command leaves voice mode and sends nothing (autoSend ${autoSend})`, async () => {
    const h = makeHarness();
    h.adapter.shouldAutoSend = async () => autoSend;
    h.calls.listen.push({ text: "Arrête.", language: "fr", command: "stop", command_explicit: false });
    await h.core.startVoice();
    assert.deepEqual(h.calls.speak, [{ text: "Mode vocal arrêté.", language: "fr" }]);
    assert.equal(h.calls.prompts.length, 0);
    assert.equal(h.calls.draft.length, 0);
    assert.equal(h.calls.release, 1);
    assert.equal(h.core.getState(), STATES.OFF);
  });
}

test("a stop command still stops when its confirmation hangs or fails", async () => {
  const speakers = [
    () => new Promise(() => {}),
    async () => {
      throw new Error("no output");
    },
  ];
  for (const speak of speakers) {
    const h = makeHarness({ options: { stopSpeechMs: 20 } });
    h.adapter.speak = speak;
    h.calls.listen.push({ text: "stop", language: "en", command: "stop", command_explicit: false });
    await h.core.startVoice();
    assert.equal(h.core.getState(), STATES.OFF);
  }
});

test("an explicit stop during a permission answers nothing, and a bare stop denies", async () => {
  const explicit = makeHarness({ sendPrompt: askPermission });
  explicit.calls.listen.push(
    { text: "go" },
    { text: "stop voice mode", language: "en", command: "stop", command_explicit: true },
  );
  await explicit.core.startVoice();
  assert.equal(explicit.calls.replies.length, 0);
  assert.equal(explicit.core.getState(), STATES.OFF);

  for (const phrase of ["stop", "arrête"]) {
    const bare = makeHarness({ sendPrompt: askPermission });
    bare.calls.listen.push({ text: "go" }, { text: phrase, command: "stop", command_explicit: false });
    const started = bare.core.startVoice();
    await waitFor(() => bare.calls.replies.length === 1);
    assert.equal(bare.calls.replies[0].decision, "reject", phrase);
    bare.core.stop("test");
    await started;
  }
});

test("dictation keeps the word stop as text", async () => {
  const h = makeHarness();
  h.calls.listen.push({ text: "Stop.", language: "en", command: "stop", command_explicit: false });
  await h.core.startDictation();
  assert.equal(h.calls.reviewed[0].text, "Stop.");
});

test("an uncertain transcript is read back and sent only after a clear yes", async () => {
  const h = makeHarness();
  h.calls.listen.push(
    { text: "Lance les tests", language: "fr", uncertain: true },
    { text: "yes", language: "fr" },
  );
  const started = h.core.startVoice();
  await waitFor(() => h.calls.prompts.length === 1);
  assert.equal(h.calls.speak[0].text, "J'ai entendu: Lance les tests. Dites oui pour envoyer.");
  assert.deepEqual(h.calls.prompts, ["Lance les tests"]);
  assert.equal(h.calls.draft.length, 0);
  h.core.stop("test");
  await started;
});

for (const reply of [{ text: "no" }, { text: "", dropped: "empty" }]) {
  test(`an uncertain transcript is kept as a draft after ${JSON.stringify(reply)}`, async () => {
    const h = makeHarness();
    h.calls.listen.push({ text: "Launch it", language: "en", uncertain: true }, reply);
    const started = h.core.startVoice();
    await waitFor(() => h.calls.listenOwners.length === 3);
    assert.equal(h.calls.prompts.length, 0);
    assert.deepEqual(h.calls.draft.map((item) => item.text), ["Launch it"]);
    assert.equal(h.core.isVoiceActive(), true);
    h.core.stop("test");
    await started;
  });
}

test("an uncertain yes never confirms an uncertain transcript", async () => {
  const h = makeHarness();
  h.calls.listen.push(
    { text: "Launch it", language: "en", uncertain: true },
    { text: "yes", language: "en", uncertain: true },
  );
  const started = h.core.startVoice();
  await waitFor(() => h.calls.draft.length === 1);
  assert.equal(h.calls.prompts.length, 0);
  assert.ok(h.calls.listenOwners.length >= 2);
  assert.deepEqual(h.calls.draft.map((item) => item.text), ["Launch it"]);
  h.core.stop("test");
  await started;
});

test("uncertain transcript readback reads the complete text after character 200", async () => {
  const transcript = "prefix ".repeat(34) + "DELETE THE FINAL FILE";
  assert.ok(transcript.length > 200);
  const h = makeHarness();
  h.calls.listen.push({ text: transcript, language: "en", uncertain: true }, { text: "yes" });
  const started = h.core.startVoice();
  await waitFor(() => h.calls.prompts.length === 1);
  assert.ok(h.calls.speak[0].text.includes("DELETE THE FINAL FILE"));
  h.core.stop("test");
  await started;
});

test("an altered readback keeps the uncertain transcript as a draft", async () => {
  const h = makeHarness();
  h.adapter.speak = async () => ({ verbatim: false });
  h.calls.listen.push({ text: "Launch it", language: "en", uncertain: true });
  const started = h.core.startVoice();
  await waitFor(() => h.calls.draft.length === 1);
  assert.equal(h.calls.prompts.length, 0);
  assert.ok(h.calls.listenOwners.length >= 1);
  assert.deepEqual(h.calls.draft.map((item) => item.text), ["Launch it"]);
  h.core.stop("test");
  await started;
});

test("an uncertain yes never confirms a permission", async () => {
  const h = makeHarness({ sendPrompt: askPermission });
  h.calls.listen.push(
    { text: "go", language: "en" },
    { text: "allow", language: "en" },
    { text: "yes", language: "en", uncertain: true },
  );
  const started = h.core.startVoice();
  await waitFor(() => h.core.getState() === STATES.PAUSED);
  assert.deepEqual(h.calls.replies, []);
  h.core.stop("test");
  await started;
});

test("a form is left on screen when its question is not read verbatim", async () => {
  const h = makeHarness({
    sendPrompt: ({ core, target }) => {
      setTimeout(() => {
        core.handleEvent({
          type: "form.created",
          data: { form: { id: "form-verbatim", sessionID: target.id, title: "Continue?", fields: [{ key: "confirm", type: "boolean" }] } },
        });
      }, 0);
      return { promptId: "p1" };
    },
  });
  h.adapter.speak = async () => ({ verbatim: false });
  h.calls.listen.push({ text: "please ask" }, { text: "yes" }, { text: "yes" });
  const started = h.core.startVoice();
  await waitFor(() => h.core.getState() === STATES.PAUSED);
  assert.deepEqual(h.calls.replies, []);
  h.core.stop("test");
  await started;
});

test("leaving voice mode while an uncertain transcript is read back keeps it", async () => {
  const h = makeHarness();
  h.calls.listen.push(
    { text: "Launch it", language: "en", uncertain: true },
    { text: "stop voice mode", language: "en", command: "stop", command_explicit: true },
  );
  await h.core.startVoice();
  assert.equal(h.calls.prompts.length, 0);
  assert.deepEqual(h.calls.draft.map((item) => item.text), ["Launch it"]);
  assert.equal(h.core.getState(), STATES.OFF);
});

function answerTurn({ core, target }) {
  setTimeout(() => core.handleEvent({ type: "session.execution.succeeded", data: { sessionID: target.id } }), 0);
  return { promptId: "p1" };
}

test("a bare stop during an answer goes back to listening", async () => {
  const h = makeHarness({ sendPrompt: answerTurn });
  const watched = [];
  h.adapter.speak = async (text, language, owner, watchStop) => {
    watched.push(watchStop);
    return { interrupted: true, spoken_chunks: 1, chunks: 3, command: "stop", command_explicit: false };
  };
  h.calls.listen.push({ text: "go", language: "en" });
  const started = h.core.startVoice();
  await waitFor(() => h.calls.listenOwners.length === 2);
  assert.deepEqual(watched, [true]);
  assert.equal(h.core.getState(), STATES.LISTENING);
  h.core.stop("test");
  await started;
});

test("an explicit stop during an answer confirms aloud and leaves voice mode", async () => {
  const h = makeHarness({ sendPrompt: answerTurn });
  const spoken = [];
  h.adapter.speak = async (text, language, owner, watchStop) => {
    spoken.push({ text, watchStop: Boolean(watchStop) });
    return watchStop ? { interrupted: true, command: "stop", command_explicit: true, command_language: "fr" } : {};
  };
  h.calls.listen.push({ text: "go", language: "en" });
  await h.core.startVoice();
  assert.deepEqual(spoken, [
    { text: "Final answer.", watchStop: true },
    { text: "Mode vocal arrêté.", watchStop: false },
  ]);
  assert.equal(h.core.getState(), STATES.OFF);
});

test("a permission question never opens the microphone while it is spoken", async () => {
  const h = makeHarness({ sendPrompt: askPermission });
  const watched = [];
  h.adapter.speak = async (text, language, owner, watchStop) => {
    watched.push(Boolean(watchStop));
    return { verbatim: true };
  };
  h.calls.listen.push({ text: "go" }, { text: "allow" }, { text: "yes" });
  const started = h.core.startVoice();
  await waitFor(() => h.calls.replies.length === 1);
  assert.deepEqual(watched, [false, false]);
  h.core.stop("test");
  await started;
});

test("a permission the window already answered is never asked aloud", async () => {
  const h = makeHarness({
    sendPrompt: ({ core, target }) => {
      setTimeout(() => {
        core.handleEvent({
          type: "permission.asked",
          data: { id: "perm-auto", sessionID: target.id, action: "bash", resources: ["curl -H User-Agent:test"] },
        });
        core.handleEvent({ type: "session.execution.succeeded", data: { sessionID: target.id } });
      }, 0);
      return { promptId: "p1" };
    },
    fetchAnswer: async () => "Done.",
    isPermissionPending: async () => false,
  });
  h.calls.listen.push({ text: "go", language: "en" });
  const started = h.core.startVoice();
  await waitFor(() => h.calls.speak.some((item) => item.text === "Done."));
  assert.equal(h.calls.replies.length, 0);
  assert.deepEqual(h.calls.speak.map((item) => item.text), ["Done."]);
  assert.ok(h.traces.some((item) => item.event === "permission-not-shown"));
  h.core.stop("test");
  await started;
});

const confirmFirst = (mode, transcript, options) =>
  mode === "confirm" ? { answer: transcript === "yes" ? "yes" : "no" } : { matched: options ? options[0] : null };

test("a permission the window shows is asked aloud after the grace period", async () => {
  const asked = [];
  const h = makeHarness({
    sendPrompt: askPermission,
    isPermissionPending: async ({ target, data }) => {
      asked.push({ id: data.id, session: target.id });
      return true;
    },
    options: { permissionGraceMs: 20 },
    match: confirmFirst,
  });
  h.calls.listen.push({ text: "go" }, { text: "allow" }, { text: "yes" });
  const started = h.core.startVoice();
  await waitFor(() => h.calls.replies.length === 1);
  assert.deepEqual(asked, [{ id: "perm-1", session: "ses_test" }]);
  assert.match(h.calls.speak[0].text, /^Autorisation demandée: bash/);
  h.core.stop("test");
  await started;
});

// Runs one permission question and returns the options offered to the matcher, what was said and the reply.
async function permissionFor(data, { language = "en", pick = "once", verbatim, rewriteCalls } = {}) {
  let offered = null;
  const h = makeHarness({
    sendPrompt: ({ core, target }) => {
      setTimeout(() => core.handleEvent({ type: "permission.asked", data: { id: "p", sessionID: target.id, ...data } }), 0);
      return { promptId: "p1" };
    },
    verbatim,
    shouldRewriteSpeech: rewriteCalls ? async () => true : undefined,
    rewriteSpeech: rewriteCalls
      ? async ({ text }) => {
          rewriteCalls.push(text);
          return "rewritten permission";
        }
      : undefined,
    match: (mode, transcript, options) => {
      if (mode === "confirm") return { answer: "yes" };
      offered = options.map((item) => item.value);
      return { matched: options.find((item) => item.value === pick) || null };
    },
  });
  h.calls.listen.push({ text: "go", language }, { text: "answer", language }, { text: "yes", language });
  const started = h.core.startVoice();
  await waitFor(() => h.calls.replies.length === 1 || h.core.getState() === STATES.PAUSED);
  h.core.stop("test");
  await started;
  // A question left on screen keeps a poll or lock timer alive, which holds the test process open.
  h.core.dispose();
  return { offered, said: h.calls.speak.map((item) => item.text), replies: h.calls.replies.map((item) => item.decision) };
}
const askOnce = (data, options = {}) => permissionFor(data, options);

test("a permission that was not read in full can only be denied by voice", async () => {
  const command = { action: "bash", resources: ["ls"], save: ["ls"] };
  const cases = [
    [command, { verbatim: (text) => !text.startsWith("Permission requested") }], // the request was cut
    [command, { verbatim: (text) => (text.startsWith("Permission requested") ? undefined : true) }], // no verbatim flag on the request
    [{ action: "bash", resources: [`echo ${"a ".repeat(150)}; rm -rf /`] }, {}],
    [{ action: "bash", resources: ["ls\nrm -rf /"] }, {}],
    [{ action: "bash", resources: ["ls"], save: ["x".repeat(201)] }, {}],
    [{}, {}],
  ];
  for (const [data, options] of cases) {
    const approve = await askOnce(data, options);
    assert.deepEqual(approve.offered, ["reject"]);
    assert.deepEqual(approve.replies, []);
    assert.ok(approve.said.includes("I could not read all of it. Say deny, or answer on screen."));
    assert.deepEqual((await askOnce(data, { ...options, pick: "reject" })).replies, ["reject"]);
  }
});

test("permission metadata key names are traced, never their values", async () => {
  const h = makeHarness({
    sendPrompt: ({ core, target }) => {
      setTimeout(() => {
        core.handleEvent({
          type: "permission.asked",
          data: {
            id: "perm-meta",
            sessionID: target.id,
            action: "edit",
            resources: ["a.ts"],
            metadata: { files: [{ file: "SECRETFILE" }], diff: "SECRETDIFF" },
          },
        });
      }, 0);
      return { promptId: "p1" };
    },
    isPermissionPending: async () => false,
  });
  h.calls.listen.push({ text: "go", language: "en" });
  const started = h.core.startVoice();
  try {
    await waitFor(() => h.traces.some((item) => item.event === "permission-metadata"));
    const item = h.traces.find((entry) => entry.event === "permission-metadata");
    assert.equal(item.value, "diff,files");
    assert.equal(JSON.stringify(h.traces).includes("SECRETDIFF"), false);
    assert.equal(JSON.stringify(h.traces).includes("SECRETFILE"), false);
  } finally {
    h.core.stop("test");
    await started;
  }
});

test("permission metadata the voice cannot read leaves only Deny", async () => {
  const result = await askOnce({
    action: "edit",
    resources: ["src/a.ts"],
    save: ["src/a.ts"],
    metadata: {
      filepath: "src/a.ts",
      diff: "@@ -1 +1 @@\n-old\n+new",
      files: [{ file: "src/a.ts", status: "modified", patch: "@@ -1 +1 @@" }],
    },
  });
  assert.deepEqual(result.offered, ["reject"]);
  assert.deepEqual(result.replies, []);
  assert.ok(result.said.some((line) => line.includes("More details on screen.")));
  assert.equal(JSON.stringify(result.said).includes("old"), false);
});

test("short permission metadata is read aloud and can still be approved", async () => {
  const result = await askOnce({ action: "read", resources: ["src/a.ts"], metadata: { root: "src" } });
  assert.deepEqual(result.offered, ["once", "reject"]);
  assert.match(result.said[0], /Details: root colon src\./);
  assert.deepEqual(result.replies, ["once"]);
});

test("a permission question names its wildcards and what always allow covers", async () => {
  const rewriteCalls = [];
  const result = await askOnce(
    { action: "bash", resources: ["rm -rf *"], save: ["rm *"] },
    { pick: "always", rewriteCalls },
  );
  assert.deepEqual(rewriteCalls, []);
  assert.equal(
    result.said[0].replace(/\s+/g, " "),
    "Permission requested: bash on rm dash rf star. Always allow covers: rm star. Options: Allow once, Always allow, Deny.",
  );
  assert.deepEqual(result.offered, ["once", "always", "reject"]);
  assert.deepEqual(result.replies, ["always"]);
  for (const [target, name] of [[".", "dot"], ["..", "dot dot"], ["/", "slash"], ["~", "tilde"]]) {
    const { said } = await askOnce({ action: "bash", resources: [`rm -rf ${target}`] });
    assert.ok(said[0].startsWith(`Permission requested: bash on rm dash rf ${name}. Options:`), said[0]);
  }
  const path = await askOnce({ action: "edit", resources: ["./src/a.ts"] });
  assert.equal(
    path.said[0],
    "Permission requested: edit on dot slash src slash a dot ts. Options: Allow once, Deny.",
  );
  assert.deepEqual(path.offered, ["once", "reject"]);
});

test("shell symbols are named aloud, in both languages", async () => {
  const english = await askOnce({ action: "bash", resources: ["ls -la src/app.ts | grep x; rm -rf ~/notes"] });
  assert.equal(
    english.said[0],
    "Permission requested: bash on ls dash la src slash app dot ts pipe grep x semicolon rm dash rf tilde slash notes. Options: Allow once, Deny.",
  );
  assert.deepEqual(english.offered, ["once", "reject"]);
  assert.deepEqual(english.replies, ["once"]);
  const french = await permissionFor({ action: "bash", resources: ["a ; b"] }, { language: "fr" });
  assert.match(french.said[0], /^Autorisation demandée: bash sur a point-virgule b\. Options: Autoriser une fois, Refuser\.$/);
  assert.deepEqual(french.offered, ["once", "reject"]);
  const flagged = await permissionFor({ action: "bash", resources: ["rm -rf src/app.ts | cat"] }, { language: "fr" });
  assert.equal(
    flagged.said[0],
    "Autorisation demandée: bash sur rm trait d'union rf src slash app point ts pipe cat. Options: Autoriser une fois, Refuser.",
  );
  assert.deepEqual(flagged.offered, ["once", "reject"]);
  assert.deepEqual(flagged.replies, ["once"]);
  const braces = await permissionFor({ action: "edit", resources: ["{a}"] }, { language: "fr" });
  assert.ok(braces.said[0].startsWith("Autorisation demandée: edit sur accolade ouvrante a accolade fermée. Options:"));
  assert.deepEqual(braces.offered, ["once", "reject"]);
  // The French voice swallowed "arobase", so the question still says it but allows deny only.
  const at = await permissionFor({ action: "bash", resources: ["a @ b"] }, { language: "fr" });
  assert.ok(at.said[0].startsWith("Autorisation demandée: bash sur a arobase b. Options:"));
  assert.deepEqual(at.offered, ["reject"]);
  assert.deepEqual(at.replies, []);
  assert.ok(at.said.includes("Je n'ai pas pu tout lire. Dites refuser, ou répondez à l'écran."));
});

test("a character voice cannot name allows deny only", async () => {
  const cases = [
    [{ action: "bash", resources: ["echo a\u200bb"] }], // zero-width space
    [{ action: "bash", resources: ["echo \u{1f600}"] }], // emoji
    [{ action: "bash", resources: ["echo a\tb"] }], // tab
    [{ action: "bash", resources: ["ls\nrm -rf /"] }], // second line
    [{ action: "bash", resources: ["ls"], save: ["ls\u200b"] }], // unsafe scope for always allow
  ];
  for (const [data] of cases) {
    const approve = await askOnce(data, { pick: "once" });
    assert.deepEqual(approve.offered, ["reject"], JSON.stringify(data));
    assert.deepEqual(approve.replies, [], JSON.stringify(data));
    assert.ok(approve.said.includes("I could not read all of it. Say deny, or answer on screen."));
    const deny = await permissionFor(data, { pick: "reject" });
    assert.deepEqual(deny.offered, ["reject"]);
    assert.deepEqual(deny.replies, ["reject"]);
  }
  const french = await permissionFor({ action: "bash", resources: ["echo a\u200bb"] }, { language: "fr" });
  assert.deepEqual(french.offered, ["reject"]);
  assert.ok(french.said.includes("Je n'ai pas pu tout lire. Dites refuser, ou répondez à l'écran."));

  // A plain command of letters, digits, spaces and safe marks can still be approved.
  const plain = await askOnce({ action: "bash", resources: ["ls src"] }, { pick: "once" });
  assert.deepEqual(plain.offered, ["once", "reject"]);
  assert.deepEqual(plain.replies, ["once"]);
});

test("a failed window check leaves the permission on screen", async () => {
  const h = makeHarness({
    sendPrompt: askPermission,
    isPermissionPending: async () => {
      throw new Error("host unavailable");
    },
    match: confirmFirst,
  });
  h.calls.listen.push({ text: "go" }, { text: "allow" }, { text: "yes" });
  const started = h.core.startVoice();
  await waitFor(() => h.traces.some((item) => item.event === "permission-not-shown"));
  assert.deepEqual(h.calls.replies, []);
  assert.ok(h.traces.some((item) => item.event === "permission-check-fail"));
  h.core.stop("test");
  await started;
});

test("malformed or missing window checks leave the permission on screen", async () => {
  for (const value of ["yes", 1, {}, null]) {
    const h = makeHarness({
      sendPrompt: askPermission,
      isPermissionPending: async () => value,
      match: confirmFirst,
    });
    h.calls.listen.push({ text: "go" }, { text: "allow" }, { text: "yes" });
    const started = h.core.startVoice();
    await waitFor(() => h.traces.some((item) => item.event === "permission-not-shown"));
    assert.deepEqual(h.calls.replies, []);
    h.core.stop("test");
    await started;
  }
  const h = makeHarness({ sendPrompt: askPermission, match: confirmFirst });
  delete h.adapter.isPermissionPending;
  h.calls.listen.push({ text: "go" }, { text: "allow" }, { text: "yes" });
  const started = h.core.startVoice();
  await waitFor(() => h.traces.some((item) => item.event === "permission-not-shown"));
  assert.deepEqual(h.calls.replies, []);
  h.core.stop("test");
  await started;
});


function setupNorm(value) {
  return String(value === undefined || value === null ? "" : value)
    .normalize("NFD")
    .replace(/\p{M}/gu, "")
    .toLowerCase()
    .replace(/[^a-z0-9\s]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function setupMatch(mode, transcript, options) {
  const text = setupNorm(transcript);
  if (mode === "confirm") {
    if (["oui", "yes", "ok", "d accord"].includes(text)) return { mode, answer: "yes" };
    if (["non", "no"].includes(text) || text.startsWith("non ") || text.startsWith("no ")) {
      return { mode, answer: "no" };
    }
    return { mode, answer: null };
  }
  const found = (options || []).filter((option) =>
    [option.label, ...(option.aliases || [])].map(setupNorm).includes(text),
  );
  return { mode, matched: found.length === 1 ? found[0] : null };
}

function setupConfig(overrides = {}) {
  return {
    languages: ["fr"],
    spokenLanguages: ["fr", "en"],
    sttEngine: "whisper",
    inputDevice: "default",
    outputDevice: "default",
    audioSetup: "headphones",
    phononVoiceFr: "noemie",
    phononVoiceEn: "easton",
    speed: 1.2,
    wakeWordEnabled: false,
    wakeWord: "auto",
    autoSend: true,
    speechRewrite: true,
    stopWhileSpeaking: true,
    stopOnLock: true,
    beepOnStart: true,
    voiceModeTimeoutMinutes: 15,
    silenceMs: 1200,
    ...overrides,
  };
}

function attachSetup(h, configOverrides = {}) {
  const config = setupConfig(configOverrides);
  const saves = [];
  h.adapter.setup = {
    readConfig: async () => ({ ...config }),
    readDevices: async () => ({
      inputs: [{ name: "Microphone (Logitech BRIO)", default: true }],
      outputs: [{ name: "Speakers (2- FiiO K11)", default: true }],
      effectiveSetup: "headphones",
    }),
    readVoices: async () => ({
      voicesByLanguage: {
        fr: [{ value: "noemie", label: "Noémie (female)", name: "Noémie", gender: "female" }],
        en: [{ value: "easton", label: "Easton (male)", name: "Easton", gender: "male" }],
      },
    }),
    saveConfig: async (patch) => {
      saves.push({ ...patch });
      return { ...config, ...patch };
    },
  };
  return { saves, config };
}

test("setup is an operation of its own and releases the daemon once at the end", async () => {
  const h = makeHarness({ match: setupMatch });
  const host = attachSetup(h);
  h.calls.listen.push({ text: "annule", language: "fr" });
  const started = h.core.startSetup();
  assert.equal(h.core.isSettingUp(), true);
  assert.equal(h.core.isVoiceActive(), false);
  assert.equal(h.core.isDictating(), false);
  assert.equal(await h.core.startVoice(), false);
  assert.equal(await h.core.startDictation(), false);
  assert.equal(await h.core.startSetup(), false);
  await started;
  assert.equal(h.core.isSettingUp(), false);
  assert.equal(h.core.getState(), STATES.OFF);
  assert.equal(h.calls.release, 1);
  assert.equal(h.calls.draft.length, 0);
  assert.equal(host.saves.length, 0);
  assert.ok(h.calls.speak.some((item) => item.text === "D'accord, je n'ai rien changé."));
});

test("toggling while a setup question plays hushes it and setup listens next", async () => {
  const h = makeHarness({ match: setupMatch });
  const host = attachSetup(h);
  const pending = deferred();
  let first = true;
  h.adapter.speak = async (text, language, owner) => {
    h.calls.speak.push({ text, language });
    h.calls.speakOwners.push(owner);
    if (first) {
      first = false;
      return await pending.promise;
    }
    return { engine: "fake", chunks: 1, spoken_chunks: 1, interrupted: false, verbatim: true };
  };
  h.calls.listen.push({ text: "annule", language: "fr" });
  const started = h.core.startSetup();
  await waitFor(() => h.calls.speak.length === 1 && h.core.getState() === STATES.SPEAKING);
  await h.core.toggleVoice();
  await tick(5);
  assert.equal(h.calls.hush, 1);
  assert.equal(h.core.isSettingUp(), true);
  pending.resolve({ engine: "fake", chunks: 1, spoken_chunks: 0, interrupted: true, verbatim: false });
  await started;
  assert.equal(h.calls.listen.length, 1);
  assert.equal(h.calls.release, 1);
  assert.equal(h.core.getState(), STATES.OFF);
  assert.equal(host.saves.length, 0);
});

test("toggling while setup listens ends setup without saving", async () => {
  const h = makeHarness({ match: setupMatch });
  const host = attachSetup(h);
  const started = h.core.startSetup();
  await waitFor(() => h.core.isSettingUp() && h.core.getState() === STATES.LISTENING);
  await h.core.toggleVoice();
  await started;
  assert.equal(h.core.isSettingUp(), false);
  assert.equal(h.core.getState(), STATES.OFF);
  assert.equal(h.calls.release, 1);
  assert.equal(host.saves.length, 0);
});

test("a Windows lock stops setup without saving", async () => {
  const clock = makeFakeClock();
  let lockChecks = 0;
  const h = makeHarness({
    match: setupMatch,
    shouldStopForLock: async () => {
      lockChecks += 1;
      return true;
    },
    options: {
      lockPollMs: 1000,
      setTimeout: clock.setTimeout,
      clearTimeout: clock.clearTimeout,
      now: clock.now,
      routePollMs: 7 * 24 * 60 * 60_000,
    },
  });
  const host = attachSetup(h);
  const started = h.core.startSetup();
  await waitFor(() => h.core.isSettingUp() && h.core.getState() === STATES.LISTENING);
  assert.equal(lockChecks, 0);
  await clock.advance(1000);
  await tick(10);
  await started;
  assert.equal(lockChecks, 1);
  assert.equal(h.core.isSettingUp(), false);
  assert.equal(h.core.getState(), STATES.OFF);
  assert.equal(h.calls.release, 1);
  assert.equal(host.saves.length, 0);
  assert.ok(h.toasts.some((item) => /Windows was locked/.test(item.message)));
});

test("saving at the end of setup and saying yes starts voice mode on the same session", async () => {
  const h = makeHarness({ match: setupMatch });
  const host = attachSetup(h);
  h.calls.listen.push(
    { text: "guide-moi", language: "fr" },
    { text: "oui", language: "fr" },
    { text: "les deux", language: "fr" },
    { text: "oui", language: "fr" },
    { text: "oui", language: "fr" },
    { text: "en continu", language: "fr" },
    { text: "je relis", language: "fr" },
    { text: "non", language: "fr" },
    { text: "oui", language: "fr" },
    { text: "oui", language: "fr" },
  );
  const started = h.core.startSetup();
  await started;
  assert.equal(host.saves.length, 1);
  assert.deepEqual(host.saves[0], { autoSend: false });
  await waitFor(() =>
    h.core.isVoiceActive() && h.core.getOperation().sessionId === "ses_test" && h.core.getState() === STATES.LISTENING,
  );
  assert.equal(h.core.isSettingUp(), false);
  h.core.stop("test");
  await tick(10);
  assert.equal(h.core.isBusy(), false);
});


test("a takeover by another window during setup stops it without saving", async () => {
  const h = makeHarness({ match: setupMatch });
  const host = attachSetup(h);
  h.calls.listen.push({ cancelled: true, taken_over: true, text: "" });
  const started = h.core.startSetup();
  await started;
  assert.equal(h.core.isSettingUp(), false);
  assert.equal(h.core.getState(), STATES.OFF);
  assert.equal(host.saves.length, 0);
  assert.ok(h.toasts.some((item) => /moved to another window/.test(item.message)));
  assert.equal(h.calls.release, 1);
});

test("no setup path without a clear yes ever saves", async () => {
  const cases = [
    { replies: [{ text: "annule", language: "fr" }] },
    { replies: [{ text: "guide-moi", language: "fr" }, { text: "annule", language: "fr" }] },
    { replies: [{ text: "", language: "fr" }, { text: "", language: "fr" }] },
    { replies: [{ cancelled: true, taken_over: true, text: "" }] },
    {
      replies: [
        { text: "guide-moi", language: "fr" },
        { text: "oui", language: "fr" },
        { text: "oui", language: "fr" },
        { text: "oui", language: "fr" },
        { text: "en continu", language: "fr" },
        { text: "je relis", language: "fr" },
        { text: "non", language: "fr" },
        { text: "je crois que oui", language: "fr" },
        { text: "annule", language: "fr" },
      ],
      generate: async () => '{"intent":"yes"}',
    },
  ];
  for (const item of cases) {
    const h = makeHarness({ match: setupMatch, generate: item.generate });
    const host = attachSetup(h);
    h.calls.listen.push(...item.replies);
    const started = h.core.startSetup();
    await started;
    assert.equal(host.saves.length, 0);
    assert.equal(h.core.isBusy(), false);
  }
});
