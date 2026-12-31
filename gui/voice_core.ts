"use strict";

// Host-neutral voice operation and turn state machine shared by the TUI and
// Desktop plugin shells. The adapters own OpenCode calls, daemon HTTP, and UI.
import { selectTurnAnswer } from "./voice_answer.ts";
import {
  DAEMON_PROTOCOL,
  DEFAULT_PORT,
  DEFAULT_VOICE_MODE_TIMEOUT_MINUTES,
  MAX_VOICE_MODE_TIMEOUT_MINUTES,
  STATES,
  isVoiceHealth,
} from "./voice_constants.ts";
import { normalizeEvent } from "./voice_events.ts";
import { createPromptDialog } from "./voice_dialog.ts";
import { createDictation } from "./voice_dictation.ts";
import { createSetup } from "./voice_setup.ts";
import { formChoices } from "./voice_prompts.ts";
import { errorText, needsSpeechRewrite, shorten } from "./voice_text.ts";

const SPEECH_REWRITE_MAX_CHARS = 1000;

interface TurnOutcome {
  kind: string;
  error?: unknown;
  reason?: string;
}

interface SubmitOutcome {
  turn?: VoiceTurn;
  busy?: boolean;
}

/** Timings and clocks. Tests replace them. */
interface CoreOptions {
  turnPollMs?: number;
  idleTimeoutMs?: number;
  promptPollMs?: number;
  transientDelayMs?: number;
  maxTransientFailures?: number;
  stopSpeechMs?: number;
  rewriteTimeoutMs?: number;
  permissionGraceMs?: number;
  lockPollMs?: number;
  routePollMs?: number;
  setTimeout?: typeof setTimeout;
  clearTimeout?: typeof clearTimeout;
  now?: () => number;
}

interface Sleeper {
  done: boolean;
  run: number;
  cancel: () => void;
}

