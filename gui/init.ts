// opencode-voice Desktop GUI plugin (window half).
//
// The shared local voice daemon owns the microphone, endpointing, the selected
// STT and TTS engines and playback. This plugin is the Desktop shell: a Voice
// pill above the composer, the same mod+shift+space toggle, voice mode and a
// Settings page with microphone, output, voice and auto-send controls.
import plugin from "@opencode/plugin";
import ui from "@opencode/ui";
import * as VOICE_CORE from "./voice_core.ts";
import { createSettingsPage } from "./settings_page.ts";
import { createVoiceClient } from "./voice_client.ts";
import { createVoiceAdapter } from "./voice_adapter.ts";
import { createDaemonTransport } from "./voice_secure.ts";
import { oneLine } from "./voice_text.ts";

export default plugin.defineWindow((ctx) => {
    const Server = ctx.GetService("Server");
    const Sessions = ctx.GetService("Sessions");
    const Toast = ctx.GetService("Toast");
    const Http = ctx.GetService("Http");
    const Process = ctx.GetService("Process");
    const Composer = ctx.GetService("Composer");
    const Layout = ctx.GetService("Layout");
    const Tabs = ctx.GetService("Tabs");
    const Console = ctx.GetService("Console");

    const options = ctx.options && typeof ctx.options === "object" ? ctx.options : {};
    const root = String(options.repoDir || "").replace(/\//g, "\\").replace(/[\\]+$/, "");
    const port = Number(options.port) || VOICE_CORE.DEFAULT_PORT;
    const base = `http://127.0.0.1:${port}`;
    const changed = ctx.CreateSignal();

    // Cached state. Render callbacks read only these values and changed.Version().
    const state = {
        active: false,
        dictating: false,
        state: "off",
        detail: "",
        preview: "",
        sessionId: "",
        serverId: "",
        audioSetup: "auto",
    };
    let core: ReturnType<typeof VOICE_CORE.createVoiceCore> | null = null;
    let disposed = false;
    const clientId = "desktop-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 10);

    let cachedVoiceToken = "";
    let tokenPromise: Promise<string> | null = null;
    let primaryLanguageCode = "";
    // Unsent transcripts stay bound to their session: sessionID -> text.
    const drafts = new Map<string, string>();

    function refresh(): void {
        changed.Fire();
    }

    function updateAudioSetup(value: unknown): void {
        const next = value === "headphones" || value === "speakers" ? value : "auto";
        if (state.audioSetup === next) return;
        state.audioSetup = next;
        refresh();
    }

    async function refreshAudioSetup(): Promise<void> {
        try {
            const config = await VOICE_CLIENT.readConfig(2000);
            updateAudioSetup(config.audioSetup);
            const configuredLanguages = Array.isArray(config.languages) ? config.languages : [];
            primaryLanguageCode = typeof configuredLanguages[0] === "string" ? configuredLanguages[0] : "";
        } catch {
            // Keep the last known value.
        }
    }

    function setState(next: string, detail?: string): void {
        state.state = next;
        state.detail = detail || "";
        refresh();
        Console.Log("voice: state " + next + (detail ? " (" + detail + ")" : ""));
    }

    function toastError(title: string, detail: unknown): void {
        Toast.Error(title, String(detail === undefined || detail === null ? "" : detail).slice(0, 200));
    }

    function pythonPath(): string {
        if (!root) throw new Error("opencode-voice: set the plugin option repoDir to the opencode-voice folder (see README).");
        // pythonw.exe is the GUI-subsystem build, so the detached daemon opens no console window.
        return root + "\\.venv\\Scripts\\pythonw.exe";
    }

    // ---- daemon HTTP ---------------------------------------------------------
    async function ensureVoiceToken(refreshToken: boolean): Promise<string> {
        if (refreshToken) cachedVoiceToken = "";
        if (cachedVoiceToken) return cachedVoiceToken;
        if (tokenPromise) return await tokenPromise;
        tokenPromise = (async () => {
            const result = await Process.RunAsync({
                program: pythonPath(),
                args: ["-m", "daemon.auth"],
                cwd: root,
                env: { PYTHONIOENCODING: "utf-8", PYTHONPATH: root },
                timeout: 10,
            });
            if (!result.ok) {
                throw new Error(String(result.stderr || result.error || "client token helper failed").slice(0, 240));
            }
            const token = String(result.stdout || "").trim();
            if (token.length < 32 || /\s/.test(token)) throw new Error("client token helper returned an invalid token");
            cachedVoiceToken = token;
            return token;
        })();
        try {
            return await tokenPromise;
        } finally {
            tokenPromise = null;
        }
    }

    // The transport only. Proofs live in voice_secure.ts. Timeouts are seconds in Http.FetchAsync.
    const daemonRequest = createDaemonTransport({
        port: port,
        token: () => ensureVoiceToken(false),
        send: async (method, path, headers, body, timeoutMs) => {
            const res = await Http.FetchAsync({
                url: base + path,
                method: method,
                timeout: Math.max(1, Math.ceil((timeoutMs || 30000) / 1000)),
                headers: headers,
                body: body,
            });
            if (!res.status) throw new Error(res.error || "the voice daemon did not answer");
            return { status: res.status, proof: String((res.headers && res.headers["x-voice-proof"]) || ""), text: res.text || "" };
        },
    });

    function spawnDaemonSync(): void {
        Process.Spawn({
            program: pythonPath(),
            args: ["-m", "daemon", "--port", String(port)],
            cwd: root,
            env: { PYTHONIOENCODING: "utf-8", PYTHONPATH: root },
            detached: true,
        });
    }

    function notify(message: string, variant?: string, title?: string): void {
        if (disposed) return;
        if (variant === "error") Toast.Error(title || "Voice", String(message).slice(0, 200));
        else if (variant === "success") Toast.Success(String(message).slice(0, 200));
        else Toast.Info(title || "Voice", String(message).slice(0, 200));
    }

    function sessionBusy(session: VoiceSession): boolean {
        const current = Sessions.Get(session.id, session.serverId);
        if (!current) return true;
        if (current.busy) return true;
        const status = String(current.status || "");
        return status === "busy" || status === "waiting-permission" || status === "waiting-question";
    }

    const VOICE_CLIENT = createVoiceClient({
        base: base,
        request: daemonRequest,
        spawnDaemon: () => spawnDaemonSync(),
        sleep: (ms: number) => task.wait(ms / 1000),
        readToken: (refresh: boolean) => ensureVoiceToken(Boolean(refresh)),
        // One page of session messages, newest first. A cursor reads the next older page.
        listMessages: async (session: VoiceSession, cursor: string) => {
            const query = cursor ? `cursor=${encode(cursor)}` : "order=desc";
            const path = `/api/session/${encode(session.id)}/message?limit=100&${query}`;
            const res = await sessionRequest(session, "GET", path);
            if (!res.ok) throw new Error("message list failed");
            const data = res.json && Array.isArray(res.json.data) ? res.json.data : [];
            const next = res.json && res.json.cursor && res.json.cursor.next ? String(res.json.cursor.next) : "";
            return { data, next };
        },
        toast: (message: string, variant: VoiceVariant, title: string) => notify(message, variant, title),
        trace: (event: string, detail: string) => {
            if (!disposed) Console.Log("voice: " + event + (detail ? " " + String(detail).slice(0, 240) : ""));
        },
        isStopped: () => disposed,
        isBusy: () => state.active || state.dictating || Boolean(core && core.isBusy()),
        setStatus: (next: string, detail: string) => setState(next, detail),
        isSessionWorking: (session: VoiceSession) => sessionBusy(session),
    });

    // ---- sessions and server helpers ----------------------------------------
    function encode(value: unknown): string {
        return Server.EncodeUri(String(value));
    }

    async function ensureSession(sessionId: string = ""): Promise<VoiceSession> {
        const routed = Sessions.Routed();
        if (sessionId && (!routed || routed.id !== sessionId)) {
            throw new Error("Open that session first, then start voice mode.");
        }
        if (routed) return routed;
        let directory = "";
        try {
            if (Composer && typeof Composer.Directory === "function") directory = Composer.Directory() || "";
        } catch (error) {
            directory = "";
        }
        const body: { title: string; location?: { directory: string } } = { title: "Voice" };
        if (directory) body.location = { directory: directory };
        const res = await Server.RequestAsync("POST", "/api/session", body);
        if (!res.ok) throw new Error("Could not create a session");
        const info = res.json && res.json.data ? res.json.data : res.json;
        if (!info || !info.id) throw new Error("Session creation returned no id");
        try {
            Tabs.Open({ sessionId: info.id, focus: true });
        } catch (error) {
            Console.Warn("voice: tab open failed", String(error));
            try {
                await Server.RequestAsync("DELETE", `/api/session/${encode(info.id)}`);
            } catch {
                // The navigation error is the actionable failure.
            }
            throw new Error("Could not open the new session tab: " + String(error));
        }
        let serverId = "local";
        let created: Session | null = null;
        try {
            created = Sessions.Get(info.id);
            if (created && created.serverId) serverId = created.serverId;
        } catch (error) {
            // keep local default
        }
        return created || { id: info.id, serverId: serverId, directory: directory };
    }

    async function sessionRequest(session: VoiceSession, method: HttpMethod, path: string, body: unknown = undefined): Promise<ServerResponse> {
        const optionsForServer = { server: session.serverId, directory: session.directory, timeout: 60 };
        return await Server.RequestAsync(method, path, body, optionsForServer);
    }

    // ---- shared voice core adapter ------------------------------------------
    function routeMatches(session: VoiceSession): boolean {
        const routed = Sessions.Routed();
        if (!routed || !session || routed.id !== session.id) return false;
        return !session.serverId || routed.serverId === session.serverId;
    }

    async function generateText(session: VoiceSession, prompt: string, traceTokensOnEmpty = false): Promise<string> {
        const path = `/api/session/${encode(session.id)}/generate`;
        const res = await sessionRequest(session, "POST", path, { prompt });
        if (!res.ok) throw new Error("generate failed");
        const data = res.json && res.json.data ? res.json.data : res.json;
        const answer = data && typeof data.text === "string" ? data.text : "";
        if (!answer.trim() && traceTokensOnEmpty && !disposed) {
            const tokens = (data && data.tokens) || {};
            Console.Log(
                "voice: speech-rewrite-tokens output=" + (Number(tokens.output) || 0) + " reasoning=" + (Number(tokens.reasoning) || 0),
            );
        }
        return answer;
    }

    const adapter: VoiceAdapter = {
        clientId: clientId,
        ensureSession: async (sessionId) => {
            if (disposed) throw new Error("Voice window is closing");
            const session = await ensureSession(sessionId);
            state.sessionId = session.id;
            state.serverId = session.serverId || "";
            refresh();
            return session;
        },
        ...createVoiceAdapter(VOICE_CLIENT, generateText),
        isRouteCurrent: async (session) => routeMatches(session),
        ensureDaemon: async () => {
            const ok = await VOICE_CLIENT.ensureDaemon();
            if (ok) await refreshAudioSetup();
            return ok;
        },
        primaryLanguage: () => primaryLanguageCode,
        replyPermission: async (session, data, decision) => {
            const path = `/api/session/${encode(session.id)}/permission/${encode(data.id)}/reply`;
            const res = await sessionRequest(session, "POST", path, { decision: decision });
            if (!res.ok) throw new Error("permission reply failed");
        },
        replyForm: async (session, form, fieldKey, value) => {
            const answer: Record<string, VoiceValue> = {};
            answer[fieldKey] = value;
            const path = `/api/session/${encode(session.id)}/form/${encode(form.id)}/reply`;
            const res = await sessionRequest(session, "POST", path, { answer: answer });
            if (!res.ok) throw new Error("form reply failed");
        },
        sendPrompt: async (session, text) => {
            const res = await sessionRequest(session, "POST", `/api/session/${encode(session.id)}/prompt`, { text: text });
            if (!res.ok) throw new Error("prompt request failed");
            const info = res.json && res.json.data ? res.json.data : res.json;
            return { promptId: info && info.id ? String(info.id) : "" };
        },
        isSessionBusy: async (session) => sessionBusy(session),
        pendingPrompts: async (session) => {
            const events: unknown[] = [];
            try {
                const res = await sessionRequest(session, "GET", `/api/session/${encode(session.id)}/permission`);
                if (res.ok && res.json && Array.isArray(res.json.data)) {
                    for (const item of res.json.data) events.push({ type: "permission.asked", data: item });
                }
            } catch (error) {
                if (!disposed) Console.Warn("voice: pending permissions failed", String(error));
            }
            try {
                const res = await sessionRequest(session, "GET", `/api/session/${encode(session.id)}/form`);
                if (res.ok && res.json && Array.isArray(res.json.data)) {
                    for (const item of res.json.data) events.push({ type: "form.created", data: { form: item } });
                }
            } catch (error) {
                if (!disposed) Console.Warn("voice: pending forms failed", String(error));
            }
            return events;
        },
        isPermissionPending: async (session, data) => {
            // The Desktop lists a request here while its prompt waits for the user.
            if (!data.id || !routeMatches(session)) return false;
            const res = await sessionRequest(session, "GET", `/api/session/${encode(session.id)}/permission`);
            const list: unknown[] = res.ok && res.json && Array.isArray(res.json.data) ? res.json.data : [];
            return list.some((item) => Boolean(item && typeof item === "object" && (item as { id?: unknown }).id === data.id));
        },
        reviewTranscript: async (text, session) => {
            if (!routeMatches(session)) throw new Error("The active session changed.");
            if (!Composer || !Composer.Active || !Composer.Active()) throw new Error("No active composer to insert into.");
            Composer.InsertText(text + " ");
            Composer.Focus();
            Toast.Info("Voice", "Inserted into the composer for review.");
            return { action: "inserted" };
        },
        keepDraft: async (session, text) => {
            const earlier = drafts.get(session.id);
            drafts.set(session.id, earlier ? earlier + "\n" + text : text);
            Toast.Info("Voice", "Transcript kept (not sent). Run /dictate to insert it.");
        },
        readPendingDraft: async (session) => drafts.get(session.id),
        clearPendingDraft: async (session) => {
            drafts.delete(session.id);
        },
        reviewDictation: async (text, session) => {
            if (!routeMatches(session)) throw new Error("The active session changed.");
            if (!Composer || !Composer.Active || !Composer.Active()) throw new Error("No active composer to insert into.");
            Composer.InsertText(text + " ");
            Composer.Focus();
            Toast.Success("Voice dictation: transcript inserted into the composer for review.");
            return { action: "inserted" };
        },
        sendDictation: async () => {
            throw new Error("Desktop inserts dictation into the composer for review.");
        },
        toast: (message, variant, title) => notify(message, variant, title),
        trace: (event, detail) => {
            if (!disposed) Console.Log("voice: " + oneLine(event) + (detail ? " " + oneLine(detail, 240) : ""));
        },
        onState: (next, detail) => {
            if (disposed) return;
            state.state = next;
            state.detail = detail || "";
            state.active = core ? core.isVoiceActive() || core.isSettingUp() : false;
            state.dictating = core ? core.isDictating() : false;
            if (!state.active && !state.dictating) {
                state.sessionId = "";
                state.serverId = "";
            }
            refresh();
            if (!disposed) Console.Log("voice: state " + next + (detail ? " (" + detail + ")" : ""));
        },
        onPreview: (value) => {
            if (disposed) return;
            state.preview = value || "";
            refresh();
        },
    };

    core = VOICE_CORE.createVoiceCore(adapter, {
        turnPollMs: 1000,
        transientDelayMs: 1200,
        maxTransientFailures: 3,
    });

    for (const type of [
        "session.idle",
        "session.execution.succeeded",
        "session.execution.failed",
        "session.execution.interrupted",
        "permission.asked",
        "form.created",
    ]) {
        // A plugin served by a remote OpenCode server may subscribe only to
        // that active server. The voice session belongs to the same server.
        Server.OnEvent(type).Connect((event) => {
            core!.handleEvent({ type: type, data: event && event.data ? event.data : null });
        });
    }

    function toggleVoice(sessionId: string): void {
        if (disposed) return;
        if (state.dictating) {
            core!.cancelDictation();
            return;
        }
        if (state.active && sessionId && state.sessionId && sessionId !== state.sessionId) {
            core!.stop("switch");
            task.spawn(() => core!.startVoice(sessionId));
            return;
        }
        task.spawn(() => core!.toggleVoice(sessionId));
    }

    async function dictate(): Promise<void> {
        if (disposed) return;
        if (state.active) {
            Toast.Info("Voice", "Exit voice mode before dictating.");
            return;
        }
        await core!.startDictation();
    }

    async function testVoiceOutput(): Promise<void> {
        if (disposed) return;
        if (!(await VOICE_CLIENT.ensureDaemon({ showStatus: true, cancelable: false }))) return;
        if (disposed) return;
        await VOICE_CLIENT.outputTest(clientId, () => disposed);
    }

    function startGuidedSetup(): void {
        if (disposed) return;
        task.spawn(async () => {
            await core!.startSetup();
            if (!disposed) await loadSettingsData();
        });
    }

    const { settings, loadSettingsData, renderSettings } = createSettingsPage({
        ui,
        Toast,
        VOICE_CLIENT,
        changed,
        isDisposed: () => disposed,
        refresh,
        testVoiceOutput,
        startGuidedSetup,
        toastError,
        onConfig: (config) => updateAudioSetup(config ? config.audioSetup : undefined),
    });

    // ---- UI contributions ----------------------------------------------------
    ctx.AddComposerPill({
        id: "voice",
        order: 10,
        show: (props) => {
            changed.Version();
            const activeHere = (state.active || state.dictating) && state.sessionId === props.sessionId;
            if (!activeHere) {
                return { label: "Voice", icon: "outline-wave-audio", title: "Voice: start hands-free voice mode (mod+shift+space)" };
            }
            const speakingAnswer = state.state === "speaking" && state.detail !== "prompt";
            const speakersSpeaking = state.audioSetup !== "headphones" && speakingAnswer;
            const label = state.dictating
                ? "Voice: dictating"
                : speakersSpeaking
                  ? "Voice: speaking (mod+shift+space stops)"
                  : "Voice: " +
                    state.state +
                    (state.detail && state.state === "listening" ? " (" + state.detail + ")" : "");
            let tone: "accent" | "success" | "warning" | "danger" = "accent";
            if (state.state === "paused") tone = "warning";
            if (state.state === "error") tone = "danger";
            return {
                label: label,
                icon: "outline-wave-audio",
                tone: tone,
                title: speakersSpeaking
                    ? "Voice: click the pill or press mod+shift+space to stop this answer"
                    : "Voice: stop voice mode or stop speaking (mod+shift+space)",
            };
        },
        run: (props) => {
            task.spawn(() => toggleVoice(props.sessionId));
        },
    });

    ctx.AddCommand({
        id: "voice-toggle",
        title: "Voice: Toggle voice mode",
        description: "Start or stop the hands-free voice loop on the current session",
        keywords: "voice microphone talk speak speech hands-free",
        group: "Voice",
        order: 10,
        section: "prompt",
        bind: "mod+shift+space",
        editable: true,
        slash: { name: "voice" },
        run: () => {
            const routed = Sessions.Routed();
            task.spawn(() => toggleVoice(routed ? routed.id : ""));
            return null;
        },
    });

    ctx.AddCommand({
        id: "voice-dictate",
        title: "Voice: Dictate a prompt",
        description: "Record one utterance and insert the transcript into the composer for review",
        keywords: "voice dictation microphone speech insert",
        group: "Voice",
        order: 11,
        slash: { name: "dictate" },
        run: () => {
            task.spawn(() => dictate());
            return null;
        },
    });

    ctx.AddCommand({
        id: "voice-setup",
        title: "Voice: Guided setup",
        description: "Walk through voice preferences by voice in French or English",
        keywords: "voice setup guided configuration wizard language",
        group: "Voice",
        order: 15,
        slash: { name: "voice-setup" },
        run: () => {
            startGuidedSetup();
            return null;
        },
    });

    ctx.AddCommand({
        id: "voice-test-output",
        title: "Voice: Test audio output",
        description: "Play a short sample on the configured output and report the device used",
        keywords: "voice sound speaker headset test audio output",
        group: "Voice",
        order: 13,
        slash: { name: "voice-test-output" },
        run: () => {
            if (!disposed) task.spawn(() => testVoiceOutput());
            return null;
        },
    });

    ctx.AddCommand({
        id: "voice-doctor",
        title: "Voice: Doctor",
        description: "Show the active serving path, owner, devices, errors, and log sizes",
        keywords: "voice doctor diagnostics health microphone output errors logs",
        group: "Voice",
        order: 14,
        slash: { name: "voice-doctor" },
        run: () => {
            task.spawn(async () => {
                if (!disposed && !settings.loading) await loadSettingsData();
                if (!disposed) Layout.OpenSettings("voice");
            });
            return null;
        },
    });

    ctx.AddCommand({
        id: "voice-settings",
        title: "Voice: Settings",
        description: "Open Settings > Voice for microphone, output, voice, speech rewrite and auto-send",
        keywords: "voice settings microphone output",
        group: "Voice",
        order: 12,
        slash: { name: "voice-settings" },
        run: () => {
            task.spawn(async () => {
                if (!settings.loaded && !settings.loading && !settings.attempted) await loadSettingsData();
                if (!disposed) Layout.OpenSettings("voice");
            });
            return null;
        },
    });

    ctx.AddSettingsPage({
        id: "voice",
        icon: "outline-wave-audio",
        title: "Voice",
        description: "Local microphone, audio output, speech voice, speech rewrite and auto-send for opencode voice mode",
        entries: [
            { id: "voice-mic", title: "Microphone", description: "Input device for voice mode", keywords: "voice microphone input device" },
            { id: "voice-output", title: "Audio output", description: "Speaker or headset for spoken replies", keywords: "voice output speaker headset device" },
            { id: "voice-audio-setup", title: "Audio setup", description: "Automatic, headphones or speakers. Automatic detects the Windows output device; speakers mode waits after playback, drops the daemon's own voice and hears stop commands through Windows echo cancellation when available", keywords: "voice audio setup auto headphones speakers echo feedback stop" },
            { id: "voice-wake-word", title: "Wake word", description: "Wait for the wake phrase before listening for a command", keywords: "voice wake word phrase activation" },
            { id: "voice-fr", title: "French voice", description: "French voice for French replies", keywords: "voice french francais tts speech synthesis" },
            { id: "voice-en", title: "English voice", description: "English voice for English replies", keywords: "voice english anglais tts speech synthesis" },
            { id: "voice-speech-rewrite", title: "Rewrite answers for speech", description: "Ask the session model for a spoken version with paths and code explained", keywords: "voice rewrite speech summary model paths code" },
            { id: "voice-speed", title: "Speech speed", description: "Playback speed of spoken replies", keywords: "voice speed rate fast slow speech tempo" },
            { id: "voice-auto-send", title: "Send voice prompts automatically", description: "Auto-send or insert for review", keywords: "voice auto send review composer" },
            { id: "voice-end-of-turn-pause", title: "End-of-turn pause", description: "Pause after speech before the turn ends", keywords: "voice pause silence wait turn end dictation" },
            { id: "voice-stop-on-lock", title: "Stop voice mode when Windows locks", description: "Stop voice mode when the Windows session locks", keywords: "voice lock windows session stop security" },
            { id: "voice-beep-on-start", title: "Play a short beep when voice mode starts", description: "Check the audio output before listening", keywords: "voice beep tone sound start output" },
            { id: "voice-mode-timeout", title: "Voice mode timeout", description: "Stop voice mode after a time without speech", keywords: "voice timeout inactivity idle minutes stop" },
            { id: "voice-test-output", title: "Test audio output", description: "Play a short sample on the configured output", keywords: "voice audio output test speaker headset" },
        ],
        render: (view) => renderSettings(view),
    });

    ctx.Disposing.Connect(() => {
        disposed = true;
        state.active = false;
        state.dictating = false;
        try {
            core!.dispose();
        } catch (error) {
            Console.Warn("voice: dispose failed", String(error));
        }
    });

    Console.Log("voice: desktop window ready");
});
