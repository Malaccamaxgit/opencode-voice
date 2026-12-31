// Shared daemon client for the TUI and Desktop shells. The host supplies only
// what differs: transport, token storage, daemon spawn, message pages and UI.
import { selectTurnAnswer } from "./voice_answer.ts";
import {
  DEFAULT_VOICE_MODE_TIMEOUT_MINUTES,
  MAX_VOICE_MODE_TIMEOUT_MINUTES,
  isVoiceHealth,
} from "./voice_constants.ts";
import { errorText, shorten } from "./voice_text.ts";

const MAX_MESSAGE_PAGES = 10;
const LISTEN_TIMEOUT_MS = 10 * 60 * 1000;
const SPEAK_TIMEOUT_MS = 10 * 60 * 1000;

// Speech speeds offered by both pickers. 1.2 is the default, 1.0 is unchanged.
export const SPEED_CHOICES = [0.9, 1.0, 1.1, 1.15, 1.2, 1.3, 1.4, 1.5];

export function speedChoiceValue(speed: unknown): string {
  const value = Number(speed);
  return Number.isFinite(value) && value > 0 ? String(value) : "";
}

export function speedLabel(speed: unknown): string {
  const value = Number(speed);
  if (!Number.isFinite(value)) return String(speed);
  if (value === 1) return "1.0x (normal)";
  if (value === 1.2) return "1.2x (default)";
  return `${String(value)}x`;
}

export function speedOptions(current: unknown): Array<{ value: string; label: string }> {
  const value = speedChoiceValue(current);
  const numbers = SPEED_CHOICES.map((item) => Number(item));
  if (value && !numbers.some((item) => String(item) === value)) numbers.push(Number(value));
  numbers.sort((a, b) => a - b);
  return numbers.map((item) => ({ value: String(item), label: speedLabel(item) }));
}

export function formatBytes(value: unknown): string {
  const bytes = Number(value) || 0;
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KiB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MiB`;
}

// The /voice-doctor and Settings > Voice diagnostics text. Never include a
// transcript or answer body: health and config hold counts, names and timings.
export function doctorLines(
  health: Partial<VoiceHealth> | null | undefined,
  config: VoiceConfig | null | undefined,
  trace: { path: string; bytes: number } | null = null,
  voices: VoiceCatalogue | null | undefined = null,
  engines: EngineCatalogue | null | undefined = null,
): string[] {
  const info: Partial<VoiceHealth> = health || {};
  const cfg: VoiceConfig = config || {};
  const engineState = engines || null;
  const sttEngine = info.stt_engine || cfg.sttEngine || (engineState && engineState.stt && engineState.stt.active) || "?";
  const ttsEngine = info.tts_engine || cfg.ttsEngine || (engineState && engineState.tts && engineState.tts.active) || "?";
  const voicesKeyMap =
    voices && voices.configKeysByLanguage && typeof voices.configKeysByLanguage === "object"
      ? voices.configKeysByLanguage
      : {};
  const engineKeyMap: Record<string, string> = {};
  if (engineState && Array.isArray(engineState.settings)) {
    for (const setting of engineState.settings) {
      if (!setting || typeof setting.language !== "string" || !setting.language) continue;
      if (setting.component !== "tts" || setting.engine !== ttsEngine) continue;
      if (typeof setting.key === "string" && setting.key) engineKeyMap[setting.language] = setting.key;
    }
  }
  const defaults = voices && voices.defaults && typeof voices.defaults === "object" ? voices.defaults : {};
  const configured =
    Array.isArray(cfg.languages) && cfg.languages.length > 0
      ? cfg.languages.map((item) => String(item || "").toLowerCase()).filter(Boolean)
      : Object.keys(voicesKeyMap).length > 0
        ? Object.keys(voicesKeyMap)
        : Object.keys(engineKeyMap);
  const voiceParts: string[] = [];
  for (const language of configured) {
    const voiceKey =
      typeof voicesKeyMap[language] === "string"
        ? voicesKeyMap[language]
        : typeof engineKeyMap[language] === "string"
          ? engineKeyMap[language]
          : "";
    const value = (voiceKey && cfg[voiceKey]) || defaults[language];
    voiceParts.push(`${language.toUpperCase()} ${value || "?"}`);
  }
  const owner = info.active_owner
    ? `${info.owner_state} ${info.active_owner.clientId}#${info.active_owner.generation}`
    : "none";
  const lines = [
    `Daemon: v${info.version || "?"} protocol ${info.protocol || "?"} | ${info.ready ? "ready" : "not ready"}`,
    `STT: ${sttEngine} | ${info.stt_model || "?"} on ${
      info.stt_device || "?"
    }/${info.stt_compute || "?"} | language ${info.stt_language_id || "?"}${
      info.stt_warning ? ` | ${shorten(info.stt_warning, 100)}` : ""
    }`,
    ...(info.stt_error ? [`STT error: ${shorten(info.stt_error, 160)}`] : []),
    `TTS: ${ttsEngine}${voiceParts.length > 0 ? ` | ${voiceParts.join(" | ")}` : ""}${
      info.tts_device ? ` | ${info.tts_device}` : ""
    }${info.tts_warning ? ` | ${shorten(info.tts_warning, 100)}` : ""}`,
    ...(info.tts_error ? [`TTS error: ${shorten(info.tts_error, 160)}`] : []),
    `Input: configured ${cfg.inputDevice || "default"} | last ${info.last_input_device || "none"}`,
    `Output: configured ${cfg.outputDevice || "default"} | last ${info.last_output_device || "none"}${
      info.last_output_fallback ? " (fallback)" : ""
    }`,
    `Owner: ${owner}`,
    `Last error: ${info.last_error ? shorten(info.last_error, 140) : "none"}`,
    `Daemon log: ${info.log_path || "?"} (${formatBytes(info.log_bytes)})`,
  ];
  if (trace) lines.push(`Plugin trace: ${trace.path || "disabled"} (${formatBytes(trace.bytes)})`);
  return lines;
}