function createVoiceCore(adapter: VoiceAdapter, options: CoreOptions | null = null) {
  if (!adapter || typeof adapter !== "object") {
    throw new TypeError("createVoiceCore requires an adapter");
  }
  options = options || {};
  const cfg = {
    turnPollMs: options.turnPollMs === undefined ? 500 : options.turnPollMs,
    idleTimeoutMs: options.idleTimeoutMs === undefined ? 60 * 1000 : options.idleTimeoutMs,
    promptPollMs: options.promptPollMs === undefined ? 5000 : options.promptPollMs,
    transientDelayMs: options.transientDelayMs === undefined ? 1200 : options.transientDelayMs,
    maxTransientFailures: options.maxTransientFailures === undefined ? 3 : options.maxTransientFailures,
    setTimeout: options.setTimeout || setTimeout,
    clearTimeout: options.clearTimeout || clearTimeout,
    now: options.now || Date.now,
    stopSpeechMs: options.stopSpeechMs === undefined ? 5000 : options.stopSpeechMs,
    rewriteTimeoutMs: options.rewriteTimeoutMs === undefined ? 15000 : options.rewriteTimeoutMs,
    permissionGraceMs: options.permissionGraceMs === undefined ? 800 : options.permissionGraceMs,
    lockPollMs: options.lockPollMs === undefined ? 5000 : options.lockPollMs,
    routePollMs: options.routePollMs === undefined ? 500 : options.routePollMs,
  };

  let stopped = false;
  let state = String(STATES.OFF);
  let detail = "";
  let preview = "";
  let runCounter = 0;
  let operation: VoiceOperation | null = null;
  let finishedSessionId = "";
  let currentTurn: VoiceTurn | null = null;
  let lastHeardLanguage = "";
  let eventQueue: VoiceEvent[] = [];
  let eventWaiters: Array<() => void> = [];
  let sleepers: Sleeper[] = [];
  // Permission and form IDs already handled in the current turn.
  let handledPrompts = new Set<string>();
  let idleTimer: ReturnType<typeof setTimeout> | null = null;
  let idleStartedAt = 0;
  let idleMinutes = 0;
  let lockTimer: ReturnType<typeof setTimeout> | null = null;
  let routeTimer: ReturnType<typeof setTimeout> | null = null;
  const { runDictation } = createDictation({
    adapter,
    bindSession,
    finishDictation: finishOperation,
    isCurrent,
    ownerFor,
    setState,
    stop,
    toast,
    trace,
  });
  const { runSetup } = createSetup({
    adapter,
    bindSession,
    finishOperation,
    isCurrent,
    ownerFor,
    movedAway,
    setState,
    setPreview,
    toast,
    trace,
    startLockMonitor,
  });
  const { confirmTranscript, handlePermission, handleForm } = createPromptDialog({
    adapter,
    isVoice,
    movedAway,
    ownerFor,
    promptLanguage,
    rememberLanguage,
    setPreview,
    setState,
    stopByCommand,
    routeStillCurrent,
    toast,
    trace,
  });

  function trace(event: string, value?: string): void {
    try {
      adapter.trace?.(event, value === undefined ? "" : String(value));
    } catch {
      // Tracing must not change state.
    }
  }

  function toast(message: string, variant?: string, title?: string): void {
    try {
      adapter.toast?.(message, variant || "info", title || "Voice");
    } catch {
      // A toast failure must not break the loop.
    }
  }

  function setState(next: string, nextDetail?: string): void {
    if (state === next && detail === (nextDetail || "")) return;
    state = next;
    detail = nextDetail || "";
    try {
      adapter.onState?.(state, detail);
    } catch {
      // The host adapter owns paint failures.
    }
  }

  function setPreview(value: string): void {
    preview = value || "";
    try {
      adapter.onPreview?.(preview);
    } catch {
      // The host adapter owns paint failures.
    }
  }

  function promptLanguage(): string {
    const heard = String(lastHeardLanguage || "").toLowerCase().slice(0, 2);
    if (heard === "fr" || heard === "en") return heard;
    const primary = typeof adapter.primaryLanguage === "function" ? String(adapter.primaryLanguage() || "").slice(0, 2) : "";
    return primary === "en" ? "en" : "fr";
  }

  function rememberLanguage(value: string | undefined): void {
    const code = String(value || "").toLowerCase().replace("_", "-").split("-")[0];
    if (code === "fr" || code === "en") lastHeardLanguage = code;
  }

  function bindSession(session: VoiceSession, sessionId: string): void {
    operation!.sessionId = sessionId;
    operation!.session = session;
    startRouteMonitor(operation!.run);
  }

  function isCurrent(run: number): boolean {
    return !stopped && Boolean(operation) && operation!.run === run;
  }

  function isVoice(run: number): boolean {
    return isCurrent(run) && operation!.kind === "voice";
  }

  function ownerFor(run: number): VoiceOwner {
    return { clientId: String(adapter.clientId || "unknown"), generation: run };
  }

  function callDaemon(method: "hushDaemon" | "releaseDaemon", payload: VoiceOwner | null): void {
    const fn = adapter[method];
    if (typeof fn !== "function") return;
    try {
      Promise.resolve(fn.call(adapter, payload!)).catch(() => {});
    } catch {
      // Cancellation and hush are best effort.
    }
  }

  function cancelSleepers(): void {
    const pending = sleepers.splice(0);
    for (const item of pending) {
      if (!item.done) item.cancel();
    }
  }

  function signalWaiters(): void {
    const pending = eventWaiters.splice(0);
    for (const wake of pending) wake();
  }

  function sleep(ms: number, run: number): Promise<boolean> {
    return new Promise((resolve) => {
      if (!isCurrent(run)) {
        resolve(false);
        return;
      }
      const item: Sleeper = { done: false, run, cancel: () => {} };
      const finish = (current: boolean) => {
        if (item.done) return;
        item.done = true;
        const index = sleepers.indexOf(item);
        if (index >= 0) sleepers.splice(index, 1);
        cfg.clearTimeout(timer);
        resolve(current && isCurrent(run));
      };
      item.cancel = () => finish(false);
      const timer = cfg.setTimeout(() => finish(true), Math.max(0, ms));
      sleepers.push(item);
    });
  }

  function waitSignal(run: number, ms: number): Promise<undefined> {
    return new Promise((resolve) => {
      if (!isCurrent(run) || eventQueue.length > 0) {
        resolve(undefined);
        return;
      }
      let done = false;
      const wake = () => finish();
      const timer = cfg.setTimeout(() => finish(), Math.max(0, ms));
      function finish() {
        if (done) return;
        done = true;
        cfg.clearTimeout(timer);
        const index = eventWaiters.indexOf(wake);
        if (index >= 0) eventWaiters.splice(index, 1);
        resolve(undefined);
      }
      eventWaiters.push(wake);
    });
  }

  function clearIdleTimer(): void {
    if (idleTimer !== null) {
      cfg.clearTimeout(idleTimer);
      idleTimer = null;
    }
    idleStartedAt = 0;
    idleMinutes = 0;
  }

  async function voiceModeTimeoutMs(session: VoiceSession): Promise<{ ms: number; minutes: number }> {
    let minutes = DEFAULT_VOICE_MODE_TIMEOUT_MINUTES;
    if (typeof adapter.voiceModeTimeoutMinutes === "function") {
      try {
        const value = await adapter.voiceModeTimeoutMinutes(session);
        if (typeof value === "number" && Number.isFinite(value) && value >= 0) {
          minutes = Math.min(MAX_VOICE_MODE_TIMEOUT_MINUTES, Math.trunc(value));
        }
      } catch (error) {
        trace("voice-timeout-config-fail", errorText(error));
      }
    }
    return { ms: minutes > 0 ? minutes * 60_000 : 0, minutes };
  }

  function fireIdleTimeout(run: number, minutes: number): void {
    if (!isVoice(run)) return;
    trace("voice-idle-timeout", `${minutes}m`);
    toast(
      minutes === 1
        ? "Voice mode stopped after 1 minute without speech."
        : `Voice mode stopped after ${minutes} minutes without speech.`,
      "info",
      "Voice",
    );
    stop("voice-timeout");
  }

  function scheduleIdleTimer(run: number, minutes: number, delayMs: number, startedAt: number): void {
    idleMinutes = minutes;
    idleStartedAt = startedAt;
    idleTimer = cfg.setTimeout(() => {
      idleTimer = null;
      idleMinutes = 0;
      idleStartedAt = 0;
      fireIdleTimeout(run, minutes);
    }, delayMs);
  }

  // The idle timer runs only while voice mode waits for the user to speak.
  // A no-speech result keeps the same deadline; a heard utterance clears it.
  async function ensureIdleTimer(run: number, session: VoiceSession): Promise<void> {
    if (!isVoice(run)) return;
    const timeout = await voiceModeTimeoutMs(session);
    if (!isVoice(run)) return;
    if (timeout.ms <= 0) {
      clearIdleTimer();
      return;
    }
    if (idleTimer !== null) {
      if (timeout.minutes === idleMinutes) return;
      const startedAt = idleStartedAt;
      const remaining = timeout.ms - Math.max(0, cfg.now() - startedAt);
      clearIdleTimer();
      if (remaining <= 0) {
        fireIdleTimeout(run, timeout.minutes);
        return;
      }
      scheduleIdleTimer(run, timeout.minutes, remaining, startedAt);
      return;
    }
    scheduleIdleTimer(run, timeout.minutes, timeout.ms, cfg.now());
  }

  function clearLockMonitor(): void {
    if (lockTimer !== null) {
      cfg.clearTimeout(lockTimer);
      lockTimer = null;
    }
  }

  // The lock monitor runs for voice mode and for Voice Setup, never for dictation.
  function monitored(run: number): boolean {
    return isCurrent(run) && Boolean(operation) && operation!.kind !== "dictation";
  }

  function scheduleLockCheck(run: number): void {
    if (!monitored(run) || typeof adapter.shouldStopForLock !== "function") return;
    lockTimer = cfg.setTimeout(async () => {
      lockTimer = null;
      if (!monitored(run)) return;
      let locked = false;
      try {
        locked = Boolean(await adapter.shouldStopForLock!());
      } catch (error) {
        if (monitored(run)) trace("lock-check-fail", errorText(error));
      }
      if (!monitored(run)) return;
      if (locked) {
        trace("workstation-locked", "");
        toast("Voice mode stopped because Windows was locked.", "info", "Voice");
        stop("workstation-locked");
        return;
      }
      scheduleLockCheck(run);
    }, cfg.lockPollMs);
  }

  function startLockMonitor(run: number): void {
    clearLockMonitor();
    scheduleLockCheck(run);
  }

  function clearRouteMonitor(): void {
    if (routeTimer !== null) {
      cfg.clearTimeout(routeTimer);
      routeTimer = null;
    }
  }

  function stopForRouteChange(run: number, session: VoiceSession): void {
    if (!isCurrent(run)) return;
    toast("The active session changed. Voice mode stopped.", "warning", "Voice");
    trace("route-changed", adapter.sessionId(session));
    stop("route-changed");
  }

  async function operationRouteCurrent(session: VoiceSession): Promise<boolean> {
    if (typeof adapter.isRouteCurrent !== "function") return false;
    try {
      return (await adapter.isRouteCurrent(session)) === true;
    } catch {
      return false;
    }
  }

  function scheduleRouteCheck(run: number): void {
    if (!isCurrent(run) || !operation || !operation.session) return;
    const timer = cfg.setTimeout(async () => {
      routeTimer = null;
      if (!isCurrent(run) || !operation || !operation.session) return;
      const session = operation.session;
      const current = await operationRouteCurrent(session);
      if (!isCurrent(run)) return;
      if (!current) {
        stopForRouteChange(run, session);
        return;
      }
      scheduleRouteCheck(run);
    }, cfg.routePollMs);
    if (timer && typeof timer === "object" && "unref" in timer) {
      (timer as { unref?: () => void }).unref?.();
    }
    routeTimer = timer;
  }

  function startRouteMonitor(run: number): void {
    clearRouteMonitor();
    scheduleRouteCheck(run);
  }

  function pushNormalized(event: VoiceEvent | null): void {
    if (!operation || operation.kind !== "voice" || !currentTurn) return;
    if (!event) return;
    if (event.sessionID && event.sessionID !== operation.sessionId) return;
    eventQueue.push(event);
    signalWaiters();
  }

  function stopInternal(reason: string, nextState: string, nextDetail?: string): boolean {
    const hadOperation = Boolean(operation);
    const actor = operation ? ownerFor(operation.run) : null;
    const previousState = state;
    clearIdleTimer();
    clearLockMonitor();
    clearRouteMonitor();
    operation = null;
    currentTurn = null;
    eventQueue = [];
    handledPrompts = new Set();
    runCounter += 1;
    cancelSleepers();
    signalWaiters();
    setPreview("");
    if (nextState === STATES.OFF) setState(STATES.OFF, "");
    else setState(nextState, nextDetail || "");
    if (reason && (hadOperation || previousState !== STATES.OFF)) trace("voice-stop", reason);
    if (hadOperation) {
      // One request. The daemon stops capture and playback when it releases.
      callDaemon("releaseDaemon", actor);
    }
    return hadOperation;
  }

  function stop(reason: string): void {
    stopInternal(reason || "stopped", STATES.OFF, "");
  }

  function fail(run: number, reason: string, message = ""): void {
    if (!isCurrent(run)) return;
    if (message) toast(message, "error", "Voice");
    trace("voice-error", reason);
    stopInternal(reason, STATES.ERROR, shorten(reason, 100));
  }

  function normalizeEventList(value: unknown): VoiceEvent[] {
    if (!value) return [];
    if (Array.isArray(value)) return value.map(normalizeEvent).filter(Boolean) as VoiceEvent[];
    const normalized = normalizeEvent(value);
    return normalized ? [normalized] : [];
  }

  async function reconcile(session: VoiceSession, turn: VoiceTurn, run: number): Promise<VoiceEvent[]> {
    if (typeof adapter.reconcileTurn !== "function") return [];
    try {
      const value = await adapter.reconcileTurn(session, turn);
      if (!isVoice(run)) return [];
      return normalizeEventList(value);
    } catch (error) {
      if (isVoice(run)) trace("reconcile-fail", errorText(error));
      return [];
    }
  }

  // Ask a permission aloud only when the host window shows it. In auto-accept mode the
  // window answers a request at once, so after a short grace period it is no longer in
  // the window's own pending list. Without a host check, the request is never asked by voice.
  async function permissionShown(session: VoiceSession, data: VoicePermission, run: number): Promise<boolean> {
    if (typeof adapter.isPermissionPending !== "function") return false;
    if (cfg.permissionGraceMs > 0) {
      const waited = await sleep(cfg.permissionGraceMs, run);
      if (!waited || !isVoice(run)) return false;
    }
    try {
      if (!isVoice(run)) return false;
      return (await adapter.isPermissionPending(session, data)) === true;
    } catch (error) {
      if (isVoice(run)) trace("permission-check-fail", errorText(error));
      return false;
    }
  }

  function metadataKeys(data: VoicePermission): string {
    const metadata = data.metadata;
    if (!metadata || typeof metadata !== "object" || Array.isArray(metadata)) return "";
    return Object.keys(metadata)
      .slice(0, 32)
      .map((name) => name.replace(/[^A-Za-z0-9_.-]/g, "?").slice(0, 40))
      .sort()
      .join(",");
  }

  async function consumeEvent(run: number, session: VoiceSession, turn: VoiceTurn, event: VoiceEvent): Promise<TurnOutcome | null> {
    if (event.kind === "permission") {
      const data = event.data || {};
      const key = data.id ? `permission:${String(data.id)}` : "";
      if (key && handledPrompts.has(key)) return null;
      // Key names only: the values may hold a diff, a path or other content.
      trace("permission-metadata", metadataKeys(data));
      if (!(await permissionShown(session, data, run))) {
        if (!isVoice(run)) return null;
        // Not shown to the user, so never asked. Marked so a poll does not retry.
        if (key) handledPrompts.add(key);
        trace("permission-not-shown", String(data.id || ""));
        return null;
      }
      // Marked before asking: a prompt left for the screen is not asked again.
      if (key) handledPrompts.add(key);
      await handlePermission(data, session, run);
      return null;
    }
    if (event.kind === "form") {
      const form = event.form || {};
      const key = form.id ? `form:${String(form.id)}` : "";
      if (key && handledPrompts.has(key)) return null;
      if (key) handledPrompts.add(key);
      await handleForm(form, session, run);
      return null;
    }
    if (event.kind === "succeeded") return { kind: "success" };
    if (event.kind === "failed") return { kind: "failed", error: event.error };
    if (event.kind === "interrupted") return { kind: "interrupted", reason: event.reason || "" };
    if (event.kind === "idle") {
      const reconciled = await reconcile(session, turn, run);
      if (!isVoice(run)) return null;
      if (reconciled.length > 0) {
        for (let index = reconciled.length - 1; index >= 0; index -= 1) {
          eventQueue.unshift(reconciled[index]);
        }
      }
      return null;
    }
    return null;
  }

  async function sessionIsBusy(session: VoiceSession): Promise<boolean> {
    try {
      return Boolean(await adapter.isSessionBusy(session));
    } catch (error) {
      trace("session-busy-fail", errorText(error));
      return false;
    }
  }

  // A working session may take as long as it needs. Only an idle session with
  // no answer times out.
  async function pendingPromptEvents(session: VoiceSession, run: number): Promise<VoiceEvent[]> {
    if (typeof adapter.pendingPrompts !== "function") return [];
    try {
      const value = await adapter.pendingPrompts(session);
      if (!isVoice(run)) return [];
      return normalizeEventList(value);
    } catch (error) {
      if (isVoice(run)) trace("pending-prompts-fail", errorText(error));
      return [];
    }
  }

  async function waitTurn(run: number, session: VoiceSession, turn: VoiceTurn): Promise<TurnOutcome> {
    let deadline = cfg.now() + cfg.idleTimeoutMs;
    let lastPromptPoll = 0;
    while (isVoice(run) && currentTurn === turn) {
      if (eventQueue.length > 0) {
        const event = eventQueue.shift()!;
        const outcome = await consumeEvent(run, session, turn, event);
        if (!isVoice(run)) return { kind: "stopped" };
        if (outcome) return outcome;
        deadline = cfg.now() + cfg.idleTimeoutMs;
        continue;
      }
      await waitSignal(run, cfg.turnPollMs);
      if (!isVoice(run) || currentTurn !== turn) return { kind: "stopped" };
      if (eventQueue.length > 0) continue;
      if (await sessionIsBusy(session)) {
        deadline = cfg.now() + cfg.idleTimeoutMs;
        // A missed permission or form event is recovered from the server, at
        // most once every promptPollMs. Handled IDs are skipped when consumed.
        if (cfg.now() - lastPromptPoll >= cfg.promptPollMs) {
          lastPromptPoll = cfg.now();
          const pending = await pendingPromptEvents(session, run);
          if (!isVoice(run)) return { kind: "stopped" };
          for (let index = pending.length - 1; index >= 0; index -= 1) {
            eventQueue.unshift(pending[index]);
          }
          if (pending.length > 0) continue;
          if (typeof adapter.pendingPrompts === "function" && state === STATES.PAUSED) {
            setState(STATES.THINKING, "answered on screen");
          }
        }
        continue;
      }
      if (!isVoice(run)) return { kind: "stopped" };
      if (cfg.now() >= deadline) return { kind: "timeout" };
      const reconciled = await reconcile(session, turn, run);
      if (!isVoice(run)) return { kind: "stopped" };
      for (let index = reconciled.length - 1; index >= 0; index -= 1) {
        eventQueue.unshift(reconciled[index]);
      }
    }
    return { kind: "stopped" };
  }

  // Another window claimed voice while this one was busy.
  function movedAway(error: unknown): boolean {
    if (!error || (error as VoiceError)!.code !== "not_owner") return false;
    toast("Voice moved to another window.", "info", "Voice");
    stop("taken-over");
    return true;
  }

  async function rewriteSpeechForVoice(run: number, session: VoiceSession, text: string): Promise<string> {
    if (typeof adapter.rewriteSpeech !== "function") return text;
    if (!needsSpeechRewrite(text)) return text;
    if (text.length > SPEECH_REWRITE_MAX_CHARS) {
      trace("speech-rewrite-skip", `chars=${text.length}`);
      return text;
    }
    let enabled = true;
    if (typeof adapter.shouldRewriteSpeech === "function") {
      try {
        enabled = Boolean(await adapter.shouldRewriteSpeech(session));
      } catch (error) {
        trace("speech-rewrite-config-fail", errorText(error));
        enabled = false;
      }
    }
    if (!enabled || !isVoice(run)) return text;
    let timer: ReturnType<typeof setTimeout> | null = null;
    let timedOut = false;
    try {
      trace("speech-rewrite-start", `chars=${text.length}`);
      const rewritten = await Promise.race([
        Promise.resolve(adapter.rewriteSpeech(session, text)),
        new Promise<string>((resolve) => {
          timer = cfg.setTimeout(() => {
            timedOut = true;
            resolve("");
          }, cfg.rewriteTimeoutMs);
        }),
      ]);
      if (!isVoice(run)) return text;
      if (typeof rewritten === "string" && rewritten.trim()) {
        const value = rewritten.trim();
        trace("speech-rewrite-done", `chars=${value.length}`);
        return value;
      }
      trace(timedOut ? "speech-rewrite-timeout" : "speech-rewrite-empty", `chars=${text.length}`);
    } catch (error) {
      trace("speech-rewrite-fail", errorText(error));
    } finally {
      if (timer !== null) cfg.clearTimeout(timer);
    }
    return text;
  }

  async function speakFinal(run: number, session: VoiceSession, text: string): Promise<boolean> {
    const speechText = await rewriteSpeechForVoice(run, session, text);
    if (!isVoice(run)) return false;
    if (!(await routeStillCurrent(run, session))) return false;
    let failures = 0;
    while (isVoice(run)) {
      if (!(await routeStillCurrent(run, session))) return false;
      setState(STATES.SPEAKING, "");
      let spoken: VoiceSpoken;
      try {
        spoken = await adapter.speak(speechText, undefined, ownerFor(run), true);
        if (!isVoice(run)) return false;
        if (spoken && spoken.command === "stop") {
          trace("speak-stopped", spoken.command_explicit ? "explicit" : "bare");
          if (!spoken.command_explicit) return true;
          rememberLanguage(spoken.command_language);
          await stopByCommand(run);
          return false;
        }
        if (spoken && spoken.fatal === true) {
          fail(run, `speech worker failed: ${shorten(String(spoken.error || "lost"), 120)}`);
          return false;
        }
        if (spoken && spoken.error && spoken.spoken_chunks! > 0) {
          // Part of the answer was heard. Do not start it again.
          trace("speak-partial", spoken.error);
          toast(`Speech stopped early: ${shorten(spoken.error, 140)}`, "warning", "Voice");
          return true;
        }
        if (spoken && spoken.error) throw new Error(spoken.error);
        failures = 0;
        if (spoken && spoken.output_warning) {
          toast(`Audio output: ${shorten(spoken.output_warning, 140)}`, "warning", "Voice");
        }
        trace(
          "speak-done",
          `engine=${spoken.engine || ""} chunks=${spoken.spoken_chunks || 0}/${spoken.chunks || 0} ms=${spoken.speak_ms || 0} device=${shorten(spoken.output_device || "", 80)} fallback=${Boolean(spoken.output_fallback)} interrupted=${Boolean(spoken.interrupted)} truncated=${Boolean(spoken.truncated)}`,
        );
        return true;
      } catch (error) {
        if (!isVoice(run)) return false;
        if (movedAway(error)) return false;
        failures += 1;
        trace("speak-error", errorText(error));
        toast(`Speech failed: ${shorten(errorText(error), 140)}`, "error", "Voice");
        if (failures >= cfg.maxTransientFailures) {
          fail(run, `speech failed: ${shorten(errorText(error), 120)}`);
          return false;
        }
        const resumed = await sleep(cfg.transientDelayMs * failures, run);
        if (!resumed) return false;
      }
    }
    return false;
  }

  async function ensureDaemonForListen(run: number): Promise<boolean> {
    try {
      const ok = await adapter.ensureDaemon();
      if (!isVoice(run)) return false;
      return ok;
    } catch (error) {
      if (isVoice(run)) trace("daemon-ensure-fail", errorText(error));
      return false;
    }
  }

  async function listenRecoverable(
    run: number,
    session: VoiceSession,
    failures: number,
  ): Promise<{ failures: number; stopped: boolean; heard?: VoiceHeard }> {
    let heard!: VoiceHeard;
    try {
      heard = await adapter.listen(ownerFor(run));
    } catch (error) {
      failures += 1;
      if (!isVoice(run)) return { failures, stopped: true };
      if (movedAway(error)) return { failures, stopped: true };
      trace("listen-error", errorText(error));
      const recovered = await ensureDaemonForListen(run);
      if (!isVoice(run)) return { failures, stopped: true };
      if (!recovered) toast(`Listening failed: ${shorten(errorText(error), 140)}`, "error", "Voice");
      if (failures >= cfg.maxTransientFailures) {
        fail(run, `listening failed: ${shorten(errorText(error), 120)}`);
        return { failures, stopped: true };
      }
      const resumed = await sleep(cfg.transientDelayMs * failures, run);
      return { failures, stopped: !resumed };
    }
    if (!isVoice(run)) return { failures, stopped: true };
    if (!heard || heard.cancelled) {
      if (heard && heard.taken_over) toast("Voice moved to another window.", "info", "Voice");
      stop("cancelled");
      return { failures, stopped: true };
    }
    if (heard.error) {
      failures += 1;
      trace("listen-error", errorText(heard.error));
      if (heard.fatal === true) {
        fail(run, `recognition worker failed: ${shorten(errorText(heard.error), 120)}`);
        return { failures, stopped: true };
      }
      const recovered = await ensureDaemonForListen(run);
      if (!isVoice(run)) return { failures, stopped: true };
      if (!recovered) toast(`Listening failed: ${shorten(errorText(heard.error), 140)}`, "error", "Voice");
      if (failures >= cfg.maxTransientFailures) {
        fail(run, `listening failed: ${shorten(errorText(heard.error), 120)}`);
        return { failures, stopped: true };
      }
      const resumed = await sleep(cfg.transientDelayMs * failures, run);
      return { failures, stopped: !resumed };
    }
    return { failures: 0, stopped: false, heard };
  }

  async function routeStillCurrent(run: number, session: VoiceSession): Promise<boolean> {
    let current = false;
    if (typeof adapter.isRouteCurrent === "function") {
      try {
        current = (await adapter.isRouteCurrent(session)) === true;
      } catch (error) {
        if (isCurrent(run)) trace("route-check-fail", errorText(error));
        current = false;
      }
    }
    if (!isCurrent(run)) return false;
    if (!current) {
      stopForRouteChange(run, session);
      return false;
    }
    return true;
  }

  // A transcript that was not sent is kept, never dropped.
  async function keepUnsent(session: VoiceSession, transcript: string): Promise<void> {
    try {
      await adapter.keepDraft?.(session, transcript);
    } catch (error) {
      trace("draft-save-fail", errorText(error));
    }
  }

  // The user said a stop command. Confirm it aloud, then leave voice mode.
  async function stopByCommand(run: number): Promise<void> {
    trace("voice-command", "stop");
    const language = promptLanguage();
    const message = language === "fr" ? "Mode vocal arrêté." : "Voice mode stopped.";
    setState(STATES.SPEAKING, "stopping");
    try {
      // The confirmation is best effort. Voice mode stops even when speech hangs.
      await Promise.race([adapter.speak(message, language, ownerFor(run)), sleep(cfg.stopSpeechMs, run)]);
    } catch (error) {
      trace("stop-speak-fail", errorText(error));
    }
    if (!isVoice(run)) return;
    toast(message, "info", "Voice");
    stop("voice-command");
  }

  // Route one heard transcript to the session. Returns the turn once the prompt is accepted.
  // Any transcript that never reached the session or the composer is kept as a draft, including
  // one edited in a review dialog that finished after voice mode stopped.
  async function submitTranscript(run: number, session: VoiceSession, heard: VoiceHeard): Promise<SubmitOutcome | null> {
    let transcript = String(heard.text);
    let delivered = false;
    try {
      if (!(await routeStillCurrent(run, session))) return null;
      let autoSend = false;
      try {
        autoSend = Boolean(await adapter.shouldAutoSend(session));
      } catch (error) {
        // Unknown preference fails closed to review.
        trace("autosend-fail", errorText(error));
        autoSend = false;
      }
      if (!isVoice(run)) return null;
      if (autoSend && heard.uncertain) {
        trace("transcript-uncertain", `chars=${transcript.length}`);
        if (!(await confirmTranscript(transcript, run, session))) {
          if (isVoice(run)) setState(STATES.LISTENING, "not sent");
          return null;
        }
      }
      if (!autoSend) {
        setState(STATES.REVIEWING, "transcript");
        let reviewed: VoiceReview | undefined;
        try {
          reviewed = await adapter.reviewTranscript(transcript, session);
        } catch (error) {
          if (isVoice(run)) {
            fail(run, `review failed: ${shorten(errorText(error), 120)}`, `Review failed: ${shorten(errorText(error), 140)}`);
          }
          return null;
        }
        const edited = reviewed && reviewed.action === "send" && typeof reviewed.text === "string" ? reviewed.text.trim() : "";
        // Keep an edited text before the run check: the dialog may return after voice mode stopped.
        if (edited) transcript = edited;
        if (!isVoice(run)) return null;
        if (!edited) {
          // "inserted": the text is already in the host composer.
          if (reviewed && reviewed.action === "inserted") delivered = true;
          stop("review-cancelled");
          return null;
        }
      }
      if (!(await routeStillCurrent(run, session))) return null;
      let busy = false;
      try {
        busy = Boolean(await adapter.isSessionBusy(session));
      } catch (error) {
        if (isVoice(run)) trace("session-busy-fail", errorText(error));
        busy = true;
      }
      if (!isVoice(run)) return null;
      if (busy) {
        toast("The session became busy. Prompt not sent.", "warning", "Voice");
        setState(STATES.LISTENING, "session busy");
        return { busy: true };
      }
      setPreview(transcript);
      trace(
        "transcript",
        `chars=${transcript.length} listen_ms=${heard.listen_ms || 0} transcribe_ms=${heard.transcribe_ms || 0} device=${shorten(heard.input_device || "", 80)} overflows=${heard.overflows || 0}`,
      );
      setState(STATES.THINKING, "sent");
      const turn: VoiceTurn = {
        startedAt: cfg.now(),
        text: transcript,
        promptId: "",
        baselineIds: null,
        sent: false,
      };
      handledPrompts = new Set();
      try {
        if (typeof adapter.beginTurn === "function") await adapter.beginTurn(session, turn);
        if (!isVoice(run)) return null;
        if (!(await routeStillCurrent(run, session))) return null;
        // Events left from the previous turn must not end this one.
        eventQueue = [];
        currentTurn = turn;
        const accepted = await adapter.sendPrompt(session, transcript, turn);
        // The prompt reached the session even if voice mode stopped while it was on its way.
        delivered = true;
        if (!isVoice(run)) return null;
        if (accepted && accepted.promptId) turn.promptId = String(accepted.promptId);
        turn.sent = true;
        return { turn };
      } catch (error) {
        if (currentTurn === turn) currentTurn = null;
        if (!isVoice(run)) return null;
        trace("prompt-fail", errorText(error));
        toast(`Send failed: ${shorten(errorText(error), 140)}`, "error", "Voice");
        setState(STATES.LISTENING, "send failed");
        return null;
      }
    } finally {
      if (!delivered) await keepUnsent(session, transcript);
    }
  }

  async function runVoice(run: number, sessionHint?: string): Promise<void> {
    let session: VoiceSession;
    try {
      session = await adapter.ensureSession(sessionHint);
    } catch (error) {
      fail(run, `session failed: ${shorten(errorText(error), 120)}`, `Could not create or open a session: ${shorten(errorText(error), 140)}`);
      return;
    }
    if (!isVoice(run)) return;
    const sessionId = adapter.sessionId(session);
    if (!sessionId) {
      fail(run, "session returned no id", "Could not create or open a session.");
      return;
    }
    bindSession(session, sessionId);
    trace("voice-start", sessionId);
    setState(STATES.STARTING, "loading voice daemon");
    let ready = false;
    try {
      ready = await adapter.ensureDaemon();
    } catch (error) {
      if (isVoice(run)) {
        trace("daemon-ensure-fail", errorText(error));
        fail(run, `daemon failed: ${shorten(errorText(error), 120)}`, `Voice daemon error: ${shorten(errorText(error), 140)}`);
      }
      return;
    }
    if (!isVoice(run)) return;
    if (!ready) {
      fail(run, "daemon did not start");
      return;
    }
    try {
      await adapter.claimDaemon?.(ownerFor(run));
    } catch (error) {
      fail(run, `voice is busy: ${shorten(errorText(error), 120)}`, `Voice is busy: ${shorten(errorText(error), 140)}`);
      return;
    }
    if (!isVoice(run)) return;
    startLockMonitor(run);
    if (typeof adapter.beep === "function") {
      try {
        const beep = await adapter.beep(ownerFor(run));
        if (!isVoice(run)) return;
        if (beep && beep.played) {
          trace(
            "beep-done",
            `ms=${beep.beep_ms || 0} device=${shorten(String(beep.output_device || ""), 80)} fallback=${Boolean(beep.output_fallback)}`,
          );
          if (beep.output_warning) {
            toast(`Audio output: ${shorten(String(beep.output_warning), 140)}`, "warning", "Voice");
          }
        } else if (beep && beep.error) {
          trace("beep-fail", shorten(String(beep.error), 120));
        }
      } catch (error) {
        if (isVoice(run)) trace("beep-fail", errorText(error));
      }
    }
    if (!isVoice(run)) return;
    let listenFailures = 0;
    let busyNoticeShown = false;
    while (isVoice(run)) {
      if (!(await routeStillCurrent(run, session))) return;
      let busyBeforeCapture = false;
      try {
        busyBeforeCapture = Boolean(await adapter.isSessionBusy(session));
      } catch (error) {
        if (isVoice(run)) trace("session-busy-fail", errorText(error));
        busyBeforeCapture = true;
      }
      if (!isVoice(run)) return;
      if (busyBeforeCapture) {
        // The timer runs only while voice mode waits for speech, not while the session works.
        clearIdleTimer();
        if (!busyNoticeShown) {
          toast("The session is busy. Voice mode is waiting for it to become idle.", "warning", "Voice");
          busyNoticeShown = true;
        }
        setState(STATES.LISTENING, "session busy");
        const waited = await sleep(cfg.transientDelayMs, run);
        if (!waited) return;
        continue;
      }
      busyNoticeShown = false;
      setState(STATES.LISTENING, "");
      await ensureIdleTimer(run, session);
      if (!isVoice(run)) return;
      const outcome = await listenRecoverable(run, session, listenFailures);
      listenFailures = outcome.failures;
      if (outcome.stopped || !isVoice(run)) return;
      const heard = outcome.heard;
      if (!heard) continue;
      rememberLanguage(heard.language);
      if (heard.reason === "no_speech_timeout") continue;
      if (!heard.text) {
        if (heard.wake) {
          clearIdleTimer();
          await ensureIdleTimer(run, session);
          trace("listen-wake", "heard");
          setState(STATES.LISTENING, "wake word heard");
          continue;
        }
        const why = heard.dropped ? `not caught (${heard.dropped})` : "not caught";
        trace("listen-dropped", `reason=${heard.dropped || heard.reason || "empty"}`);
        setState(STATES.LISTENING, why);
        continue;
      }
      if (heard.command === "stop") {
        await stopByCommand(run);
        return;
      }
      clearIdleTimer();
      const submitted = await submitTranscript(run, session, heard);
      if (!isVoice(run)) return;
      if (!submitted) continue;
      if (submitted.busy) {
        busyNoticeShown = true;
        continue;
      }
      const turn = submitted.turn!;

      const terminal = await waitTurn(run, session, turn);
      if (!isVoice(run)) return;
      currentTurn = null;
      if (terminal.kind === "stopped") return;
      if (terminal.kind === "timeout") {
        trace("turn-timeout", sessionId);
        fail(run, "turn timed out", "The session went idle without an answer. Voice mode stopped.");
        return;
      }
      if (terminal.kind === "failed") {
        const reason = shorten(errorText(terminal.error), 140);
        trace("turn-failed", reason);
        toast(`Voice turn failed: ${reason}`, "error", "Voice");
        setState(STATES.LISTENING, "turn failed");
        continue;
      }
      if (terminal.kind === "interrupted") {
        trace("turn-interrupted", terminal.reason || "");
        toast("Voice turn interrupted.", "info", "Voice");
        setState(STATES.LISTENING, "turn interrupted");
        continue;
      }
      if (terminal.kind !== "success") {
        setState(STATES.LISTENING, "turn ended");
        continue;
      }
      let finalText = "";
      try {
        finalText = String((await adapter.fetchAnswer(session, turn)) || "");
      } catch (error) {
        trace("answer-fetch-fail", errorText(error));
      }
      if (!isVoice(run)) return;
      if (!finalText.trim()) {
        trace("answer-empty", sessionId);
        setState(STATES.LISTENING, "no answer to speak");
        continue;
      }
      // The daemon may have exited while the session was working.
      let awake = false;
      try {
        awake = await adapter.ensureDaemon();
      } catch (error) {
        trace("daemon-ensure-fail", errorText(error));
      }
      if (!isVoice(run)) return;
      if (!awake) {
        fail(run, "daemon did not start");
        return;
      }
      trace("speak-start", `chars=${finalText.length}`);
      const spoke = await speakFinal(run, session, finalText);
      if (!spoke) return;
    }
  }

  function finishOperation(run: number): void {
    if (!isCurrent(run)) return;
    const actor = ownerFor(run);
    finishedSessionId = operation ? operation.sessionId : "";
    clearIdleTimer();
    clearLockMonitor();
    clearRouteMonitor();
    operation = null;
    callDaemon("releaseDaemon", actor);
    runCounter += 1;
    eventQueue = [];
    cancelSleepers();
    signalWaiters();
    setPreview("");
    setState(STATES.OFF, "");
  }

  function startVoice(sessionHint?: string): Promise<boolean> {
    if (stopped || operation) return Promise.resolve(false);
    const run = runCounter + 1;
    runCounter = run;
    operation = { kind: "voice", run, sessionId: "", session: null };
    currentTurn = null;
    eventQueue = [];
    handledPrompts = new Set();
    setPreview("");
    setState(STATES.STARTING, "loading voice session");
    trace("command", "voice-start");
    return runVoice(run, sessionHint)
      .catch((error) => {
        if (isVoice(run)) {
          trace("loop-error", errorText(error));
          fail(run, `voice error: ${shorten(errorText(error), 120)}`, `Voice loop error: ${shorten(errorText(error), 140)}`);
        }
      })
      .then(() => true);
  }

  function startDictation(sessionHint?: string): Promise<boolean> {
    if (stopped || operation) return Promise.resolve(false);
    const run = runCounter + 1;
    runCounter = run;
    operation = { kind: "dictation", run, sessionId: "", session: null };
    currentTurn = null;
    eventQueue = [];
    setPreview("");
    setState(STATES.STARTING, "loading voice session");
    trace("command", "dictate-start");
    return runDictation(run, sessionHint)
      .catch((error) => {
        if (isCurrent(run)) {
          trace("dictate-loop-error", errorText(error));
          toast(`Dictation error: ${shorten(errorText(error), 140)}`, "error", "Voice dictation");
          finishOperation(run);
        }
      })
      .then(() => true);
  }

  function startSetup(sessionHint?: string): Promise<boolean> {
    if (stopped || operation) return Promise.resolve(false);
    const run = runCounter + 1;
    runCounter = run;
    operation = { kind: "setup", run, sessionId: "", session: null };
    currentTurn = null;
    eventQueue = [];
    setPreview("");
    setState(STATES.STARTING, "loading voice session");
    trace("command", "setup-start");
    return runSetup(run, sessionHint)
      .then((outcome) => {
        if (outcome === "saved-voice" && !stopped && !operation && finishedSessionId) {
          void startVoice(finishedSessionId);
        }
        return true;
      })
      .catch((error) => {
        if (isCurrent(run)) {
          trace("setup-loop-error", errorText(error));
          toast(`Voice setup error: ${shorten(errorText(error), 140)}`, "error", "Voice");
          finishOperation(run);
        }
        return true;
      });
  }

  function cancelDictation(): boolean {
    if (!operation || operation.kind !== "dictation") return false;
    stop("dictation-cancelled");
    return true;
  }

  function toggleVoice(sessionHint?: string): Promise<boolean> {
    if (stopped) return Promise.resolve(false);
    if (operation && operation.kind === "dictation") {
      cancelDictation();
      return Promise.resolve(false);
    }
    if (!operation) {
      if (state === STATES.ERROR) setState(STATES.OFF, "");
      return startVoice(sessionHint);
    }
    if (state === STATES.SPEAKING && detail !== "prompt") {
      hush();
      return Promise.resolve(false);
    }
    stop("toggle-off");
    return Promise.resolve(false);
  }

  function hush(): boolean {
    if (state !== STATES.SPEAKING || !operation) return false;
    trace("command", "hush");
    callDaemon("hushDaemon", ownerFor(operation.run));
    return true;
  }

  function dispose(): void {
    if (stopped) return;
    stop("cleanup");
    stopped = true;
  }

  return {
    startVoice,
    startDictation,
    startSetup,
    cancelDictation,
    toggleVoice,
    hush,
    stop,
    dispose,
    handleEvent(raw: unknown): void {
      pushNormalized(normalizeEvent(raw));
    },
    getState: () => state,
    getDetail: () => detail,
    getPreview: () => preview,
    isVoiceActive: () => Boolean(operation && operation.kind === "voice"),
    isDictating: () => Boolean(operation && operation.kind === "dictation"),
    isSettingUp: () => Boolean(operation && operation.kind === "setup"),
    isBusy: () => Boolean(operation),
    getOperation: () => operation,
  };
}

export {
  DEFAULT_PORT,
  DAEMON_PROTOCOL,
  STATES,
  createVoiceCore,
  formChoices,
  isVoiceHealth,
  normalizeEvent,
  selectTurnAnswer,
};
