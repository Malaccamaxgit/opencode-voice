// Settings > Voice: devices, voices, speed, end-of-turn pause, auto-send, lock stop, start beep, timeout and diagnostics.
// The window plugin passes in the host services. This file imports no host module.
import { doctorLines, speedChoiceValue, speedOptions, type VoiceClient } from "./voice_client.ts";

interface SettingsState {
    config: VoiceConfig | null;
    devices: VoiceDevices | null;
    voices: VoiceCatalogue | null;
    engines: EngineCatalogue | null;
    health: VoiceHealth | null;
    loading: boolean;
    loaded: boolean;
    attempted: boolean;
    error: string;
}

/** The host services and window functions the page uses. */
interface SettingsHost {
    ui: UiLibrary;
    Toast: ToastService;
    VOICE_CLIENT: VoiceClient;
    changed: { Version(): number };
    isDisposed(): boolean;
    refresh(): void;
    testVoiceOutput(): Promise<void>;
    startGuidedSetup(): void;
    toastError(title: string, detail: unknown): void;
    onConfig?(config: VoiceConfig): void;
}

type Choice = { value: string; label: string };

function createSaveQueue(): <T>(work: () => Promise<T>) => Promise<T> {
    let tail: Promise<unknown> = Promise.resolve();
    return <T>(work: () => Promise<T>): Promise<T> => {
        const run = tail.then(work);
        tail = run.catch(() => undefined);
        return run;
    };
}

async function persistSetting(
    client: Pick<VoiceClient, "saveConfig" | "readConfig">,
    key: string,
    value: string | number | boolean,
): Promise<VoiceConfig> {
    const saved = await client.saveConfig({ [key]: value }, 15000);
    try {
        const current = await client.readConfig(15000);
        if (current && Object.keys(current).length > 0) return current;
    } catch {
        // The saved response is still the best confirmed value.
    }
    return saved;
}

async function persistStartupSetting(
    client: Pick<VoiceClient, "saveStartupConfig" | "readConfig">,
    key: string,
    value: string | number | boolean,
): Promise<VoiceConfig> {
    const saved = await client.saveStartupConfig({ [key]: value }, 15000);
    try {
        const current = await client.readConfig(15000);
        if (current && Object.keys(current).length > 0) return current;
    } catch {
        // The saved response is still the best confirmed value.
    }
    return saved;
}

interface VoiceSettingRow {
    id: string;
    language: string;
    key: string;
    title: string;
    hint: string;
    value: string;
    options: Choice[];
}

interface EngineSettingRow {
    id: string;
    key: string;
    component: string;
    engine: string;
    title: string;
    hint: string;
    value: string;
    options: Choice[];
}

interface EngineSelectorRow {
    id: string;
    component: "stt" | "tts";
    title: string;
    active: string;
    configured: string;
    value: string;
    restartRequired: boolean;
    description: string;
    options: Choice[];
}

function localText(entry: Record<string, string> | undefined, fallback: string): string {
    if (!entry || typeof entry !== "object") return fallback;
    return String(entry.en || entry.fr || fallback);
}

