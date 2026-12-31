// TUI pickers for microphone, output, voice, speed, audio setup and wake word.
// The shell passes every host dependency in.
import { speedChoiceValue, speedLabel, speedOptions, type VoiceClient } from "./gui/voice_client.ts";
import { shorten } from "./gui/voice_text.ts";

type PickerVariant = "info" | "success" | "warning" | "error";

interface PickerChoice {
  title: string;
  value: string;
  description?: string;
}

interface PickerDeps {
  VOICE_CLIENT: VoiceClient;
  ensureDaemonUp(): Promise<boolean>;
  ensureDaemon(options?: { showStatus?: boolean; cancelable?: boolean }): Promise<boolean>;
  select(options: { title: string; current?: string; options: PickerChoice[] }): Promise<string | undefined>;
  prompt(options: { title: string; description?: string; placeholder?: string; value?: string }): Promise<string | undefined>;
  toast(message: string, variant?: PickerVariant, title?: string): void;
  trace(event: string, detail: string): void;
  errorMessage(error: unknown): string;
  refreshDevicesLabel(): void | Promise<void>;
  setAudioSetupLabel(value: string): void;
}

const setupValue = (value: unknown): "auto" | "headphones" | "speakers" =>
  value === "headphones" || value === "speakers" ? value : "auto";
const setupLabel = (value: string): string =>
  value === "speakers" ? "Speakers" : value === "headphones" ? "Headphones" : "Automatic";