export function createVoiceClient(host: VoiceClientHost) {
  if (!host || typeof host !== "object") {
    throw new TypeError("createVoiceClient requires a host");
  }
  const sleep = host.sleep || ((ms: number) => new Promise<void>((resolve) => setTimeout(() => resolve(), ms)));
  const now = host.now || (() => Date.now());
  const trace = (event: string, detail?: unknown) => {
    try {
      host.trace?.(event, detail === undefined ? "" : String(detail));
    } catch {
      // Tracing must not change behaviour.
    }
  };
  const toast = (message: string, variant: VoiceVariant = "info", title = "Voice") => {
    try {
      host.toast?.(message, variant, title);
    } catch {
      // A toast failure must not break the call.
    }
  };
  const ownerBody = (owner: unknown): object => (owner && typeof owner === "object" ? owner : {});

  // The daemon owns the reply shapes. The caller names the one it expects.
  async function call<T>(method: "GET" | "POST", path: string, body?: unknown, timeoutMs?: number): Promise<T> {
    try {
      return await host.request(method, path, body, timeoutMs) as T;
    } catch (error) {
      const failure = error as (VoiceError & { phase?: string }) | null | undefined;
      const safeRetry = failure && failure.status === 401 && (!failure.phase || failure.phase === "hello" || failure.phase === "http");
      if (safeRetry) {
        // The token file can be recreated while the host runs. Read it once more.
        await host.readToken!(true);
        return await host.request(method, path, body, timeoutMs) as T;
      }
      throw error;
    }
  }

  const get = <T>(path: string, timeoutMs?: number) => call<T>("GET", path, undefined, timeoutMs);
  const post = <T>(path: string, body?: unknown, timeoutMs?: number) => call<T>("POST", path, body, timeoutMs);

  // Why the last health check failed: "", "protocol", "token" or "down".
  let healthIssue = "";

  async function healthCheck(timeoutMs = 1000): Promise<VoiceHealth | null> {
    healthIssue = "";
    try {
      const value = await get<VoiceHealth | null>("/health", timeoutMs);
      if (!isVoiceHealth(value)) {
        trace("health-protocol-mismatch", String(value && (value as VoiceHealth).protocol));
        healthIssue = "protocol";
        return null;
      }
      return value;
    } catch (error) {
      healthIssue = error && (error as VoiceError)!.status === 401 ? "token" : "down";
      return null;
    }
  }

  async function ensureDaemonUp() {
    let health = await healthCheck(700);
    if (health) return true;
    if (healthIssue === "protocol" || healthIssue === "token") {
      // Something already answers on the port. A second daemon could not bind it.
      const why =
        healthIssue === "protocol"
          ? "runs another version"
          : "could not prove itself. It is an older daemon, one with another client token, or another program";
      trace("daemon-mismatch", healthIssue);
      toast(`The voice daemon on ${host.base || "the voice port"} ${why}. Stop its pythonw process, then try again.`, "error", "Voice");
      return false;
    }
    try {
      await host.spawnDaemon!();
    } catch (error) {
      trace("spawn-fail", errorText(error));
      toast(errorText(error), "error", "Voice");
      return false;
    }
    const deadline = now() + 15000;
    while (now() < deadline) {
      await sleep(350);
      if (host.isStopped && host.isStopped()) return false;
      health = await healthCheck(800);
      if (health) return true;
    }
    trace("daemon-up-timeout", host.base || "");
    toast("Voice daemon did not start. Run /voice-doctor for details.", "error", "Voice");
    return false;
  }

  async function ensureDaemon(options: { showStatus?: boolean; cancelable?: boolean } | null = null): Promise<boolean> {
    options = options || {};
    const showStatus = options.showStatus !== false;
    const cancelable = options.cancelable !== false;
    const busy = () => Boolean(host.isBusy && host.isBusy());
    const setStatus = (state: string, detail: string) => {
      try {
        host.setStatus?.(state, detail);
      } catch {
        // The host adapter owns paint failures.
      }
    };
    if (!(await ensureDaemonUp())) {
      if (busy()) setStatus("error", "daemon did not start");
      return false;
    }
    let health = await healthCheck(1200);
    if (!health) {
      toast("Voice daemon stopped responding.", "error", "Voice");
      if (busy()) setStatus("error", "daemon stopped");
      return false;
    }
    const deadline = now() + 180000;
    while (!health.ready) {
      if (health.stt_error || health.tts_error) {
        const detail = health.stt_error || health.tts_error;
        trace("daemon-error", detail);
        toast(`Voice models failed: ${shorten(detail, 140)}`, "error", "Voice");
        if (busy()) setStatus("error", shorten(detail, 60));
        return false;
      }
      if (cancelable && !busy()) return false;
      if (now() > deadline) {
        toast("Voice models are taking too long to load.", "error", "Voice");
        if (busy()) setStatus("error", "model loading timed out");
        return false;
      }
      if (showStatus) setStatus("starting", "loading voice models");
      await sleep(700);
      health = await healthCheck(1500);
      if (!health) {
        toast("Voice daemon stopped while loading models.", "error", "Voice");
        if (busy()) setStatus("error", "daemon stopped");
        return false;
      }
    }
    trace(
      "daemon-ready",
      JSON.stringify({
        stt_device: health.stt_device,
        stt_warning: health.stt_warning || "",
        tts_engine: health.tts_engine,
      }),
    );
    return true;
  }

  // Returns {} when the reply holds no config, and rejects on a transport error.
  async function readConfig(timeoutMs = 3000): Promise<VoiceConfig> {
    const response = await get<VoiceConfigReply>("/config", timeoutMs);
    return response && response.config ? response.config : {};
  }

  async function saveConfig(patch: Partial<VoiceConfig>, timeoutMs?: number): Promise<VoiceConfig> {
    const response = await post<VoiceConfigReply>("/config", patch, timeoutMs);
    return response && response.config ? response.config : {};
  }

  async function saveStartupConfig(patch: Partial<VoiceConfig>, timeoutMs?: number): Promise<VoiceConfig> {
    const response = await post<VoiceConfigReply>("/config/startup", patch, timeoutMs);
    return response && response.config ? response.config : {};
  }

  async function saveConfigTransaction(
    live: Partial<VoiceConfig>,
    startup: Partial<VoiceConfig>,
    timeoutMs?: number,
  ): Promise<VoiceConfigReply> {
    return await post<VoiceConfigReply>("/config/transaction", { live, startup }, timeoutMs);
  }

  async function readDevices(timeoutMs = 5000): Promise<VoiceDevices> {
    return await get<VoiceDevices>("/devices", timeoutMs);
  }

  async function readVoices(timeoutMs = 15000): Promise<VoiceCatalogue> {
    return await get<VoiceCatalogue>("/voices", timeoutMs);
  }

  async function readEngines(timeoutMs = 15000): Promise<EngineCatalogue> {
    return await get<EngineCatalogue>("/engines", timeoutMs);
  }

  // An unknown or unreadable preference fails closed to review.
  async function shouldAutoSend() {
    try {
      const config = await readConfig(5000);
      return config.autoSend === true;
    } catch (error) {
      trace("autosend-config-fail", errorText(error));
      return false;
    }
  }

  // An unreadable preference disables the extra model call.
  async function shouldRewriteSpeech(): Promise<boolean> {
    try {
      const config = await readConfig(3000);
      if (Object.keys(config).length === 0) return false;
      return config.speechRewrite !== false;
    } catch (error) {
      trace("speech-rewrite-config-fail", errorText(error));
      return false;
    }
  }

  // An unreadable stopOnLock setting keeps the default on. A failed lock query
  // never stops voice mode.
  async function shouldStopForLock(): Promise<boolean> {
    let enabled = true;
    try {
      const config = await readConfig(3000);
      if (config.stopOnLock === false) enabled = false;
    } catch (error) {
      trace("lock-config-fail", errorText(error));
    }
    if (!enabled) return false;
    try {
      const health = await get<VoiceHealth>("/health", 3000);
      return Boolean(health && health.workstation_locked === true);
    } catch (error) {
      trace("lock-check-fail", errorText(error));
      return false;
    }
  }

  // A missing or unreadable timeout falls back to the 15 minute default.
  async function voiceModeTimeoutMinutes(): Promise<number> {
    try {
      const config = await readConfig(5000);
      const value = config.voiceModeTimeoutMinutes;
      if (typeof value !== "number" || !Number.isFinite(value) || value < 0) {
        return DEFAULT_VOICE_MODE_TIMEOUT_MINUTES;
      }
      return Math.min(MAX_VOICE_MODE_TIMEOUT_MINUTES, Math.trunc(value));
    } catch (error) {
      trace("voice-timeout-config-fail", errorText(error));
      return DEFAULT_VOICE_MODE_TIMEOUT_MINUTES;
    }
  }

  async function messagePage(session: VoiceSession, cursor: string): Promise<{ data: VoiceMessage[]; next: string }> {
    const page = await host.listMessages!(session, cursor || "");
    const data: VoiceMessage[] = page && Array.isArray(page.data) ? page.data : [];
    const next = page && page.next ? String(page.next) : "";
    return { data, next };
  }

  // Follow older pages until the voice prompt or a baseline message appears.
  async function listTurnMessages(session: VoiceSession, turn: VoiceTurn): Promise<VoiceMessage[]> {
    const wanted = new Set<string>();
    if (turn && turn.promptId) wanted.add(String(turn.promptId));
    if (turn && Array.isArray(turn.baselineIds)) {
      for (const id of turn.baselineIds) wanted.add(String(id));
    }
    let items: VoiceMessage[] = [];
    let cursor = "";
    for (let page = 0; page < MAX_MESSAGE_PAGES; page += 1) {
      const { data, next } = await messagePage(session, cursor);
      items = items.concat(data);
      if (!next || data.length === 0) break;
      if (data.some((message) => message && wanted.has(String(message.id)))) break;
      cursor = next;
    }
    return items;
  }

  async function beginTurn(session: VoiceSession, turn: VoiceTurn): Promise<void> {
    const { data } = await messagePage(session, "");
    turn.baselineIds = data.map((message) => (message && message.id ? String(message.id) : "")).filter(Boolean);
  }

  async function fetchAnswer(session: VoiceSession, turn: VoiceTurn): Promise<string> {
    if (turn && turn.reconciledAnswer) return turn.reconciledAnswer;
    for (let attempt = 0; attempt < 5; attempt += 1) {
      if (attempt > 0) await sleep(180);
      try {
        const items = await listTurnMessages(session, turn);
        const selected = selectTurnAnswer(items, turn);
        if (selected.status === "found") return selected.text!;
        if (selected.status === "ambiguous" || selected.status === "invalid" || selected.status === "empty") {
          turn.answerIssue = selected as { status: string; reason: string };
          trace("answer-correlation", `${selected.status}: ${selected.reason}`);
          return "";
        }
      } catch (error) {
        trace("answer-fetch-fail", errorText(error));
      }
    }
    return "";
  }

  async function isWorking(session: VoiceSession): Promise<boolean> {
    if (typeof host.isSessionWorking !== "function") return false;
    try {
      return Boolean(await host.isSessionWorking(session));
    } catch (error) {
      // Unknown session state: keep waiting, as before.
      return true;
    }
  }

  async function reconcileTurn(session: VoiceSession, turn: VoiceTurn) {
    if (await isWorking(session)) return null;
    const text = await fetchAnswer(session, turn);
    if (text) {
      turn.reconciledAnswer = text;
      return { type: "session.execution.succeeded", data: { sessionID: session.id } };
    }
    if (turn.answerIssue) {
      return { type: "session.execution.succeeded", data: { sessionID: session.id } };
    }
    return null;
  }

  async function outputTest(clientId: string, cancelled?: () => boolean) {
    let language = "fr";
    try {
      const config = await readConfig(2000);
      const languages = config.languages;
      if (Array.isArray(languages) && languages[0] === "en") language = "en";
    } catch {
      // French is the default.
    }
    if (cancelled && cancelled()) return;
    const sample =
      language === "en" ? "Hello, this is an audio output test." : "Bonjour, ceci est un test de la sortie audio.";
    // A separate client ID: an output test must never take voice from a conversation.
    const owner = { clientId: `${clientId}-test`, generation: Date.now() };
    if (cancelled && cancelled()) return;
    try {
      const result = await post<VoiceSpoken>("/speak", Object.assign({ text: sample, language }, owner), 60000);
      if (result.error) {
        toast(`Output test failed: ${shorten(result.error, 140)}`, "error", "Voice");
      } else if (result.output_warning) {
        toast(`Output test fallback: ${shorten(result.output_warning, 140)}`, "warning", "Voice");
      } else {
        toast(`Output test played on ${result.output_device || "the configured output"}.`, "success", "Voice");
      }
      trace("output-test", `device=${shorten(result.output_device || "", 80)} fallback=${Boolean(result.output_fallback)}`);
    } catch (error) {
      if (error && (error as VoiceError)!.status === 409) {
        toast("Voice is in use. Stop voice mode, then run the output test again.", "warning", "Voice");
      } else {
        toast(`Output test failed: ${shorten(errorText(error), 140)}`, "error", "Voice");
      }
    } finally {
      post("/release", owner, 1500).catch(() => {});
    }
  }

  return {
    call,
    get,
    post,
    healthCheck,
    ensureDaemonUp,
    ensureDaemon,
    readConfig,
    saveConfig,
    saveStartupConfig,
    saveConfigTransaction,
    readDevices,
    readVoices,
    readEngines,
    shouldAutoSend,
    shouldRewriteSpeech,
    shouldStopForLock,
    voiceModeTimeoutMinutes,
    beginTurn,
    fetchAnswer,
    reconcileTurn,
    outputTest,
    beep: (owner: unknown) => post<VoiceBeep>("/beep", ownerBody(owner), 8000),
    listen: (owner: unknown, options?: VoiceListenOptions) => {
      const body: Record<string, unknown> = {};
      if (options && options.wakeGate === false) body.wake_gate = false;
      if (options && options.startTimeoutMs !== undefined) body.start_timeout_ms = options.startTimeoutMs;
      if (options && options.overrides && Object.keys(options.overrides).length > 0) body.overrides = options.overrides;
      return post<VoiceHeard>("/listen", Object.assign(body, ownerBody(owner)), LISTEN_TIMEOUT_MS);
    },
    speak: (
      text: string,
      language: string | undefined,
      owner: unknown,
      watchStop = false,
      overrides?: Partial<VoiceConfig>,
    ) => {
      const body: Record<string, unknown> = { text };
      if (language) body.language = language;
      if (watchStop) body.watch_stop = true;
      if (overrides && Object.keys(overrides).length > 0) body.overrides = overrides;
      return post<VoiceSpoken>("/speak", Object.assign(body, ownerBody(owner)), SPEAK_TIMEOUT_MS);
    },
    match: (mode: "option" | "confirm" | "exact", transcript: string, options: VoiceOption[] | null) =>
      post<{ matched?: VoiceOption | null; answer?: string | null }>(
        "/match",
        mode === "confirm" ? { mode, transcript } : { mode, transcript, options },
        15000,
      ),
    claim: (owner: unknown) => post("/claim", ownerBody(owner), 6000),
    hush: (owner: unknown) => post("/hush", ownerBody(owner), 1500),
    release: (owner: unknown) => post("/release", ownerBody(owner), 1500),
  };
}

export type VoiceClient = ReturnType<typeof createVoiceClient>;