function voiceSettingRows(config: VoiceConfig | null | undefined, voices: VoiceCatalogue | null | undefined): VoiceSettingRow[] {
    const cfg = config || {};
    const map = voices && voices.configKeysByLanguage && typeof voices.configKeysByLanguage === "object"
        ? voices.configKeysByLanguage
        : {};
    const languages = Array.isArray(cfg.languages) && cfg.languages.length > 0
        ? cfg.languages.map((item) => String(item || "").toLowerCase()).filter(Boolean)
        : ["fr", "en"];
    const defaults = voices && voices.defaults && typeof voices.defaults === "object" ? voices.defaults : {};
    const byLanguage =
        voices && voices.voicesByLanguage && typeof voices.voicesByLanguage === "object" ? voices.voicesByLanguage : {};
    const rows: VoiceSettingRow[] = [];
    const seen: string[] = [];
    for (const language of languages) {
        if (seen.includes(language)) continue;
        seen.push(language);
        const key = typeof map[language] === "string" ? map[language] : "";
        if (!key) continue;
        const list = Array.isArray(byLanguage[language]) ? byLanguage[language]! : [];
        const defaultId = typeof defaults[language] === "string" ? defaults[language] : "";
        const options = list.map((voice) => ({
            value: String(voice.value),
            label: String(voice.label || voice.value) + (voice.value === defaultId ? " (default)" : ""),
        }));
        const value = String(cfg[key] || defaultId || options[0]?.value || "");
        const defaultEntry = list.find((voice) => voice.value === defaultId) || list[0];
        const defaultName = String((defaultEntry && (defaultEntry.name || defaultEntry.label)) || defaultId || "");
        const languageName =
            language === "fr" ? "French" : language === "en" ? "English" : language.toUpperCase();
        rows.push({
            id: "voice-" + language,
            language,
            key,
            title: languageName + " voice",
            hint: "Voice for " + languageName + " replies. Default: " + (defaultName || "?") + ".",
            value,
            options,
        });
    }
    return rows;
}

function engineSettingRows(
    config: VoiceConfig | null | undefined,
    engines: EngineCatalogue | null | undefined,
    voices: VoiceCatalogue | null | undefined,
): EngineSettingRow[] {
    if (!engines || !Array.isArray(engines.settings)) return [];
    const cfg = config || {};
    const map = voices && voices.configKeysByLanguage && typeof voices.configKeysByLanguage === "object"
        ? voices.configKeysByLanguage
        : {};
    const voiceKeys = new Set(Object.values(map).filter((item): item is string => typeof item === "string" && item.length > 0));
    const activeFor = (component: string): string => {
        if (component === "stt") return String((engines.stt && engines.stt.active) || "");
        if (component === "tts") return String((engines.tts && engines.tts.active) || "");
        return "";
    };
    const rows: EngineSettingRow[] = [];
    for (const setting of engines.settings) {
        if (!setting || setting.startupOnly === true) continue;
        if (typeof setting.language === "string" && setting.language.length > 0) continue;
        if (voiceKeys.has(setting.key)) continue;
        if (setting.engine !== activeFor(setting.component)) continue;
        const choices = Array.isArray(setting.choices) ? setting.choices : [];
        const options = choices.map((choice) => ({
            value: String(choice.value),
            label: localText(choice.label, String(choice.value)),
        }));
        const raw = cfg[setting.key];
        const fallback =
            typeof setting.default === "string" && setting.default.length > 0
                ? setting.default
                : String(options[0]?.value || "");
        const value = raw === undefined || raw === null ? fallback : String(raw);
        rows.push({
            id: "voice-setting-" + setting.key,
            key: setting.key,
            component: setting.component,
            engine: setting.engine,
            title: localText(setting.label, setting.key),
            hint: localText(setting.hint, ""),
            value,
            options,
        });
    }
    return rows;
}

function engineSelectorRows(engines: EngineCatalogue | null | undefined): EngineSelectorRow[] {
    if (!engines) return [];
    const rows: EngineSelectorRow[] = [];
    for (const component of ["stt", "tts"] as const) {
        const section = component === "stt" ? engines.stt : engines.tts;
        const listed = section && Array.isArray(section.engines) ? section.engines : [];
        const installed = listed.filter((item) => item && item.installed === true);
        if (installed.length < 2) continue;
        const active = String((section && section.active) || "");
        const configured = String((section && section.configured) || active || "");
        const restartRequired = Boolean(configured && active && configured !== active);
        rows.push({
            id: "voice-" + component + "-engine",
            component,
            title: component === "stt" ? "Recognition engine" : "Speech engine",
            active,
            configured,
            value: configured || active,
            restartRequired,
            description: restartRequired
                ? "A daemon restart is needed to apply the configured engine (active: " + active + ")."
                : "The selected engine applies after the daemon restarts.",
            options: installed.map((item) => ({ value: String(item.id), label: String(item.label || item.id) })),
        });
    }
    return rows;
}

