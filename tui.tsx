// opencode-voice TUI plugin.
//
// The toggle key (F9 by default) or /voice toggles the hands-free voice loop on the current session.
// /dictate records one utterance and opens an editable review dialog.
// /voice-mic, /voice-output and /voice-voice choose the daemon devices and voice.
//
// The TUI plugin is a thin shell. A local voice daemon on 127.0.0.1 owns the
// microphone, endpointing, the selected STT and TTS engines and playback.
// This file only bridges commands and session events to that daemon.
import { Plugin } from "@opencode/plugin/tui";
import { createElement, insert, setProp } from "@opentui/solid";
import { createSignal } from "solid-js";
import { spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import { existsSync } from "node:fs";
import { join } from "node:path";
import * as VOICE_CORE from "./gui/voice_core.ts";
import { createVoiceClient, doctorLines } from "./gui/voice_client.ts";
import { createVoiceAdapter } from "./gui/voice_adapter.ts";
import { createDaemonTransport } from "./gui/voice_secure.ts";
import { shorten } from "./gui/voice_text.ts";
import { createPickers, setupValue } from "./tui_pickers.ts";
import { errorMessage, normalizeToggleKey, oneLine, setTracePath, trace, traceInfo, voiceToken } from "./tui_support.ts";

const DEFAULT_PORT = VOICE_CORE.DEFAULT_PORT;

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

// ---- rendering helpers -----------------------------------------------------

function palette(context: Plugin.Context): { base: unknown; muted: unknown } {
  const text: { base?: unknown; muted?: unknown } = context.theme && context.theme.text ? context.theme.text : {};
  return { base: text.base, muted: text.muted || text.base };
}

function element(tag: string, props: object, children: unknown[] = []): HostNode {
  const node = createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value !== undefined) setProp(node, key, value);
  }
  for (const child of children) {
    if (child !== null && child !== undefined && child !== false) insert(node, child);
  }
  return node;
}

const box = (props: object, children: unknown[] = []): HostNode => element("box", props, children);
const text = (props: object, children: unknown[] = []): HostNode => element("text", props, children);

// ---- config ----------------------------------------------------------------

const CLIENT_ID = randomBytes(8).toString("hex");