function createPickers(deps: PickerDeps) {
  const { VOICE_CLIENT, ensureDaemonUp, ensureDaemon, select, prompt, toast, trace, errorMessage, refreshDevicesLabel, setAudioSetupLabel } = deps;

  async function selectDevice(kind: string): Promise<void> {
    const up = await ensureDaemonUp();
    if (!up) return;
    let devices: VoiceDevices | null = null;
    try {
      devices = await VOICE_CLIENT.get<VoiceDevices>("/devices", 5000);
    } catch (error) {
      toast(`Could not list devices: ${shorten(errorMessage(error), 140)}`, "error");
      return;
    }
    const list = kind === "input" ? devices.inputs || [] : devices.outputs || [];
    const key = kind === "input" ? "inputDevice" : "outputDevice";
    let cfg: VoiceConfig = {};
    try {
      cfg = await VOICE_CLIENT.readConfig(2000);
    } catch (error) {
      trace("config-fetch-fail", errorMessage(error));
    }
    const current = cfg[key] && String(cfg[key]).toLowerCase() !== "default" ? String(cfg[key]) : "default";
    const options = [
      { title: "Windows default", value: "default", description: "Follow the active Windows default device" },
      ...list.map((device) => ({
        title: device.name,
        value: device.name,
        description: `${device.hostApi || "audio"}${device.default ? " | current default" : ""}`,
      })),
    ];
    let picked: string | undefined;
    try {
      picked = await select({
        title: kind === "input" ? "Voice microphone" : "Voice output device",
        current,
        options,
      });
    } catch (error) {
      trace("device-dialog-fail", errorMessage(error));
      return;
    }
    if (picked === undefined) return;
    try {
      await VOICE_CLIENT.saveConfig({ [key]: picked });
      trace("device", `${key}=${picked}`);
      toast(`${kind === "input" ? "Microphone" : "Output"} set to ${picked === "default" ? "Windows default" : picked}.`, "success");
      refreshDevicesLabel();
    } catch (error) {
      toast(`Could not save device: ${shorten(errorMessage(error), 140)}`, "error");
    }
  }

  async function selectVoice(): Promise<void> {
    const ok = await ensureDaemon({ showStatus: false, cancelable: false });
    if (!ok) return;
    let info: VoiceCatalogue | null = null;
    try {
      info = await VOICE_CLIENT.get<VoiceCatalogue>("/voices", 15000);
    } catch (error) {
      toast(`Could not list voices: ${shorten(errorMessage(error), 140)}`, "error");
      return;
    }
    const voicesByLanguage: NonNullable<VoiceCatalogue["voicesByLanguage"]> =
      info.voicesByLanguage && typeof info.voicesByLanguage === "object" ? info.voicesByLanguage : {};
    const languages = Object.keys(voicesByLanguage).filter(
      (code) => Array.isArray(voicesByLanguage[code]) && voicesByLanguage[code].length > 0,
    );
    if (languages.length === 0) {
      toast("No voices are available.", "warning");
      return;
    }
    let cfg: VoiceConfig = {};
    try {
      cfg = await VOICE_CLIENT.readConfig(2000);
    } catch (error) {
      trace("config-fetch-fail", errorMessage(error));
    }
    const defaults: Record<string, string> = info.defaults && typeof info.defaults === "object" ? info.defaults : {};
    const configKeys: Record<string, string> =
      info.configKeysByLanguage && typeof info.configKeysByLanguage === "object" ? info.configKeysByLanguage : {};
    const languageLabel = (code: string): string => (code === "fr" ? "French" : code === "en" ? "English" : String(code).toUpperCase());
    const keyFor = (code: string): string => (typeof configKeys[code] === "string" ? configKeys[code] : "");
    const currentFor = (code: string): string => String(cfg[keyFor(code)] || defaults[code] || "");
    const primary = languages[0];
    let language: string | undefined;
    try {
      language = await select({
        title: `Voice language (${info.engine || "tts"})`,
        current: primary,
        options: languages.map((code) => ({
          title: languageLabel(code),
          value: code,
          description: `current: ${currentFor(code) || "default"}`,
        })),
      });
    } catch (error) {
      trace("voice-dialog-fail", errorMessage(error));
      return;
    }
    if (language === undefined) return;
    const languageVoices = voicesByLanguage[language] || [];
    const currentValue = currentFor(language);
    const options = languageVoices.map((voice) => ({
      title: voice.label,
      value: voice.value,
      description: voice.value === defaults[language] ? "current default" : undefined,
    }));
    let picked: string | undefined;
    try {
      picked = await select({
        title: `${languageLabel(language)} voice`,
        current: currentValue,
        options,
      });
    } catch (error) {
      trace("voice-dialog-fail", errorMessage(error));
      return;
    }
    if (picked === undefined) return;
    const configKey = keyFor(language);
    if (!configKey) {
      toast(`No voice setting for ${languageLabel(language)}.`, "warning");
      return;
    }
    try {
      await VOICE_CLIENT.saveConfig({ [configKey]: picked });
      trace("voice-select", `${language}:${configKey}=${picked}`);
      toast(`${languageLabel(language)} voice set to ${picked}.`, "success");
    } catch (error) {
      toast(`Could not save voice: ${shorten(errorMessage(error), 140)}`, "error");
    }
  }

  async function selectSpeed(): Promise<void> {
    const ok = await ensureDaemon({ showStatus: false, cancelable: false });
    if (!ok) return;
    let cfg: VoiceConfig = {};
    try {
      cfg = await VOICE_CLIENT.readConfig(2000);
    } catch (error) {
      toast(`Could not read settings: ${shorten(errorMessage(error), 140)}`, "error");
      return;
    }
    const current = cfg.speed === undefined ? 1.2 : cfg.speed;
    let picked: string | undefined;
    try {
      picked = await select({
        title: "Speech speed",
        current: speedChoiceValue(current),
        options: speedOptions(current).map((option) => ({ title: option.label, value: option.value })),
      });
    } catch (error) {
      trace("speed-dialog-fail", errorMessage(error));
      return;
    }
    if (picked === undefined) return;
    try {
      const updated = await VOICE_CLIENT.saveConfig({ speed: Number(picked) });
      const saved = updated.speed !== undefined ? updated.speed : picked;
      trace("speed-select", String(saved));
      toast(`Speech speed set to ${speedLabel(saved)}.`, "success");
    } catch (error) {
      toast(`Could not save speed: ${shorten(errorMessage(error), 140)}`, "error");
    }
  }

  async function selectAudioSetup(): Promise<void> {
    const ok = await ensureDaemon({ showStatus: false, cancelable: false });
    if (!ok) return;
    let cfg: VoiceConfig = {};
    try {
      cfg = await VOICE_CLIENT.readConfig(2000);
    } catch (error) {
      toast(`Could not read settings: ${shorten(errorMessage(error), 140)}`, "error");
      return;
    }
    const current = setupValue(cfg.audioSetup);
    let picked: string | undefined;
    try {
      picked = await select({
        title: "Audio setup",
        current,
        options: [
          { title: "Automatic (default)", value: "auto", description: "Detect the Windows output device: speakers use speakers mode, headphones keep voice stop" },
          { title: "Headphones", value: "headphones", description: "Hear a stop command by voice while an answer plays" },
          { title: "Speakers", value: "speakers", description: "Wait after playback, drop the daemon's own voice, and hear stop commands through Windows echo cancellation when available; otherwise use the key to stop speech" },
        ],
      });
    } catch (error) {
      trace("setup-dialog-fail", errorMessage(error));
      return;
    }
    if (picked === undefined) return;
    const audioSetupValue = picked === "headphones" || picked === "speakers" ? picked : "auto";
    try {
      const updated = await VOICE_CLIENT.saveConfig({ audioSetup: audioSetupValue });
      const saved = setupValue(updated.audioSetup !== undefined ? updated.audioSetup : audioSetupValue);
      setAudioSetupLabel(saved);
      trace("audio-setup", saved);
      toast(`Audio setup set to ${setupLabel(saved)}.`, "success");
    } catch (error) {
      toast(`Could not save audio setup: ${shorten(errorMessage(error), 140)}`, "error");
    }
  }

  async function selectWakeWord(): Promise<void> {
    const ok = await ensureDaemon({ showStatus: false, cancelable: false });
    if (!ok) return;
    let cfg: VoiceConfig = {};
    try {
      cfg = await VOICE_CLIENT.readConfig(2000);
    } catch (error) {
      toast(`Could not read settings: ${shorten(errorMessage(error), 140)}`, "error");
      return;
    }
    const current = cfg.wakeWordEnabled === true ? "true" : "false";
    let picked: string | undefined;
    try {
      picked = await select({
        title: "Wake word",
        current,
        options: [
          { title: "Off (default)", value: "false", description: "Listen continuously for a command" },
          { title: "On", value: "true", description: "Wait for the wake phrase before listening for a command" },
        ],
      });
    } catch (error) {
      trace("wake-dialog-fail", errorMessage(error));
      return;
    }
    if (picked === undefined) return;
    let wakeWord = typeof cfg.wakeWord === "string" ? cfg.wakeWord : "auto";
    if (picked === "true") {
      let phrase: string | undefined;
      try {
        phrase = await prompt({
          title: "Wake word phrase",
          description: "Type auto to use the selected voice name, or a custom phrase. The wake phrase is never sent as a prompt.",
          placeholder: "auto",
          value: wakeWord === "auto" ? "auto" : wakeWord,
        });
      } catch (error) {
        trace("wake-phrase-dialog-fail", errorMessage(error));
        return;
      }
      if (phrase === undefined) return;
      wakeWord = phrase.trim() || "auto";
    }
    try {
      const updated = await VOICE_CLIENT.saveConfig({ wakeWordEnabled: picked === "true", wakeWord });
      const enabled = updated.wakeWordEnabled === true;
      trace("wake-word", enabled ? "on" : "off");
      toast(enabled ? "Wake word enabled." : "Wake word disabled.", "success");
    } catch (error) {
      toast(`Could not save wake word: ${shorten(errorMessage(error), 140)}`, "error");
    }
  }

  return { selectDevice, selectVoice, selectSpeed, selectAudioSetup, selectWakeWord };
}

export { createPickers, setupValue };