function createSettingsPage(host: SettingsHost) {
    const { ui, Toast, VOICE_CLIENT, changed, isDisposed, refresh, testVoiceOutput, startGuidedSetup, toastError, onConfig } = host;

    const settings: SettingsState = {
        config: null,
        devices: null,
        voices: null,
        engines: null,
        health: null,
        loading: false,
        loaded: false,
        attempted: false,
        error: "",
    };

    // ---- Settings > Voice ----------------------------------------------------
    async function loadSettingsData(): Promise<void> {
        if (isDisposed() || settings.loading) return;
        settings.attempted = true;
        settings.loading = true;
        settings.error = "";
        refresh();
        try {
            if (!(await VOICE_CLIENT.ensureDaemonUp())) throw new Error("Voice daemon did not start.");
            // Models that failed to load still leave health, config and devices usable.
            const health = await VOICE_CLIENT.get<VoiceHealth>("/health", 15000);
            const config = await VOICE_CLIENT.readConfig(15000);
            const devices = await VOICE_CLIENT.get<VoiceDevices>("/devices", 15000);
            let voices: VoiceCatalogue | null = null;
            if (health.tts_ready) voices = await VOICE_CLIENT.get<VoiceCatalogue>("/voices", 20000);
            let engines: EngineCatalogue | null = null;
            try {
                engines = await VOICE_CLIENT.readEngines(15000);
            } catch {
                engines = null;
            }
            if (isDisposed()) return;
            settings.health = health;
            settings.config = config;
            settings.devices = devices;
            settings.voices = voices;
            settings.engines = engines;
            settings.loaded = true;
            onConfig?.(settings.config);
        } catch (error) {
            if (!isDisposed()) settings.error = String(error && (error as Error).message ? (error as Error).message : error).slice(0, 220);
        } finally {
            if (!isDisposed()) {
                settings.loading = false;
                refresh();
            }
        }
    }

    const enqueueSave = createSaveQueue();

    async function saveSetting(key: string, value: string | number | boolean): Promise<void> {
        await enqueueSave(async () => {
            try {
                const updated = await persistSetting(VOICE_CLIENT, key, value);
                if (isDisposed()) return;
                if (Object.keys(updated).length > 0) {
                    settings.config = updated;
                    onConfig?.(settings.config);
                }
                refresh();
                Toast.Success("Voice settings saved");
            } catch (error) {
                if (!isDisposed()) toastError("Voice settings", String(error));
            }
        });
    }

    async function saveStartupSetting(key: string, value: string | number | boolean): Promise<void> {
        await enqueueSave(async () => {
            try {
                const updated = await persistStartupSetting(VOICE_CLIENT, key, value);
                if (isDisposed()) return;
                try {
                    const engines = await VOICE_CLIENT.readEngines(15000);
                    if (engines && typeof engines === "object") settings.engines = engines;
                } catch {
                    // The saved value still stays in config until the next reload.
                }
                if (isDisposed()) return;
                if (Object.keys(updated).length > 0) {
                    settings.config = updated;
                    onConfig?.(settings.config);
                }
                refresh();
                Toast.Success("Voice settings saved. Restart the daemon to apply the engine change.");
            } catch (error) {
                if (!isDisposed()) toastError("Voice settings", String(error));
            }
        });
    }

    function ensureCurrent(optionsList: Choice[], value: string, fallbackLabel: string | undefined = undefined): Choice[] {
        if (!value) return optionsList;
        const exists = optionsList.some((option) => option.value === value);
        if (exists) return optionsList;
        return [{ value: value, label: fallbackLabel || value }].concat(optionsList);
    }

    function settingsRow(id: string, title: string, description: string, control: UiNode): UiNode {
        const props: UiSettingsRowProps = { key: id, id: id, title: title };
        if (description) props.description = description;
        return ui.settingsRow(props, control);
    }

    // Every change to settings calls refresh(), which bumps changed.Version().
    function yesNoSetting(
        id: string,
        title: string,
        description: string,
        configKey: string,
        value: string,
        yesLabel: string,
        noLabel: string
    ): UiNode {
        return settingsRow(
            id,
            title,
            description,
            ui.select({
                key: id + "-select",
                label: title,
                value,
                options: [
                    { value: "true", label: yesLabel },
                    { value: "false", label: noLabel },
                ],
                onChange: (event) => {
                    const picked = event && event.value !== undefined ? event.value : "true";
                    task.spawn(() => saveSetting(configKey, picked === "true"));
                },
            })
        );
    }

    function renderSettings(view: View): UiNode | null {
        if (!settings.loaded && !settings.loading && !settings.attempted) {
            settings.attempted = true;
            task.defer(() => {
                if (!isDisposed()) loadSettingsData();
            });
        }
        return view.Memo("voice-settings", String(changed.Version()), () => buildSettingsPage(view));
    }

    function buildSettingsPage(view: View): UiNode {
        const children: UiNode[] = [
            ui.text("Voice", { key: "voice-settings-title", size: 18, weight: "semibold", lineHeight: 24, color: "text-base" }),
            ui.text(
                "Local voice daemon shared with the opencode TUI. The microphone and speaker follow Windows unless pinned here.",
                { key: "voice-settings-desc", size: 12, lineHeight: 18, color: "text-muted", wrap: true }
            ),
            ui.button({
                key: "voice-guided-setup",
                text: "Start guided setup",
                variant: "neutral",
                disabled: settings.loading,
                onPress: () => {
                    if (!settings.loading && !isDisposed()) startGuidedSetup();
                },
            }),
        ];
        if (settings.loading) {
            children.push(ui.text("Loading voice settings...", { key: "voice-settings-loading", size: 13, color: "text-muted" }));
        }
        if (settings.error) {
            children.push(ui.text("Error: " + settings.error, { key: "voice-settings-error", size: 12, color: "status-danger", wrap: true }));
            children.push(
                ui.button({
                    key: "voice-settings-retry",
                    text: "Retry",
                    variant: "neutral",
                    onPress: () => {
                        if (!settings.loading && !isDisposed()) task.spawn(() => loadSettingsData());
                    },
                })
            );
        }
        if (settings.loaded && settings.config && !settings.voices) {
            const info: Partial<VoiceHealth> = settings.health || {};
            const why = String(info.tts_error || info.stt_error || (info.ready ? "not available" : "models are not ready"));
            children.push(
                ui.text("Voice list unavailable: " + why, {
                    key: "voice-settings-voices-unavailable",
                    size: 12,
                    color: "status-danger",
                    wrap: true,
                })
            );
        }
        if (settings.loaded && settings.config) {
            const cfg = settings.config;
            const inputs = (settings.devices && settings.devices.inputs) || [];
            const outputs = (settings.devices && settings.devices.outputs) || [];
            const voicesInfo: VoiceCatalogue = settings.voices || { engine: "tts", voicesByLanguage: {}, defaults: {}, configKeysByLanguage: {} };
            const micValue = !cfg.inputDevice || String(cfg.inputDevice).toLowerCase() === "default" ? "default" : String(cfg.inputDevice);
            let micOptions = [{ value: "default", label: "Windows default" }].concat(
                inputs.map((device) => ({
                    value: device.name,
                    label: device.name + (device.default ? " (current default)" : ""),
                }))
            );
            micOptions = ensureCurrent(micOptions, micValue);
            const outValue = !cfg.outputDevice || String(cfg.outputDevice).toLowerCase() === "default" ? "default" : String(cfg.outputDevice);
            let outOptions = [{ value: "default", label: "Windows default" }].concat(
                outputs.map((device) => ({
                    value: device.name,
                    label: device.name + (device.default ? " (current default)" : ""),
                }))
            );
            outOptions = ensureCurrent(outOptions, outValue);
            const voiceRows = voiceSettingRows(cfg, voicesInfo).map((row) => {
                const withCurrent = ensureCurrent(row.options, row.value, row.value + " (current)");
                return settingsRow(
                    row.id,
                    row.title,
                    row.hint,
                    ui.select({
                        key: row.id + "-select",
                        label: row.title,
                        value: row.value,
                        options: withCurrent,
                        onChange: (event) => {
                            const picked = event && event.value !== undefined ? event.value : row.value;
                            if (row.key) task.spawn(() => saveSetting(row.key, picked));
                        },
                    })
                );
            });
            const audioSetupValue =
                cfg.audioSetup === "headphones" || cfg.audioSetup === "speakers" ? cfg.audioSetup : "auto";
            const autoValue = cfg.autoSend === false ? "false" : "true";
            const wakeWordValue = cfg.wakeWordEnabled === true ? "true" : "false";
            const speechRewriteValue = cfg.speechRewrite === false ? "false" : "true";
            const stopOnLockValue = cfg.stopOnLock === false ? "false" : "true";
            const beepOnStartValue = cfg.beepOnStart === false ? "false" : "true";
            const speedValue = cfg.speed === undefined ? 1.2 : cfg.speed;
            const timeoutValue =
                typeof cfg.voiceModeTimeoutMinutes === "number" && Number.isFinite(cfg.voiceModeTimeoutMinutes)
                    ? String(cfg.voiceModeTimeoutMinutes)
                    : "15";
            const timeoutOptions = ensureCurrent(
                [
                    { value: "5", label: "5 minutes" },
                    { value: "15", label: "15 minutes (default)" },
                    { value: "30", label: "30 minutes" },
                    { value: "60", label: "60 minutes" },
                    { value: "0", label: "Off" },
                ],
                timeoutValue,
                timeoutValue === "0" ? "Off (current)" : timeoutValue + " minutes (current)"
            );
            const silenceValue =
                typeof cfg.silenceMs === "number" && Number.isFinite(cfg.silenceMs) ? String(Math.trunc(cfg.silenceMs)) : "1200";
            const silenceOptions = ensureCurrent(
                [
                    { value: "600", label: "0.6 seconds" },
                    { value: "900", label: "0.9 seconds" },
                    { value: "1200", label: "1.2 seconds (default)" },
                    { value: "1500", label: "1.5 seconds" },
                    { value: "2000", label: "2 seconds" },
                    { value: "3000", label: "3 seconds" },
                ],
                silenceValue,
                silenceValue + " ms (current)"
            );
            const engineRows = engineSettingRows(cfg, settings.engines, voicesInfo).map((row) => {
                if (row.options.length === 0) {
                    return settingsRow(
                        row.id,
                        row.title,
                        row.hint,
                        ui.text(row.value, { key: row.id + "-value", size: 12, color: "text-muted" })
                    );
                }
                const withCurrent = ensureCurrent(row.options, row.value, row.value + " (current)");
                return settingsRow(
                    row.id,
                    row.title,
                    row.hint,
                    ui.select({
                        key: row.id + "-select",
                        label: row.title,
                        value: row.value,
                        options: withCurrent,
                        onChange: (event) => {
                            const picked = event && event.value !== undefined ? event.value : row.value;
                            task.spawn(() => saveSetting(row.key, picked));
                        },
                    })
                );
            });
            const engineSelectors = engineSelectorRows(settings.engines).map((row) => {
                const configKey = row.component === "stt" ? "sttEngine" : "ttsEngine";
                const current = row.value;
                const withCurrent = ensureCurrent(row.options, current, current + " (current)");
                return settingsRow(
                    row.id,
                    row.title,
                    row.description,
                    ui.select({
                        key: row.id + "-select",
                        label: row.title,
                        value: current,
                        options: withCurrent,
                        onChange: (event) => {
                            const picked = event && event.value !== undefined ? event.value : current;
                            task.spawn(() => saveStartupSetting(configKey, picked));
                        },
                    })
                );
            });
            if (engineSelectors.length > 0) {
                children.push(ui.settingsList({ key: "voice-settings-engines", title: "Engines" }, engineSelectors));
            }

            children.push(
                ui.settingsList({ key: "voice-settings-audio", title: "Audio" }, [
                    settingsRow(
                        "voice-mic",
                        "Microphone",
                        "Input device for voice mode and dictation.",
                        ui.select({
                            key: "voice-mic-select",
                            label: "Microphone",
                            value: micValue,
                            options: micOptions,
                            onChange: (event) => {
                                const value = event && event.value !== undefined ? event.value : "default";
                                task.spawn(() => saveSetting("inputDevice", value));
                            },
                        })
                    ),
                    settingsRow(
                        "voice-output",
                        "Audio output",
                        "Speaker or headset for spoken replies.",
                        ui.select({
                            key: "voice-output-select",
                            label: "Audio output",
                            value: outValue,
                            options: outOptions,
                            onChange: (event) => {
                                const value = event && event.value !== undefined ? event.value : "default";
                                task.spawn(() => saveSetting("outputDevice", value));
                            },
                        })
                    ),
                    yesNoSetting(
                        "voice-wake-word",
                        "Wake word",
                        "Wait for the wake phrase before listening for a command. The phrase follows the selected voice name, or set a custom phrase with /voice-wake in the TUI. Default: No.",
                        "wakeWordEnabled",
                        wakeWordValue,
                        "On",
                        "Off (default)"
                    ),
                    settingsRow(
                        "voice-audio-setup",
                        "Audio setup",
                        "Automatic detects the Windows output device: speakers use speakers mode, headphones keep the voice stop command. Headphones hears a stop command by voice while an answer plays. Speakers waits after playback, drops the daemon's own voice, and hears stop commands through Windows echo cancellation when available. Otherwise the microphone stays closed during an answer.",
                        ui.select({
                            key: "voice-audio-setup-select",
                            label: "Audio setup",
                            value: audioSetupValue,
                            options: [
                                { value: "auto", label: "Automatic (default)" },
                                { value: "headphones", label: "Headphones" },
                                { value: "speakers", label: "Speakers" },
                            ],
                            onChange: (event) => {
                                const picked = event && event.value !== undefined ? event.value : "auto";
                                const value = picked === "headphones" || picked === "speakers" ? picked : "auto";
                                task.spawn(() => saveSetting("audioSetup", value));
                            },
                        })
                    ),
                ])
            );
            children.push(
                ui.settingsList({ key: "voice-settings-speech", title: "Speech (engine: " + String((settings.engines && settings.engines.tts.active) || voicesInfo.engine || "tts") + ")" }, [
                    ...engineRows,
                    ...voiceRows,
                    yesNoSetting(
                        "voice-speech-rewrite",
                        "Rewrite answers for speech",
                        "Ask the session model for a short spoken version when an answer contains code or a path. Paths and code are explained in words. Default: Yes.",
                        "speechRewrite",
                        speechRewriteValue,
                        "Yes (default)",
                        "No"
                    ),
                    settingsRow(
                        "voice-speed",
                        "Speech speed",
                        "Playback speed of spoken replies. Pitch stays the same. Default: 1.2.",
                        ui.select({
                            key: "voice-speed-select",
                            label: "Speech speed",
                            value: speedChoiceValue(speedValue),
                            options: speedOptions(speedValue),
                            onChange: (event) => {
                                const picked = event && event.value !== undefined ? event.value : "1.2";
                                task.spawn(() => saveSetting("speed", Number(picked)));
                            },
                        })
                    ),
                    settingsRow(
                        "voice-end-of-turn-pause",
                        "End-of-turn pause",
                        "Silence after you stop speaking before the turn ends and your words are sent. Longer lets you think mid-sentence. Default: 1.2 seconds.",
                        ui.select({
                            key: "voice-end-of-turn-pause-select",
                            label: "End-of-turn pause",
                            value: silenceValue,
                            options: silenceOptions,
                            onChange: (event) => {
                                const picked = event && event.value !== undefined ? event.value : silenceValue;
                                task.spawn(() => saveSetting("silenceMs", Number(picked)));
                            },
                        })
                    ),
                    yesNoSetting(
                        "voice-auto-send",
                        "Send voice prompts automatically",
                        "No inserts the transcript into the composer for review instead.",
                        "autoSend",
                        autoValue,
                        "Yes, send at once",
                        "No, insert for review"
                    ),
                    yesNoSetting(
                        "voice-stop-on-lock",
                        "Stop voice mode when Windows locks",
                        "Stop voice mode, close the microphone and cancel speech when the Windows session locks. Default: Yes.",
                        "stopOnLock",
                        stopOnLockValue,
                        "Yes (default)",
                        "No"
                    ),
                    yesNoSetting(
                        "voice-beep-on-start",
                        "Play a short beep when voice mode starts",
                        "Checks the audio output device before listening. Default: Yes.",
                        "beepOnStart",
                        beepOnStartValue,
                        "Yes (default)",
                        "No"
                    ),
                    settingsRow(
                        "voice-mode-timeout",
                        "Voice mode timeout",
                        "Stop voice mode after this long without a spoken prompt. Default: 15 minutes. Off keeps it on until you stop it.",
                        ui.select({
                            key: "voice-mode-timeout-select",
                            label: "Voice mode timeout",
                            value: timeoutValue,
                            options: timeoutOptions,
                            onChange: (event) => {
                                const picked = event && event.value !== undefined ? event.value : timeoutValue;
                                task.spawn(() => saveSetting("voiceModeTimeoutMinutes", Number(picked)));
                            },
                        })
                    ),
                    settingsRow(
                        "voice-test-output",
                        "Test audio output",
                        "Play a short localized sample on the configured output.",
                        ui.button({
                            key: "voice-test-output-button",
                            text: "Test output",
                            variant: "neutral",
                            disabled: settings.loading,
                            onPress: () => {
                                if (!settings.loading && !isDisposed()) task.spawn(() => testVoiceOutput());
                            },
                        })
                    ),
                    settingsRow(
                        "voice-refresh",
                        "Devices",
                        "Re-read microphones, outputs and voices from the daemon.",
                        ui.button({
                            key: "voice-refresh-button",
                            text: "Refresh",
                            variant: "neutral",
                            disabled: settings.loading,
                            onPress: () => {
                                if (!settings.loading && !isDisposed()) task.spawn(() => loadSettingsData());
                            },
                        })
                    ),
                ])
            );
            const healthInfo: Partial<VoiceHealth> = settings.health || {};
            const diagnosticLines = doctorLines(healthInfo, cfg, null, settings.voices, settings.engines);
            children.push(ui.text("Diagnostics", { key: "voice-diagnostics-title", size: 14, weight: "semibold", color: "text-base" }));
            children.push(
                ui.text(diagnosticLines.join("\n"), {
                    key: "voice-diagnostics-body",
                    size: 12,
                    lineHeight: 18,
                    color: "text-muted",
                    wrap: true,
                })
            );
        }
        return ui.col({ key: "voice-settings-page", w: "full", gap: 16, pad: 24 }, children);
    }

    return { settings, loadSettingsData, renderSettings };
}

export {
    createSaveQueue,
    createSettingsPage,
    engineSelectorRows,
    engineSettingRows,
    persistSetting,
    persistStartupSetting,
    voiceSettingRows,
};