export default Plugin.define({
  id: "opencode-voice",
  setup(context) {
    const options = context.options && typeof context.options === "object" ? context.options : {};
    setTracePath(options.tracePath);
    const toggleKey = normalizeToggleKey(options.toggleKey);
    const repoDir = typeof options.repoDir === "string" && options.repoDir ? options.repoDir : process.env.OPENCODE_VOICE_HOME || "";
    // Both shells use the plugin option or the same 8765 default. The config
    // file's port applies only when the daemon is launched directly.
    const port = Number(options.port) || DEFAULT_PORT;
    const base = () => `http://127.0.0.1:${port}`;

    // ---- reactive state ------------------------------------------------------
    const [voiceState, setVoiceState] = createSignal("off");
    const [statusDetail, setStatusDetail] = createSignal("");
    const [transcriptPreview, setTranscriptPreview] = createSignal("");
    const [activeSession, setActiveSession] = createSignal("");
    const [devicesLabel, setDevicesLabel] = createSignal("");
    const [audioSetupLabel, setAudioSetupLabel] = createSignal("auto");
    const [tick, setTick] = createSignal(0);
    const requestPaint = () => {
      try {
        const renderer = context.renderer;
        if (renderer && typeof renderer.requestRender === "function") renderer.requestRender();
      } catch (error) {
        trace("paint-fail", errorMessage(error));
      }
    };

    const setUiState = (next: string, detail?: string): void => {
      try {
        setVoiceState(next);
        setStatusDetail(detail || "");
        setTick((n) => n + 1);
      } catch (error) {
        trace("state-fail", errorMessage(error));
      }
      trace("state", `${next} ${detail || ""}`);
      requestPaint();
    };

    const setPreview = (value: string): void => {
      try {
        setTranscriptPreview(value || "");
        setTick((n) => n + 1);
      } catch {
        // ignore
      }
      requestPaint();
    };

    const toast = (
      message: string,
      variant: "info" | "success" | "warning" | "error" = "info",
      title = "Voice",
      duration = 3200,
    ) => {
      try {
        context.ui.toast.show({ title, message: oneLine(message), variant, duration });
      } catch (error) {
        trace("toast-fail", errorMessage(error));
      }
    };

    // ---- status slot: claim first, before any fallible work -----------------
    const buildStatus = (sessionID: string): HostNode => {
      const st = voiceState();
      if (st === "off") return box({}, []);
      const detail = statusDetail();
      if (!sessionID || sessionID !== activeSession()) return box({}, []);
      const label = st === "listening" && detail === "dictating" ? "dictating" : st;
      let line = `Voice: ${label}`;
      if (detail && detail !== "dictating") line += ` | ${detail}`;
      if (st === "speaking" && detail !== "prompt" && audioSetupLabel() !== "headphones") {
        line += ` | ${toggleKey} stops speech`;
      }
      const preview = transcriptPreview();
      if (preview && (st === "thinking" || st === "speaking" || st === "paused" || detail.startsWith("setup"))) {
        line += ` | "${shorten(preview, 70)}"`;
      }
      if (st === "listening" && !detail && devicesLabel()) {
        line += ` | ${devicesLabel()}`;
      }
      const colors = palette(context);
      return box({}, [text({ fg: colors.base }, [shorten(line, 150)])]);
    };

    const unclaim = context.ui.slot({
      append: "session.composer.top",
      render: (input) => {
        const sessionID = input && input.sessionID ? input.sessionID : "";
        const container = box({});
        insert(container, () => {
          try {
            tick();
            return buildStatus(sessionID);
          } catch (error) {
            trace("render-fail", errorMessage(error));
            return box({}, []);
          }
        });
        return container;
      },
    });

    // ---- runtime state -------------------------------------------------------
    let core: ReturnType<typeof VOICE_CORE.createVoiceCore> | null = null;
    let stopped = false;
    let primaryLanguageCode = "";
    // Drafts stay bound to the session that recorded them: sessionID -> text.
    const drafts = new Map<string, string>();

    function currentSessionID(): string {
      try {
        const route = context.ui.router.current();
        if (route && route.type === "session" && route.sessionID) return route.sessionID;
      } catch (error) {
        trace("route-fail", errorMessage(error));
      }
      return "";
    }

    async function ensureSessionForVoice(): Promise<{ id: string }> {
      const existing = currentSessionID();
      if (existing) {
        setActiveSession(existing);
        return { id: existing };
      }
      const info = await context.client.session.create({ title: "Voice" });
      const id = info && info.id ? info.id : "";
      if (!id) throw new Error("session.create returned no session id");
      try {
        context.ui.router.navigate({ type: "session", sessionID: id });
      } catch (error) {
        trace("navigate-fail", errorMessage(error));
        try {
          await context.client.session.remove({ sessionID: id });
        } catch {
          // The navigation error is the actionable failure.
        }
        throw new Error(`could not open new session: ${errorMessage(error)}`);
      }
      trace("session-create", id);
      setActiveSession(id);
      return { id };
    }

    // ---- daemon HTTP ---------------------------------------------------------
    // The transport only. Proofs live in voice_secure.ts; retry, spawn and polling in the shared client.
    const daemonRequest = createDaemonTransport({
      port,
      token: () => voiceToken(),
      send: async (method, path, headers, body, timeoutMs) => {
        const controller = timeoutMs ? new AbortController() : null;
        const timer = controller ? setTimeout(() => controller.abort(), timeoutMs) : null;
        try {
          const res = await fetch(base() + path, { method, headers, body, redirect: "error", signal: controller ? controller.signal : undefined });
          return { status: res.status, proof: res.headers.get("x-voice-proof") || "", text: await res.text() };
        } finally {
          if (timer) clearTimeout(timer);
        }
      },
    });

    function pythonPath(): string {
      if (!repoDir) {
        throw new Error("voice repoDir is not set. Set repoDir in the opencode plugin options (see README).");
      }
      if (process.platform === "win32") {
        // pythonw.exe is the GUI-subsystem build, so the detached daemon opens
        // no console window. Fail rather than silently opening a console.
        const windowless = join(repoDir, ".venv", "Scripts", "pythonw.exe");
        if (!existsSync(windowless)) {
          throw new Error(`voice daemon launcher missing (${windowless}). Run install.ps1.`);
        }
        return windowless;
      }
      return join(repoDir, ".venv", "bin", "python");
    }

    function spawnDaemon(): void {
      const python = pythonPath();
      if (!existsSync(python)) {
        throw new Error(`voice daemon is not installed (${python} is missing). Run install.ps1.`);
      }
      const child = spawn(python, ["-m", "daemon", "--port", String(port)], {
        cwd: repoDir,
        detached: true,
        windowsHide: true,
        stdio: "ignore",
        env: { ...process.env, PYTHONIOENCODING: "utf-8", PYTHONPATH: repoDir },
      });
      child.on("error", (error) => trace("spawn-error", errorMessage(error)));
      child.unref();
      trace("spawn", `${python} pid=${child.pid}`);
    }

    const VOICE_CLIENT = createVoiceClient({
      base: base(),
      request: daemonRequest,
      spawnDaemon: () => spawnDaemon(),
      sleep: (ms: number) => sleep(ms),
      readToken: (refresh: boolean) => {
        return voiceToken(Boolean(refresh));
      },
      // One page of session messages, newest first. A cursor reads the next older page.
      listMessages: async (session: VoiceSession, cursor: string) => {
        const query: { sessionID: string; limit: number; order?: "desc"; cursor?: string } = { sessionID: session.id, limit: 100 };
        if (cursor) query.cursor = cursor;
        else query.order = "desc";
        const response = await context.client.message.list(query);
        const data = response && Array.isArray(response.data) ? response.data : [];
        const next = response && response.cursor && response.cursor.next ? String(response.cursor.next) : "";
        return { data, next };
      },
      toast: (message: string, variant: VoiceVariant, title: string) => toast(message, variant, title),
      trace: (event: string, detail: string) => trace(event, detail),
      isStopped: () => stopped,
      isBusy: () => Boolean(core && core.isBusy()),
      setStatus: (state: string, detail: string) => setUiState(state, detail),
      isSessionWorking: (session: VoiceSession) => context.data.session.status(session.id) === "running",
    });

    const getJson = <T,>(path: string, timeoutMs: number | undefined = undefined): Promise<T> => VOICE_CLIENT.get<T>(path, timeoutMs);
    const ensureDaemonUp = (): Promise<boolean> => VOICE_CLIENT.ensureDaemonUp();
    const ensureDaemon = (options: Parameters<typeof VOICE_CLIENT.ensureDaemon>[0] = undefined): Promise<boolean> => VOICE_CLIENT.ensureDaemon(options);

    async function refreshDevicesLabel(): Promise<void> {
      try {
        const cfg: VoiceConfig = await VOICE_CLIENT.readConfig(2000);
        const configuredLanguages = Array.isArray(cfg.languages) ? cfg.languages : [];
        primaryLanguageCode = typeof configuredLanguages[0] === "string" ? configuredLanguages[0] : "";
        const mic = !cfg.inputDevice || String(cfg.inputDevice).toLowerCase() === "default" ? "default" : shorten(cfg.inputDevice, 24);
        const out = !cfg.outputDevice || String(cfg.outputDevice).toLowerCase() === "default" ? "default" : shorten(cfg.outputDevice, 24);
        try {
          setAudioSetupLabel(setupValue(cfg.audioSetup));
          setDevicesLabel(`mic ${mic} | out ${out}`);
          setTick((n) => n + 1);
          requestPaint();
        } catch {
          // ignore
        }
      } catch {
        // ignore label failures
      }
    }

    // ---- shared voice core adapter ------------------------------------------
    async function reviewTranscript(value: string, title: string = "Voice dictation", description: string = ""): Promise<string | undefined> {
      try {
        return await context.ui.dialog.prompt({
          title,
          description:
            description || "Edit the transcript. Enter sends. Esc keeps the draft for the next /dictate.",
          placeholder: "Transcript",
          value,
        });
      } catch (error) {
        trace("dialog-fail", errorMessage(error));
        return undefined;
      }
    }

    async function generateText(session: VoiceSession, prompt: string, traceTokensOnEmpty = false): Promise<string> {
      const result = await context.client.session.generate({ sessionID: session.id, prompt });
      const answer = result && typeof result.text === "string" ? result.text : "";
      if (!answer.trim() && traceTokensOnEmpty) {
        const tokens = (result && result.tokens) || {};
        trace("speech-rewrite-tokens", `output=${Number(tokens.output) || 0} reasoning=${Number(tokens.reasoning) || 0}`);
      }
      return answer;
    }

    const adapter: VoiceAdapter = {
      clientId: CLIENT_ID,
      ensureSession: () => ensureSessionForVoice(),
      ...createVoiceAdapter(VOICE_CLIENT, generateText),
      isRouteCurrent: async (session) => currentSessionID() === (session && session.id ? session.id : ""),
      ensureDaemon: async () => {
        const ok = await ensureDaemon();
        if (ok) refreshDevicesLabel();
        return ok;
      },
      primaryLanguage: () => primaryLanguageCode,
      replyPermission: async (session, data, decision) => {
        await context.client.permission.reply({
          sessionID: session.id,
          requestID: data.id!,
          decision,
        });
      },
      replyForm: async (session, form, fieldKey, value) => {
        const answer: Record<string, VoiceValue> = {};
        answer[fieldKey] = value;
        await context.client.session.form.reply({ sessionID: session.id, formID: form.id!, answer });
      },
      sendPrompt: async (session, text) => {
        const accepted = await context.client.session.prompt({ sessionID: session.id, text });
        return { promptId: accepted && accepted.id ? accepted.id : "" };
      },
      isSessionBusy: async (session) => {
        if (context.data.session.status(session.id) === "running") return true;
        const pending = context.data.session.pending.list(session.id);
        return Array.isArray(pending) && pending.length > 0;
      },
      pendingPrompts: async (session) => {
        const events: unknown[] = [];
        try {
          const permissions = await context.client.permission.list({ sessionID: session.id });
          for (const item of Array.isArray(permissions) ? permissions : []) {
            events.push({ type: "permission.asked", data: item });
          }
        } catch (error) {
          trace("pending-permissions-fail", errorMessage(error));
        }
        try {
          const forms = await context.client.session.form.list({ sessionID: session.id });
          for (const item of Array.isArray(forms) ? forms : []) {
            events.push({ type: "form.created", data: { form: item } });
          }
        } catch (error) {
          trace("pending-forms-fail", errorMessage(error));
        }
        return events;
      },
      isPermissionPending: async (session, data) => {
        // context.data.permission is the list the TUI prompt reads. In autoaccept mode
        // the TUI answers a request at once and removes it, so a request still listed
        // after the core's grace period is one the TUI shows.
        if (!data.id || currentSessionID() !== session.id) return false;
        const pending = context.data.session.permission.list(session.id);
        return Array.isArray(pending) && pending.some((item) => item.id === data.id);
      },
      reviewTranscript: async (text) => {
        const edited = await reviewTranscript(text);
        if (typeof edited === "string" && edited.trim()) return { action: "send", text: edited.trim() };
        return { action: "stop" };
      },
      keepDraft: async (session, text) => {
        const earlier = drafts.get(session.id);
        drafts.set(session.id, earlier ? `${earlier}\n${text}` : text);
        trace("draft-kept", `chars=${text.length}`);
        toast("Draft kept (not sent). Run /dictate to reopen it.", "info", "Voice dictation");
      },
      readPendingDraft: async (session) => drafts.get(session.id),
      clearPendingDraft: async (session) => {
        drafts.delete(session.id);
      },
      reviewDictation: async (text) => {
        const edited = await reviewTranscript(text);
        if (typeof edited === "string" && edited.trim()) return { action: "send", text: edited.trim() };
        return { action: "stop" };
      },
      sendDictation: async (session, text) => {
        await context.client.session.prompt({ sessionID: session.id, text });
        trace("dictate-sent", `chars=${text.length}`);
      },
      toast: (message, variant, title) => toast(message, variant as VoiceVariant, title),
      trace: (event, detail) => trace(event, detail),
      onState: (state, detail) => setUiState(state, detail),
      onPreview: (value) => setPreview(value),
    };

    core = VOICE_CORE.createVoiceCore(adapter, {
      turnPollMs: 1000,
      transientDelayMs: 1200,
      maxTransientFailures: 3,
    });

    // ---- session events ------------------------------------------------------
    const unsubscribers: Array<() => void> = [];
    const eventTypes = [
      ["session.idle", (event: unknown) => core!.handleEvent(event)],
      ["session.execution.succeeded", (event: unknown) => core!.handleEvent(event)],
      ["session.execution.failed", (event: unknown) => core!.handleEvent(event)],
      ["session.execution.interrupted", (event: unknown) => core!.handleEvent(event)],
      ["permission.asked", (event: unknown) => core!.handleEvent(event)],
      ["form.created", (event: unknown) => core!.handleEvent(event)],
    ] as const;
    for (const [type, handler] of eventTypes) {
      try {
        const off = context.data.on(type, handler);
        if (typeof off === "function") unsubscribers.push(off);
        else trace("event-warn", `${type}: no unsubscribe handle`);
      } catch (error) {
        trace("event-fail", `${type}: ${errorMessage(error)}`);
      }
    }

    // ---- pickers --------------------------------------------------------------
    const pickers = createPickers({
      VOICE_CLIENT,
      ensureDaemonUp,
      ensureDaemon,
      select: (options) => context.ui.dialog.select<string>(options),
      prompt: (options) => context.ui.dialog.prompt(options),
      toast: (message, variant, title) => toast(message, variant, title),
      trace: (event, detail) => trace(event, detail),
      errorMessage,
      refreshDevicesLabel: () => refreshDevicesLabel(),
      setAudioSetupLabel: (value) => setAudioSetupLabel(value),
    });
    const { selectDevice, selectVoice, selectSpeed, selectAudioSetup, selectWakeWord } = pickers;

    async function testVoiceOutput(): Promise<void> {
      const ok = await ensureDaemon({ showStatus: false, cancelable: false });
      if (!ok) return;
      await VOICE_CLIENT.outputTest(CLIENT_ID);
    }

    async function voiceDoctor(): Promise<void> {
      // Only wait for the daemon to answer. A model that failed to load is
      // exactly what the doctor should show.
      const up = await ensureDaemonUp();
      if (!up) return;
      try {
        const health = await getJson<VoiceHealth>("/health", 5000);
        const cfg = await VOICE_CLIENT.readConfig(2000);
        let voices: VoiceCatalogue | null = null;
        let engines: EngineCatalogue | null = null;
        try {
          engines = await VOICE_CLIENT.readEngines(3000);
        } catch {
          engines = null;
        }
        try {
          if (health.tts_ready) voices = await VOICE_CLIENT.readVoices(3000);
        } catch {
          voices = null;
        }
        const lines = doctorLines(health, cfg, traceInfo(), voices, engines);
        const owner = health.active_owner
          ? `${health.owner_state} ${health.active_owner.clientId}#${health.active_owner.generation}`
          : "none";
        trace("doctor", `protocol=${health.protocol || ""} owner=${owner}`);
        await context.ui.dialog.alert({ title: "Voice doctor", message: lines.join("\n") });
      } catch (error) {
        toast(`Voice doctor failed: ${shorten(errorMessage(error), 140)}`, "error");
      }
    }

    // ---- commands -------------------------------------------------------------
    const commands = [
      {
        id: "voice.toggle",
        title: "Voice: Toggle voice mode",
        description: "Start or stop the hands-free voice loop on the current session",
        group: "Voice",
        bind: toggleKey,
        palette: true,
        slash: { name: "voice" },
        run: () => {
          core!.toggleVoice().catch((error) => trace("toggle-cmd-fail", errorMessage(error)));
        },
      },
      {
        id: "voice.dictate",
        title: "Voice: Dictate a prompt",
        description: "Record one utterance and review the transcript before sending",
        group: "Voice",
        bind: false,
        palette: true,
        slash: { name: "dictate" },
        run: () => {
          if (core!.isVoiceActive()) {
            toast("Exit voice mode before dictating.");
            return;
          }
          core!.startDictation().catch((error) => {
            trace("dictate-cmd-fail", errorMessage(error));
            toast(`Dictation error: ${shorten(errorMessage(error), 140)}`, "error");
          });
        },
      },
      {
        id: "voice.mic",
        title: "Voice: Select microphone",
        description: "Choose the input device for voice mode",
        group: "Voice",
        bind: false,
        palette: true,
        slash: { name: "voice-mic" },
        run: () => {
          selectDevice("input").catch((error) => trace("mic-cmd-fail", errorMessage(error)));
        },
      },
      {
        id: "voice.output",
        title: "Voice: Select output device",
        description: "Choose the speaker or headset for spoken replies",
        group: "Voice",
        bind: false,
        palette: true,
        slash: { name: "voice-output" },
        run: () => {
          selectDevice("output").catch((error) => trace("output-cmd-fail", errorMessage(error)));
        },
      },
      {
        id: "voice.voice",
        title: "Voice: Select voice",
        description: "Choose the voice for spoken replies",
        group: "Voice",
        bind: false,
        palette: true,
        slash: { name: "voice-voice" },
        run: () => {
          selectVoice().catch((error) => trace("voice-cmd-fail", errorMessage(error)));
        },
      },
      {
        id: "voice.speed",
        title: "Voice: Select speech speed",
        description: "Choose how fast spoken replies play. Pitch stays the same",
        group: "Voice",
        bind: false,
        palette: true,
        slash: { name: "voice-speed" },
        run: () => {
          selectSpeed().catch((error) => trace("speed-cmd-fail", errorMessage(error)));
        },
      },
      {
        id: "voice.audio",
        title: "Voice: Audio setup",
        description: "Choose headphones or speakers for how the microphone is handled during an answer",
        group: "Voice",
        bind: false,
        palette: true,
        slash: { name: "voice-audio" },
        run: () => {
          selectAudioSetup().catch((error) => trace("setup-cmd-fail", errorMessage(error)));
        },
      },
      {
        id: "voice.setup",
        title: "Voice: Guided setup",
        description: "Walk through voice preferences by voice in French or English",
        group: "Voice",
        bind: false,
        palette: true,
        slash: { name: "voice-setup" },
        run: () => {
          core!
            .startSetup()
            .then(() => refreshDevicesLabel())
            .catch((error) => trace("guided-setup-cmd-fail", errorMessage(error)));
        },
      },
      {
        id: "voice.wake",
        title: "Voice: Wake word",
        description: "Turn the wake phrase on or off and choose the selected voice name or a custom phrase",
        group: "Voice",
        bind: false,
        palette: true,
        slash: { name: "voice-wake" },
        run: () => {
          selectWakeWord().catch((error) => trace("wake-cmd-fail", errorMessage(error)));
        },
      },
      {
        id: "voice.test-output",
        title: "Voice: Test audio output",
        description: "Play a short sample on the configured output and report the device used",
        group: "Voice",
        bind: false,
        palette: true,
        slash: { name: "voice-test-output" },
        run: () => {
          testVoiceOutput().catch((error) => trace("output-test-fail", errorMessage(error)));
        },
      },
      {
        id: "voice.doctor",
        title: "Voice: Doctor",
        description: "Show the active serving path, owner, devices, errors, and log sizes",
        group: "Voice",
        bind: false,
        palette: true,
        slash: { name: "voice-doctor" },
        run: () => {
          voiceDoctor().catch((error) => trace("doctor-cmd-fail", errorMessage(error)));
        },
      },
    ] as const;
    try {
      context.keymap.layer(() => ({ mode: "global", commands }));
    } catch (error) {
      trace("keymap-fail", errorMessage(error));
    }

    trace("loaded", `port=${port} repo=${repoDir} toggle=${toggleKey} trace=${traceInfo().path}`);

    return () => {
      stopped = true;
      try {
        core!.dispose();
      } catch (error) {
        trace("dispose-fail", errorMessage(error));
      }
      for (const off of unsubscribers) {
        try {
          off();
        } catch {
          // already detached
        }
      }
      try {
        unclaim();
      } catch (error) {
        trace("unclaim-fail", errorMessage(error));
      }
      trace("unloaded", "");
    };
  },
});
