// Guided Voice Setup conversation loop. The host passes in every core function;
// this module keeps its own run state and never calls the session directly.
import { STATES } from "./voice_constants.ts";
import { errorText, shorten } from "./voice_text.ts";
import { interpret } from "./voice_setup_interpret.ts";
import {
  SETUP_STEPS,
  activationChoices,
  activeWakePhrase,
  configuredLanguages,
  currentVoice,
  describePatch,
  describeSetting,
  deviceDisplayName,
  deviceName,
  fill,
  helpQuestion,
  isValidWakePhrase,
  paceChangeWord,
  paceLimitWord,
  paceIntent,
  parseNumberAnswer,
  recapText,
  recommendWakeWord,
  sameSettingValue,
  sendingChoices,
  settingLabel,
  setupPatchKeys,
  setupText,
  soundChooseQuestion,
  soundTargetChoices,
  spokenLanguageChoices,
  spokenLanguagesForChoice,
  sttEngineChoices,
  voiceConfigKeys,
  voiceKeyForLanguage,
  voiceKindChoices,
  voiceName,
  voiceWakeAliases,
  voicesForLanguage,
} from "./voice_setup_steps.ts";

interface SetupCore {
  adapter: VoiceAdapter;
  bindSession(session: VoiceSession, sessionId: string): void;
  finishOperation(run: number): void;
  isCurrent(run: number): boolean;
  ownerFor(run: number): VoiceOwner;
  movedAway(error: unknown): boolean;
  setState(next: string, detail?: string): void;
  setPreview(value: string): void;
  toast(message: string, variant?: string, title?: string): void;
  trace(event: string, value?: string): void;
  startLockMonitor(run: number): void;
}

type SetupOutcome = "saved-voice" | "saved" | "cancelled" | "ended" | "unavailable";
type StepResult = "next" | "back" | "finish" | "cancelled" | "ended";
type SpeakOutcome = "ok" | "interrupted" | "error" | "ended";
type VoiceOptionList = VoiceOption[];

interface SpeakPart {
  text: string;
  lang: string;
  overrides?: Partial<VoiceConfig>;
  /** This part belongs to the question itself, not to a reminder such as "Are you still there?". */
  question?: boolean;
}

interface TurnOptions {
  choices?: VoiceOptionList | null;
  allowConfirm?: boolean;
  atRecap?: boolean;
  speakLang?: SetupLanguage;
  speakOverrides?: Partial<VoiceConfig>;
  parts?: SpeakPart[];
  unclearChoices?: [string, string];
  numberPatch?: { key: "voiceModeTimeoutMinutes"; min: number; max: number };
}

type TurnOutcome =
  | { kind: "reply"; reply: SetupReply; heard: VoiceHeard }
  | { kind: "action"; action: "back" | "skip" | "cancel" | "finish" }
  | { kind: "keep" }
  | { kind: "ended" };

type AskResult = { kind: "heard"; heard: VoiceHeard } | { kind: "ended" };
type TrialResult = { kind: "heard"; heard: VoiceHeard } | { kind: "silence" } | { kind: "device_error" } | { kind: "ended" };

function createSetup(core: SetupCore) {
  const {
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
  } = core;

  async function runSetup(run: number, sessionHint?: string): Promise<SetupOutcome> {
    const host = adapter.setup;
    let language: SetupLanguage = "fr";
    let languageKnown = false;
    let saved: VoiceConfig = {};
    let pending: SetupPatch = {};
    let devices: VoiceDevices = {};
    let voices: VoiceCatalogue = {};
    let engines: EngineCatalogue | null = null;
    let health: Partial<VoiceHealth> | null = null;
    let healthKnown = false;
    let session: VoiceSession;
    let detail = "setup";
    let questionPreview = "";
    let silenceCount = 0;
    let unclearCount = 0;
    let ackIndex = 0;
    let lastAck = "";
    // True when the last speech call read its whole text. False when it was interrupted or cut.
    let lastSpeechWhole = false;
    // True once the current question was read out in full. A save needs it.
    let questionRead = false;
    // True once a save succeeded. Later messages must not say that nothing was saved.
    let settingsSaved = false;
    let configured: SetupLanguage[] = ["fr", "en"];
    const settled = new Set<SetupStepId>();
    const namedKeys = new Set<string>();

    function effective(): VoiceConfig {
      return { ...saved, ...pending } as VoiceConfig;
    }

    function pendingValue(key: string): unknown {
      return (pending as Record<string, unknown>)[key];
    }

    function hasPending(key: string): boolean {
      return Object.prototype.hasOwnProperty.call(pending, key);
    }

    function setPending(key: string, value: unknown): void {
      (pending as Record<string, unknown>)[key] = value;
    }

    function clearPending(key: string): void {
      delete (pending as Record<string, unknown>)[key];
    }

    function speakOverrides(extra?: Partial<VoiceConfig>): Partial<VoiceConfig> | undefined {
      const out: Partial<VoiceConfig> = {};
      const source = pending as Record<string, unknown>;
      for (const key of ["outputDevice", "audioSetup", ...voiceConfigKeys(voices), "speed"]) {
        if (Object.prototype.hasOwnProperty.call(source, key)) {
          (out as Record<string, unknown>)[key] = source[key];
        }
      }
      if (extra) Object.assign(out, extra);
      return Object.keys(out).length > 0 ? out : undefined;
    }

    function listenOverrides(extra?: Partial<VoiceConfig>): VoiceListenOptions {
      const overrides: Partial<VoiceConfig> = {};
      if (hasPending("inputDevice")) (overrides as Record<string, unknown>).inputDevice = pendingValue("inputDevice");
      if (languageKnown) {
        overrides.languages = [language];
        overrides.spokenLanguages = [language];
      }
      if (extra) Object.assign(overrides, extra);
      const options: VoiceListenOptions = { wakeGate: false, startTimeoutMs: 20000 };
      if (Object.keys(overrides).length > 0) options.overrides = overrides;
      return options;
    }

    function setDetail(next: string): void {
      detail = next;
    }

    function nextAck(): string {
      const text = setupText(language);
      const acks = [text.ack0, text.ack1, text.ack2, text.ack3];
      let candidate = acks[ackIndex % acks.length];
      if (candidate === lastAck) {
        ackIndex += 1;
        candidate = acks[ackIndex % acks.length];
      }
      ackIndex += 1;
      lastAck = candidate;
      return candidate;
    }

    async function sayOnce(
      text: string,
      speakLang: string,
      overrides: Partial<VoiceConfig> | undefined,
    ): Promise<SpeakOutcome> {
      if (!isCurrent(run)) return "ended";
      lastSpeechWhole = false;
      const spokenLanguage: SetupLanguage = speakLang === "en" ? "en" : "fr";
      setState(STATES.SPEAKING, detail);
      let spoken: VoiceSpoken;
      try {
        spoken = await adapter.speak(text, spokenLanguage, ownerFor(run), false, speakOverrides(overrides));
      } catch (error) {
        if (movedAway(error)) return "ended";
        if (isCurrent(run)) trace("setup-speak-fail", errorText(error));
        return "error";
      }
      if (!isCurrent(run)) return "ended";
      if (spoken && spoken.error) {
        trace("setup-speak-fail", errorText(spoken.error));
        return "error";
      }
      if (spoken && spoken.interrupted === true) return "interrupted";
      lastSpeechWhole =
        Boolean(spoken) &&
        spoken.verbatim === true &&
        spoken.truncated !== true &&
        typeof spoken.chunks === "number" &&
        typeof spoken.spoken_chunks === "number" &&
        spoken.chunks === spoken.spoken_chunks;
      return "ok";
    }

    async function recoverDaemon(): Promise<boolean> {
      try {
        const ok = await adapter.ensureDaemon();
        if (!isCurrent(run)) return false;
        if (!ok) return false;
        await adapter.claimDaemon?.(ownerFor(run));
        return isCurrent(run);
      } catch (error) {
        if (movedAway(error)) return false;
        if (isCurrent(run)) trace("setup-recover-fail", errorText(error));
        return false;
      }
    }

    function reportTransportStop(): void {
      const kept = settingsSaved ? "The saved settings stay in place." : "Nothing was saved.";
      toast(`Voice setup stopped. ${kept}`, "error", "Voice");
      trace("setup-transport-stop", "");
    }

    function stopWithTransportFailure(): AskResult {
      reportTransportStop();
      return { kind: "ended" };
    }

    async function say(
      text: string,
      speakLang: string,
      overrides?: Partial<VoiceConfig>,
    ): Promise<SpeakOutcome> {
      let failures = 0;
      while (isCurrent(run)) {
        const outcome = await sayOnce(text, speakLang, overrides);
        if (outcome === "ended") return "ended";
        if (outcome === "error") {
          failures += 1;
          if (failures >= 2 || !(await recoverDaemon())) {
            reportTransportStop();
            return "ended";
          }
          continue;
        }
        return outcome;
      }
      return "ended";
    }

    // The daemon cuts one text at maxSpeakChars. A longer text is spoken in pieces that fit. The
    // margin covers words that the speech cleanup spells out.
    function speechPieces(text: string): string[] {
      const limit = Math.floor((Number(saved.maxSpeakChars) || 1200) * 0.8);
      if (text.length <= limit) return [text];
      const pieces: string[] = [];
      for (const piece of text.split(/(?<=[,.]) /)) {
        const last = pieces.length - 1;
        if (last >= 0 && pieces[last].length + 1 + piece.length <= limit) pieces[last] += ` ${piece}`;
        else pieces.push(piece);
      }
      return pieces;
    }

    function makeParts(text: string, options: TurnOptions = {}, question = ""): SpeakPart[] {
      if (options.parts) return options.parts.map((part) => ({ ...part }));
      const isQuestion = question !== "" && text.includes(question);
      return speechPieces(text).map((piece) => ({
        text: piece,
        lang: options.speakLang || language,
        overrides: options.speakOverrides,
        question: isQuestion,
      }));
    }

    async function askPrompts(parts: SpeakPart[]): Promise<AskResult> {
      let currentParts = parts.map((part) => ({ ...part }));
      let transportFailures = 0;
      while (isCurrent(run)) {
        let transportError = false;
        let allWhole = true;
        for (const part of currentParts) {
          const outcome = await sayOnce(part.text, part.lang, part.overrides);
          if (outcome === "ended") return { kind: "ended" };
          if (outcome === "error") {
            transportError = true;
            break;
          }
          if (!lastSpeechWhole) allWhole = false;
          if (outcome === "interrupted") break;
        }
        if (!isCurrent(run)) return { kind: "ended" };
        if (transportError) {
          transportFailures += 1;
          if (transportFailures >= 2 || !(await recoverDaemon())) return stopWithTransportFailure();
          continue;
        }
        if (allWhole && currentParts.some((part) => part.question)) questionRead = true;
        if (!isCurrent(run)) return { kind: "ended" };
        setState(STATES.LISTENING, detail);
        let heard: VoiceHeard | null = null;
        try {
          heard = await adapter.listen(ownerFor(run), listenOverrides());
        } catch (error) {
          if (movedAway(error)) return { kind: "ended" };
          if (isCurrent(run)) trace("setup-listen-fail", errorText(error));
          transportFailures += 1;
          if (transportFailures >= 2 || !(await recoverDaemon())) return stopWithTransportFailure();
          continue;
        }
        if (!isCurrent(run)) return { kind: "ended" };
        if (!heard || heard.cancelled) {
          if (heard && heard.taken_over) movedAway({ code: "not_owner" });
          return { kind: "ended" };
        }
        if (heard.error) {
          if (isCurrent(run)) trace("setup-listen-fail", errorText(heard.error));
          transportFailures += 1;
          if (transportFailures >= 2 || !(await recoverDaemon())) return stopWithTransportFailure();
          continue;
        }
        if (!heard.text) {
          silenceCount += 1;
          if (silenceCount >= 2) {
            const text = setupText(language);
            await say(settingsSaved ? text.stoppedAfterSave : text.secondSilence, language);
            return { kind: "ended" };
          }
          currentParts = [{ text: setupText(language).firstSilence, lang: language }];
          transportFailures = 0;
          continue;
        }
        silenceCount = 0;
        return { kind: "heard", heard };
      }
      return { kind: "ended" };
    }

    async function askTrial(parts: SpeakPart[]): Promise<TrialResult> {
      const currentParts = parts.map((part) => ({ ...part }));
      let transportFailures = 0;
      while (isCurrent(run)) {
        let transportError = false;
        for (const part of currentParts) {
          const outcome = await sayOnce(part.text, part.lang, part.overrides);
          if (outcome === "ended") return { kind: "ended" };
          if (outcome === "error") {
            transportError = true;
            break;
          }
          if (outcome === "interrupted") break;
        }
        if (!isCurrent(run)) return { kind: "ended" };
        if (transportError) {
          transportFailures += 1;
          if (transportFailures >= 2 || !(await recoverDaemon())) {
            stopWithTransportFailure();
            return { kind: "ended" };
          }
          continue;
        }
        if (!isCurrent(run)) return { kind: "ended" };
        setState(STATES.LISTENING, detail);
        let heard: VoiceHeard | null = null;
        try {
          heard = await adapter.listen(ownerFor(run), listenOverrides());
        } catch (error) {
          if (movedAway(error)) return { kind: "ended" };
          if (isCurrent(run)) trace("setup-listen-fail", errorText(error));
          transportFailures += 1;
          if (transportFailures >= 2 || !(await recoverDaemon())) {
            stopWithTransportFailure();
            return { kind: "ended" };
          }
          continue;
        }
        if (!isCurrent(run)) return { kind: "ended" };
        if (!heard || heard.cancelled) {
          if (heard && heard.taken_over) movedAway({ code: "not_owner" });
          return { kind: "ended" };
        }
        if (heard.error) {
          const reason = String(heard.error);
          const why = String(heard.reason || "");
          if (reason.startsWith("device_error:") || why.startsWith("device_error:")) return { kind: "device_error" };
          if (isCurrent(run)) trace("setup-listen-fail", errorText(heard.error));
          transportFailures += 1;
          if (transportFailures >= 2 || !(await recoverDaemon())) {
            stopWithTransportFailure();
            return { kind: "ended" };
          }
          continue;
        }
        if (!heard.text) return { kind: "silence" };
        return { kind: "heard", heard };
      }
      return { kind: "ended" };
    }

    function interpretContext(question: string, options: TurnOptions) {
      const hostGenerate = host && typeof host.generate === "function" ? host.generate.bind(host) : undefined;
      return {
        language,
        question,
        choices: options.choices || null,
        allowConfirm: options.allowConfirm === true,
        atRecap: options.atRecap === true,
        config: effective(),
        devices,
        voices,
        engines,
        health,
        match: async (
          mode: "option" | "confirm" | "exact",
          transcript: string,
          choices: VoiceOption[] | null,
        ) => {
          try {
            return await adapter.match(mode, transcript, choices);
          } catch {
            return null;
          }
        },
        generate: hostGenerate ? (prompt: string) => hostGenerate(session, prompt) : undefined,
        trace: (event: string, value?: string) => trace(event, value),
      };
    }

    function unclearChoices(options: TurnOptions): [string, string] {
      const text = setupText(language);
      if (options.unclearChoices) return options.unclearChoices;
      if (options.choices && options.choices.length >= 2) {
        return [String(options.choices[0].label), String(options.choices[1].label)];
      }
      return [text.yes, text.no];
    }

    async function askTurn(step: SetupStepId, question: string, options: TurnOptions = {}): Promise<TurnOutcome> {
      questionRead = false;
      let currentParts = makeParts(question, options, question);
      for (;;) {
        if (!isCurrent(run)) return { kind: "ended" };
        questionPreview = question;
        setPreview(question);
        const asked = await askPrompts(currentParts);
        if (asked.kind === "ended") return { kind: "ended" };
        const heard = asked.heard;
        if (options.numberPatch && heard.command !== "stop") {
          const number = parseNumberAnswer(heard.text);
          if (
            number !== null &&
            Number.isInteger(number) &&
            number >= options.numberPatch.min &&
            number <= options.numberPatch.max
          ) {
            const patch: SetupPatch = {};
            (patch as Record<string, unknown>)[options.numberPatch.key] = number;
            return { kind: "reply", reply: { kind: "patch", patch }, heard };
          }
        }
        const reply = await interpret(heard, step, interpretContext(question, options));
        if (!isCurrent(run)) return { kind: "ended" };
        if (reply.kind === "navigate") {
          if (reply.to === "cancel") return { kind: "action", action: "cancel" };
          if (reply.to === "back" || reply.to === "skip" || reply.to === "finish") {
            return { kind: "action", action: reply.to };
          }
          if (reply.to === "repeat") {
            currentParts = makeParts(question, options, question);
            continue;
          }
          if (reply.to === "help") {
            currentParts = makeParts(helpQuestion(step, language, question, engines), options, question);
            continue;
          }
        }
        if (reply.kind === "unclear") {
          unclearCount += 1;
          if (unclearCount >= 3) {
            await say(setupText(language).thirdUnclear, language);
            if (!isCurrent(run)) return { kind: "ended" };
            return { kind: "keep" };
          }
          const hint = unclearChoices(options);
          const text =
            unclearCount === 1
              ? fill(setupText(language).firstUnclear, { question })
              : fill(setupText(language).secondUnclear, { choiceA: hint[0], choiceB: hint[1] });
          currentParts = makeParts(text, options, question);
          continue;
        }
        if (reply.kind === "answer") {
          await say(reply.text, language, options.speakOverrides);
          if (!isCurrent(run)) return { kind: "ended" };
          currentParts = makeParts(question, options, question);
          continue;
        }
        return { kind: "reply", reply, heard };
      }
    }

    function mapAction(action: "back" | "skip" | "cancel" | "finish"): StepResult {
      if (action === "back") return "back";
      if (action === "cancel") return "cancelled";
      if (action === "finish") return "finish";
      return "next";
    }

    function markSettledForKeys(keys: string[]): void {
      for (const key of keys) namedKeys.add(key);
      if (keys.some((key) => ["inputDevice", "outputDevice", "audioSetup"].includes(key))) settled.add("sound");
      if (keys.some((key) => ["languages", "spokenLanguages", "sttEngine"].includes(key))) settled.add("main");
      if (keys.some((key) => voiceConfigKeys(voices).includes(key))) settled.add("voice");
      if (keys.includes("speed")) settled.add("pace");
      if (keys.some((key) => ["wakeWordEnabled", "wakeWord"].includes(key))) settled.add("activation");
      if (keys.includes("autoSend")) settled.add("sending");
      if (
        keys.some((key) =>
          [
            "silenceMs",
            "voiceModeTimeoutMinutes",
            "stopWhileSpeaking",
            "speechRewrite",
            "beepOnStart",
            "stopOnLock",
          ].includes(key),
        )
      ) {
        settled.add("extras");
      }
    }

    async function acknowledgePatch(patch: SetupPatch, base: VoiceConfig): Promise<SpeakOutcome> {
      const description = describePatch(language, patch, { devices, voices, engines, base });
      if (!description) return "ok";
      const text = `${nextAck()} ${description}`;
      return await say(text, language);
    }

    async function applyPatchWithAck(patch: SetupPatch): Promise<"ok" | "ended"> {
      if (!isCurrent(run)) return "ended";
      const base = effective();
      const plain: SetupPatch = {};
      const deviceKeys: Array<{ key: "inputDevice" | "outputDevice"; value: string }> = [];
      for (const key of setupPatchKeys(voices)) {
        if (!Object.prototype.hasOwnProperty.call(patch, key)) continue;
        const value = (patch as Record<string, unknown>)[key];
        if (key === "inputDevice" || key === "outputDevice") {
          const current = effective()[key];
          if (sameSettingValue(value, current)) continue;
          deviceKeys.push({ key, value: String(value) });
        } else {
          (plain as Record<string, unknown>)[key] = value;
        }
      }
      const plainKeys = Object.keys(plain);
      for (const key of plainKeys) setPending(key, (plain as Record<string, unknown>)[key]);
      if (plainKeys.length > 0) {
        markSettledForKeys(plainKeys);
        const ack = await acknowledgePatch(plain, base);
        if (ack === "ended") return "ended";
      }
      for (const item of deviceKeys) {
        const outcome = await trialDevice(item.key === "inputDevice" ? "input" : "output", item.value);
        if (outcome === "ended") return "ended";
      }
      return "ok";
    }

    async function trialDevice(kind: "input" | "output", value: string): Promise<"kept" | "reverted" | "ended"> {
      const text = setupText(language);
      const key = kind === "output" ? "outputDevice" : "inputDevice";
      const hadPending = hasPending(key);
      const previousPending = pendingValue(key);
      const previousEffective = effective()[key];
      setPending(key, value);
      const name = deviceDisplayName(kind, value, devices);
      const prompt = fill(kind === "output" ? text.soundTryOutput : text.soundTryMicrophone, { name });
      let accepted = false;
      for (let attempt = 0; attempt < 2; attempt += 1) {
        if (!isCurrent(run)) return "ended";
        const tried = await askTrial([{ text: prompt, lang: language }]);
        if (tried.kind === "ended") return "ended";
        if (tried.kind === "device_error" || tried.kind === "silence") continue;
        const reply = await interpret(
          tried.heard,
          "sound",
          interpretContext(prompt, { allowConfirm: true, unclearChoices: [text.yes, text.no] }),
        );
        if (!isCurrent(run)) return "ended";
        if (reply.kind === "yes" && tried.heard.uncertain !== true) {
          accepted = true;
          break;
        }
      }
      if (accepted) {
        markSettledForKeys([key]);
        return "kept";
      }
      if (hadPending) setPending(key, previousPending);
      else clearPending(key);
      const oldName = deviceDisplayName(kind, previousEffective, devices);
      const reverted = await say(fill(text.soundRevert, { old: oldName }), language);
      if (reverted === "ended") return "ended";
      return "reverted";
    }

    async function askLanguage(): Promise<SetupLanguage | "ended" | "cancelled"> {
      configured = configuredLanguages(saved);
      const text = setupText(language);
      if (!(configured.includes("fr") && configured.includes("en"))) {
        language = configured[0] === "en" ? "en" : "fr";
        languageKnown = true;
        return language;
      }
      language = configured[0] === "en" ? "en" : "fr";
      languageKnown = false;
      detail = "setup";
      const questionText = `${text.languageFrench} ${text.languageEnglish}`;
      questionPreview = questionText;
      setPreview(questionText);
      const parts: SpeakPart[] = [
        { text: text.languageFrench, lang: "fr" },
        { text: text.languageEnglish, lang: "en" },
      ];
      const asked = await askPrompts(parts);
      if (asked.kind === "ended") return "ended";
      const heard = asked.heard;
      if (heard.command === "stop") return "cancelled";
      const normalized = String(heard.text || "")
        .normalize("NFD")
        .replace(/\p{M}/gu, "")
        .toLowerCase();
      const namesFrench = /\b(francais|french)\b/.test(normalized);
      const namesEnglish = /\b(anglais|english)\b/.test(normalized);
      let chosen: SetupLanguage;
      if (namesFrench && !namesEnglish) chosen = "fr";
      else if (namesEnglish && !namesFrench) chosen = "en";
      else {
        const heardLanguage = String(heard.language || "").toLowerCase().slice(0, 2);
        if (heardLanguage === "fr" || heardLanguage === "en") chosen = heardLanguage;
        else chosen = configured[0] === "en" ? "en" : "fr";
      }
      language = chosen;
      languageKnown = true;
      return chosen;
    }

    async function askOpening(): Promise<"guide" | "patched" | "nothing" | "ended" | "cancelled"> {
      const text = setupText(language);
      questionPreview = text.opening;
      for (;;) {
        if (!isCurrent(run)) return "ended";
        setPreview(questionPreview);
        const asked = await askPrompts([{ text: text.opening, lang: language }]);
        if (asked.kind === "ended") return "ended";
        const heard = asked.heard;
        if (heard.command === "stop") return "cancelled";
        const normalized = String(heard.text || "")
          .normalize("NFD")
          .replace(/\p{M}/gu, "")
          .replace(/[^a-z0-9]+/g, " ")
          .trim()
          .toLowerCase();
        if (normalized === "rien" || normalized === "nothing") return "nothing";
        if (normalized === "guide moi" || normalized === "guide me") return "guide";
        const reply = await interpret(
          heard,
          "sound",
          interpretContext(text.opening, { allowConfirm: true, unclearChoices: [text.yes, text.no] }),
        );
        if (!isCurrent(run)) return "ended";
        if (reply.kind === "navigate") {
          if (reply.to === "cancel") return "cancelled";
          if (reply.to === "help") {
            const help = `${helpQuestion("sound", language, text.opening, engines)}`;
            const said = await say(help, language);
            if (said === "ended") return "ended";
            continue;
          }
          continue;
        }
        if (reply.kind === "answer") {
          const said = await say(reply.text, language);
          if (said === "ended") return "ended";
          continue;
        }
        if (reply.kind === "patch") {
          const applied = await applyPatchWithAck(reply.patch);
          if (applied === "ended") return "ended";
          await say(text.openingPatchContinue, language);
          if (!isCurrent(run)) return "ended";
          return "patched";
        }
        if (reply.kind === "unclear" || reply.kind === "yes" || reply.kind === "no" || reply.kind === "choice") {
          return "guide";
        }
        return "guide";
      }
    }

    async function askVoiceKeep(voiceLanguage: SetupLanguage): Promise<TurnOutcome> {
      const text = setupText(language);
      const current = currentVoice(effective(), voiceLanguage, voices);
      const question = fill(text.voiceAsk, { name: current.name });
      return await askTurn("voice", question, {
        allowConfirm: true,
        choices: null,
        unclearChoices: [text.yes, text.no],
      });
    }

    async function chooseFromKind(voiceLanguage: SetupLanguage): Promise<
      | { kind: "chosen"; value: string; name: string }
      | { kind: "ended" }
      | { kind: "cancelled" }
      | { kind: "back" }
      | { kind: "skip" }
      | { kind: "finish" }
      | { kind: "keep" }
    > {
      const text = setupText(language);
      const kindTurn = await askTurn("voice", text.voiceKindQuestion, {
        choices: voiceKindChoices(language),
        allowConfirm: false,
      });
      if (kindTurn.kind === "ended") return { kind: "ended" };
      if (kindTurn.kind === "keep") return { kind: "keep" };
      if (kindTurn.kind === "action") {
        if (kindTurn.action === "cancel") return { kind: "cancelled" };
        if (kindTurn.action === "back") return { kind: "back" };
        if (kindTurn.action === "finish") return { kind: "finish" };
        return { kind: "skip" };
      }
      let gender = "";
      if (kindTurn.reply.kind === "choice") gender = String(kindTurn.reply.option.value || "");
      else if (kindTurn.reply.kind === "patch") {
        const key = voiceKeyForLanguage(voiceLanguage, voices);
        const value = (kindTurn.reply.patch as Record<string, unknown>)[key];
        if (typeof value === "string" && voicesForLanguage(voiceLanguage, voices).some((v) => v.value === value)) {
          const applied = await applyPatchWithAck(kindTurn.reply.patch);
          if (applied === "ended") return { kind: "ended" };
          return { kind: "chosen", value, name: voiceName(voiceLanguage, value, voices) };
        }
        const applied = await applyPatchWithAck(kindTurn.reply.patch);
        if (applied === "ended") return { kind: "ended" };
      }
      let list = voicesForLanguage(voiceLanguage, voices);
      if (gender === "female" || gender === "male") {
        const filtered = list.filter((voice) => voice.gender === gender);
        if (filtered.length > 0) list = filtered;
      }
      if (list.length === 0) return { kind: "skip" };
      const groups: Array<typeof list> = [];
      for (let start = 0; start < list.length; start += 3) groups.push(list.slice(start, start + 3));
      let groupIndex = 0;
      for (;;) {
        if (!isCurrent(run)) return { kind: "ended" };
        const group = groups[groupIndex % groups.length];
        for (const voice of group) {
          const sample = fill(setupText(voiceLanguage).voiceSample, { name: voice.name });
          const said = await say(sample, voiceLanguage, {
            [voiceKeyForLanguage(voiceLanguage, voices)]: voice.value,
          } as Partial<VoiceConfig>);
          if (said === "ended") return { kind: "ended" };
          if (said === "interrupted") break;
        }
        if (!isCurrent(run)) return { kind: "ended" };
        const currentMain = currentVoice(effective(), language, voices);
        const chooseText = text.voiceChoose;
        const voiceChoices: VoiceOptionList = group.map((voice) => ({
          label: voice.name,
          value: voice.value,
          aliases: [voice.value],
        }));
        voiceChoices.push({ label: text.next, value: "__next__", aliases: ["suivant", "suivante", "next"] });
        const chooseTurn = await askTurn("voice", chooseText, {
          choices: voiceChoices,
          allowConfirm: false,
          speakOverrides: { [voiceKeyForLanguage(language, voices)]: currentMain.value } as Partial<VoiceConfig>,
          unclearChoices: [group[0].name, text.next],
        });
        if (chooseTurn.kind === "ended") return { kind: "ended" };
        if (chooseTurn.kind === "keep") return { kind: "keep" };
        if (chooseTurn.kind === "action") {
          if (chooseTurn.action === "cancel") return { kind: "cancelled" };
          if (chooseTurn.action === "back") return { kind: "back" };
          if (chooseTurn.action === "finish") return { kind: "finish" };
          return { kind: "skip" };
        }
        if (chooseTurn.reply.kind === "choice") {
          const value = String(chooseTurn.reply.option.value || "");
          if (value === "__next__") {
            groupIndex = (groupIndex + 1) % groups.length;
            continue;
          }
          return { kind: "chosen", value, name: voiceName(voiceLanguage, value, voices) };
        }
        if (chooseTurn.reply.kind === "patch") {
          const key = voiceKeyForLanguage(voiceLanguage, voices);
          const value = (chooseTurn.reply.patch as Record<string, unknown>)[key];
          if (typeof value === "string" && voicesForLanguage(voiceLanguage, voices).some((v) => v.value === value)) {
            const applied = await applyPatchWithAck(chooseTurn.reply.patch);
            if (applied === "ended") return { kind: "ended" };
            return { kind: "chosen", value, name: voiceName(voiceLanguage, value, voices) };
          }
          const applied = await applyPatchWithAck(chooseTurn.reply.patch);
          if (applied === "ended") return { kind: "ended" };
          continue;
        }
        continue;
      }
    }

    async function confirmChosenVoice(voiceLanguage: SetupLanguage, value: string): Promise<"ok" | "ended"> {
      const text = setupText(voiceLanguage);
      const name = voiceName(voiceLanguage, value, voices);
      const said = await say(fill(text.voiceChosen, { name }), voiceLanguage, {
        [voiceKeyForLanguage(voiceLanguage, voices)]: value,
      } as Partial<VoiceConfig>);
      return said === "ended" ? "ended" : "ok";
    }

    async function applyVoicePatchIfPresent(patch: SetupPatch, voiceLanguage: SetupLanguage): Promise<false | "applied" | "ended"> {
      const key = voiceKeyForLanguage(voiceLanguage, voices);
      if (!key) return false;
      const value = (patch as Record<string, unknown>)[key];
      if (typeof value === "string" && voicesForLanguage(voiceLanguage, voices).some((v) => v.value === value)) {
        const rest: SetupPatch = { ...patch };
        delete (rest as Record<string, unknown>)[key];
        const base = effective();
        setPending(key, value);
        if (Object.keys(rest).length > 0) {
          for (const restKey of Object.keys(rest)) setPending(restKey, (rest as Record<string, unknown>)[restKey]);
          markSettledForKeys(Object.keys(patch));
          const description = describePatch(language, patch, { devices, voices, engines, base });
          const said = await say(`${nextAck()} ${description}`, language);
          if (said === "ended") return "ended";
        } else {
          markSettledForKeys([key]);
          const said = await say(`${nextAck()} ${describePatch(language, patch, { devices, voices, engines, base })}`, language);
          if (said === "ended") return "ended";
        }
        return "applied";
      }
      return false;
    }

    async function runSound(): Promise<StepResult> {
      const text = setupText(language);
      const config = effective();
      const outputName = deviceDisplayName("output", config.outputDevice, devices);
      const inputName = deviceDisplayName("input", config.inputDevice, devices);
      const ask = fill(text.soundAsk, { output: outputName, input: inputName });
      const keep = await askTurn("sound", ask, { allowConfirm: true, unclearChoices: [text.yes, text.no] });
      if (keep.kind === "ended") return "ended";
      if (keep.kind === "keep") return "next";
      if (keep.kind === "action") return mapAction(keep.action);
      if (keep.reply.kind === "yes") return "next";
      if (keep.reply.kind === "patch" || keep.reply.kind === "no") {
        const patch = keep.reply.kind === "patch" ? keep.reply.patch : keep.reply.patch;
        if (Object.keys(patch).length > 0) {
          const applied = await applyPatchWithAck(patch);
          return applied === "ended" ? "ended" : "next";
        }
        if (keep.reply.kind === "patch") return "next";
      }
      let target = "";
      for (;;) {
        const what = await askTurn("sound", text.soundWhat, {
          choices: soundTargetChoices(language),
          allowConfirm: false,
        });
        if (what.kind === "ended") return "ended";
        if (what.kind === "keep") return "next";
        if (what.kind === "action") return mapAction(what.action);
        if (what.reply.kind === "choice") {
          target = String(what.reply.option.value || "");
          break;
        }
        if (what.reply.kind === "patch") {
          const applied = await applyPatchWithAck(what.reply.patch);
          return applied === "ended" ? "ended" : "next";
        }
        continue;
      }
      const kind = target === "microphone" ? "input" : "output";
      const all = ((kind === "input" ? devices.inputs : devices.outputs) || []).filter((device) => device && device.name);
      if (all.length === 0) return "next";
      const groups: Array<typeof all> = [];
      for (let start = 0; start < all.length; start += 3) groups.push(all.slice(start, start + 3));
      let groupIndex = 0;
      for (;;) {
        if (!isCurrent(run)) return "ended";
        const group = groups[groupIndex % groups.length];
        const names = group.map((device) => deviceName(device.name));
        const chooseQuestion =
          soundChooseQuestion(language, names) + (all.length > 3 ? ` ${text.soundMore}` : "");
        const choices: VoiceOptionList = group.map((device) => ({
          label: deviceName(device.name),
          value: device.name,
          aliases: [device.name],
        }));
        choices.push({ label: text.next, value: "__next__", aliases: ["suivant", "suivante", "next"] });
        const picked = await askTurn("sound", chooseQuestion, {
          choices,
          allowConfirm: false,
          unclearChoices: [names[0] || text.next, text.next],
        });
        if (picked.kind === "ended") return "ended";
        if (picked.kind === "keep") return "next";
        if (picked.kind === "action") return mapAction(picked.action);
        if (picked.reply.kind === "choice") {
          const value = String(picked.reply.option.value || "");
          if (value === "__next__") {
            groupIndex = (groupIndex + 1) % groups.length;
            continue;
          }
          const key = kind === "input" ? "inputDevice" : "outputDevice";
          if (sameSettingValue(value, effective()[key])) return "next";
          const tried = await trialDevice(kind, value);
          return tried === "ended" ? "ended" : "next";
        }
        if (picked.reply.kind === "patch") {
          const applied = await applyPatchWithAck(picked.reply.patch);
          return applied === "ended" ? "ended" : "next";
        }
        continue;
      }
    }

    async function runEngineChoice(spokenLanguages: string[] = []): Promise<StepResult> {
      if (!engines || !healthKnown) return "next";
      const choices = sttEngineChoices(language, engines, spokenLanguages);
      if (choices.length < 2) return "next";
      const text = setupText(language, engines);
      const turn = await askTurn("main", text.engineAsk, {
        choices,
        allowConfirm: false,
        unclearChoices: [String(choices[0].label), String(choices[1].label)],
      });
      if (turn.kind === "ended") return "ended";
      if (turn.kind === "keep") return "next";
      if (turn.kind === "action") return mapAction(turn.action);
      if (turn.reply.kind === "choice") {
        const value = String(turn.reply.option.value || "");
        if (!choices.some((choice) => choice.value === value)) return "next";
        const active = engines.stt && typeof engines.stt.active === "string" ? engines.stt.active : "";
        if (sameSettingValue(value, effective().sttEngine || active)) return "next";
        const base = effective();
        setPending("sttEngine", value);
        markSettledForKeys(["sttEngine"]);
        const ack = await acknowledgePatch({ sttEngine: value } as SetupPatch, base);
        if (ack === "ended") return "ended";
        return "next";
      }
      if (turn.reply.kind === "patch" || turn.reply.kind === "no") {
        if (Object.keys(turn.reply.patch).length > 0) {
          const applied = await applyPatchWithAck(turn.reply.patch);
          return applied === "ended" ? "ended" : "next";
        }
      }
      return "next";
    }

    async function runMain(): Promise<StepResult> {
      const text = setupText(language);
      const choices = spokenLanguageChoices(language, engines);
      const turn = await askTurn("main", text.mainAsk, {
        choices,
        allowConfirm: false,
        unclearChoices: [String(choices[0].label), String(choices[1].label)],
      });
      if (turn.kind === "ended") return "ended";
      if (turn.kind === "keep") return "next";
      if (turn.kind === "action") return mapAction(turn.action);
      if (turn.reply.kind === "choice") {
        const spokenLanguages = spokenLanguagesForChoice(turn.reply.option.value, language);
        const base = effective();
        setPending("spokenLanguages", spokenLanguages);
        markSettledForKeys(["spokenLanguages"]);
        const ack = await acknowledgePatch({ spokenLanguages } as SetupPatch, base);
        if (ack === "ended") return "ended";
        return await runEngineChoice(spokenLanguages);
      }
      if (turn.reply.kind === "patch" || turn.reply.kind === "no") {
        if (Object.keys(turn.reply.patch).length > 0) {
          const applied = await applyPatchWithAck(turn.reply.patch);
          return applied === "ended" ? "ended" : "next";
        }
      }
      return "next";
    }

    async function testPhrase(phraseValue: string, display: string): Promise<"ok" | "keep" | "ended" | "cancelled" | "back" | "finish"> {
      const text = setupText(language);
      const option: VoiceOption = {
        label: display,
        value: phraseValue,
        aliases: voiceWakeAliases(voices, display),
      };
      for (let attempt = 0; attempt < 2; attempt += 1) {
        if (!isCurrent(run)) return "ended";
        const prompt = fill(text.activationTry, { wake: display });
        const tried = await askTrial([{ text: prompt, lang: language }]);
        if (tried.kind === "ended") return "ended";
        if (tried.kind === "device_error" || tried.kind === "silence") continue;
        let matched = false;
        try {
          const reply = await adapter.match("exact", tried.heard.text || "", [option]);
          matched = Boolean(reply && reply.matched);
        } catch {
          matched = false;
        }
        if (!isCurrent(run)) return "ended";
        if (matched) {
          const said = await say(text.activationWorked, language);
          return said === "ended" ? "ended" : "ok";
        }
      }
      const mainLanguage = configuredLanguages(effective())[0] || language;
      const autoName = voiceName(mainLanguage, effective()[voiceKeyForLanguage(mainLanguage, voices)], voices);
      const failedQuestion = fill(text.activationFailed, { auto: autoName });
      const answer = await askTurn("activation", failedQuestion, {
        allowConfirm: true,
        unclearChoices: [text.yes, text.no],
      });
      if (answer.kind === "ended") return "ended";
      if (answer.kind === "action") {
        if (answer.action === "cancel") return "cancelled";
        if (answer.action === "back") return "back";
        if (answer.action === "finish") return "finish";
        return "keep";
      }
      if (answer.kind === "keep") return "keep";
      if (answer.reply.kind === "yes") {
        const base = effective();
        setPending("wakeWordEnabled", true);
        setPending("wakeWord", "auto");
        markSettledForKeys(["wakeWordEnabled", "wakeWord"]);
        const ack = await acknowledgePatch({ wakeWordEnabled: true, wakeWord: "auto" } as SetupPatch, base);
        return ack === "ended" ? "ended" : "ok";
      }
      return "keep";
    }

    async function askNewPhrase(): Promise<{ kind: "phrase"; value: string } | { kind: "keep" } | { kind: "ended" } | { kind: "cancelled" } | { kind: "back" } | { kind: "finish" }> {
      const text = setupText(language);
      const question = text.activationNewPhrase;
      let parts: SpeakPart[] = [{ text: question, lang: language }];
      for (;;) {
        if (!isCurrent(run)) return { kind: "ended" };
        questionPreview = question;
        setPreview(question);
        const asked = await askPrompts(parts);
        if (asked.kind === "ended") return { kind: "ended" };
        const heard = asked.heard;
        if (heard.command === "stop") return { kind: "cancelled" };
        const cleaned = String(heard.text || "")
          .trim()
          .replace(/[.!?…]+$/g, "")
          .trim();
        if (isValidWakePhrase(cleaned)) return { kind: "phrase", value: cleaned };
        const reply = await interpret(heard, "activation", interpretContext(question, { allowConfirm: false }));
        if (!isCurrent(run)) return { kind: "ended" };
        if (reply.kind === "navigate") {
          if (reply.to === "cancel") return { kind: "cancelled" };
          if (reply.to === "back") return { kind: "back" };
          if (reply.to === "finish") return { kind: "finish" };
          if (reply.to === "skip") return { kind: "keep" };
          parts = reply.to === "help" ? [{ text: helpQuestion("activation", language, question, engines), lang: language }] : [{ text: question, lang: language }];
          continue;
        }
        if (reply.kind === "answer") {
          const said = await say(reply.text, language);
          if (said === "ended") return { kind: "ended" };
          parts = [{ text: question, lang: language }];
          continue;
        }
        if (reply.kind === "patch") {
          const value = (reply.patch as Record<string, unknown>).wakeWord;
          if (typeof value === "string" && isValidWakePhrase(value)) return { kind: "phrase", value };
        }
        unclearCount += 1;
        if (unclearCount >= 3) {
          await say(text.thirdUnclear, language);
          if (!isCurrent(run)) return { kind: "ended" };
          return { kind: "keep" };
        }
        parts = [
          {
            text:
              unclearCount === 1
                ? fill(text.firstUnclear, { question })
                : fill(text.secondUnclear, { choiceA: text.next, choiceB: text.no }),
            lang: language,
          },
        ];
      }
    }

    async function runActivation(): Promise<StepResult> {
      const text = setupText(language);
      if (recommendWakeWord(effective(), devices)) {
        const said = await say(text.activationSpeakers, language);
        if (said === "ended") return "ended";
      }
      const wake = activeWakePhrase(effective(), voices);
      const turn = await askTurn("activation", fill(text.activationAsk, { wake }), {
        choices: activationChoices(language, wake),
        allowConfirm: false,
      });
      if (turn.kind === "ended") return "ended";
      if (turn.kind === "keep") return "next";
      if (turn.kind === "action") return mapAction(turn.action);
      let chooseWake = false;
      if (turn.reply.kind === "choice") {
        const value = String(turn.reply.option.value || "");
        if (value === "continuous") {
          const base = effective();
          setPending("wakeWordEnabled", false);
          markSettledForKeys(["wakeWordEnabled"]);
          const ack = await acknowledgePatch({ wakeWordEnabled: false } as SetupPatch, base);
          return ack === "ended" ? "ended" : "next";
        }
        chooseWake = true;
      } else if (turn.reply.kind === "patch" || turn.reply.kind === "no") {
        if (Object.keys(turn.reply.patch).length > 0) {
          const applied = await applyPatchWithAck(turn.reply.patch);
          return applied === "ended" ? "ended" : "next";
        }
        return "next";
      } else if (turn.reply.kind === "yes") {
        chooseWake = true;
      }
      if (!chooseWake) return "next";
      const keepWake = activeWakePhrase(effective(), voices);
      const keepQuestion = fill(text.activationPhrase, { wake: keepWake });
      const phraseTurn = await askTurn("activation", keepQuestion, {
        allowConfirm: true,
        unclearChoices: [text.yes, text.no],
      });
      if (phraseTurn.kind === "ended") return "ended";
      if (phraseTurn.kind === "keep") return "next";
      if (phraseTurn.kind === "action") return mapAction(phraseTurn.action);
      let phraseValue = typeof effective().wakeWord === "string" && effective().wakeWord ? String(effective().wakeWord) : "auto";
      let display = activeWakePhrase(effective(), voices);
      let shouldTest = true;
      if (phraseTurn.reply.kind === "patch" || phraseTurn.reply.kind === "no") {
        const patch = phraseTurn.reply.patch;
        if (typeof (patch as Record<string, unknown>).wakeWord === "string") {
          phraseValue = String((patch as Record<string, unknown>).wakeWord);
          display = phraseValue === "auto" ? activeWakePhrase({ ...effective(), wakeWord: "auto" }, voices) : phraseValue;
          const rest: SetupPatch = { ...patch };
          delete (rest as Record<string, unknown>).wakeWord;
          if (Object.keys(rest).length > 0) {
            const applied = await applyPatchWithAck(rest);
            if (applied === "ended") return "ended";
          }
        } else if (Object.keys(patch).length > 0) {
          const applied = await applyPatchWithAck(patch);
          if (applied === "ended") return "ended";
          return "next";
        } else if (phraseTurn.reply.kind === "no") {
          const fresh = await askNewPhrase();
          if (fresh.kind === "ended") return "ended";
          if (fresh.kind === "cancelled") return "cancelled";
          if (fresh.kind === "back") return "back";
          if (fresh.kind === "finish") return "finish";
          if (fresh.kind === "keep") return "next";
          phraseValue = fresh.value;
          display = fresh.value;
        }
      } else if (phraseTurn.reply.kind === "yes") {
        // keep current phrase
      } else if (phraseTurn.reply.kind === "choice") {
        shouldTest = false;
      }
      if (!shouldTest) return "next";
      const tested = await testPhrase(phraseValue, display);
      if (tested === "ended") return "ended";
      if (tested === "cancelled") return "cancelled";
      if (tested === "back") return "back";
      if (tested === "finish") return "finish";
      if (tested === "keep") return "next";
      const base = effective();
      setPending("wakeWordEnabled", true);
      if (phraseValue !== "auto" && phraseValue !== base.wakeWord) setPending("wakeWord", phraseValue);
      markSettledForKeys(["wakeWordEnabled"]);
      if (hasPending("wakeWord")) markSettledForKeys(["wakeWord"]);
      return "next";
    }

    async function runSending(): Promise<StepResult> {
      const text = setupText(language);
      const turn = await askTurn("sending", text.sendingAsk, {
        choices: sendingChoices(language),
        allowConfirm: false,
      });
      if (turn.kind === "ended") return "ended";
      if (turn.kind === "keep") return "next";
      if (turn.kind === "action") return mapAction(turn.action);
      if (turn.reply.kind === "choice") {
        const value = String(turn.reply.option.value || "");
        const autoSend = value === "direct";
        const base = effective();
        setPending("autoSend", autoSend);
        markSettledForKeys(["autoSend"]);
        const ack = await acknowledgePatch({ autoSend } as SetupPatch, base);
        return ack === "ended" ? "ended" : "next";
      }
      if (turn.reply.kind === "patch" || turn.reply.kind === "no") {
        if (Object.keys(turn.reply.patch).length > 0) {
          const applied = await applyPatchWithAck(turn.reply.patch);
          return applied === "ended" ? "ended" : "next";
        }
      }
      return "next";
    }

    async function runExtras(): Promise<StepResult> {
      const text = setupText(language);
      const overview = await askTurn("extras", text.extrasAsk, {
        allowConfirm: true,
        unclearChoices: [text.yes, text.no],
      });
      if (overview.kind === "ended") return "ended";
      if (overview.kind === "keep") return "next";
      if (overview.kind === "action") return mapAction(overview.action);
      if (overview.reply.kind === "no") return "next";
      if (overview.reply.kind === "patch") {
        const applied = await applyPatchWithAck(overview.reply.patch);
        if (applied === "ended") return "ended";
        return "next";
      }
      if (overview.reply.kind === "choice" || overview.reply.kind === "yes") {
        // continue to the extras list
      } else {
        return "next";
      }
      const boolKeys: Array<{ key: string; question: string }> = [
        { key: "stopWhileSpeaking", question: text.extrasStopWhileSpeaking },
        { key: "speechRewrite", question: text.extrasSpeechRewrite },
        { key: "beepOnStart", question: text.extrasBeep },
        { key: "stopOnLock", question: text.extrasStopOnLock },
      ];
      const items: Array<{ key: string; kind: "silence" | "timeout" | "bool"; question: string }> = [
        { key: "silenceMs", kind: "silence", question: "" },
        { key: "voiceModeTimeoutMinutes", kind: "timeout", question: "" },
        ...boolKeys.map((item) => ({ key: item.key, kind: "bool" as const, question: item.question })),
      ];
      for (const item of items) {
        if (!isCurrent(run)) return "ended";
        if (namedKeys.has(item.key)) continue;
        if (item.kind === "silence") {
          const current = Number(effective().silenceMs ?? 1200);
          const question = fill(text.extrasSilence, { s: String(current / 1000) });
          const turn = await askTurn("extras", question, {
            allowConfirm: true,
            unclearChoices: [text.yes, text.no],
          });
          if (turn.kind === "ended") return "ended";
          if (turn.kind === "keep") continue;
          if (turn.kind === "action") {
            if (turn.action === "cancel") return "cancelled";
            if (turn.action === "back") return "back";
            if (turn.action === "finish") return "finish";
            continue;
          }
          if (turn.reply.kind === "patch" || turn.reply.kind === "no") {
            if (Object.keys(turn.reply.patch).length > 0) {
              const applied = await applyPatchWithAck(turn.reply.patch);
              if (applied === "ended") return "ended";
            }
          }
          continue;
        }
        if (item.kind === "timeout") {
          const current = Number(effective().voiceModeTimeoutMinutes ?? 15);
          const question = current === 0 ? text.extrasTimeoutNever : fill(text.extrasTimeout, { n: current });
          const turn = await askTurn("extras", question, {
            allowConfirm: true,
            unclearChoices: [text.yes, text.no],
          });
          if (turn.kind === "ended") return "ended";
          if (turn.kind === "keep") continue;
          if (turn.kind === "action") {
            if (turn.action === "cancel") return "cancelled";
            if (turn.action === "back") return "back";
            if (turn.action === "finish") return "finish";
            continue;
          }
          if (turn.reply.kind === "yes") continue;
          if (turn.reply.kind === "patch" || turn.reply.kind === "no") {
            const patch = turn.reply.patch;
            if (Object.keys(patch).length > 0) {
              const applied = await applyPatchWithAck(patch);
              if (applied === "ended") return "ended";
              continue;
            }
            const minutes = await askTurn("extras", text.extrasTimeoutHowMany, {
              allowConfirm: false,
              numberPatch: { key: "voiceModeTimeoutMinutes", min: 0, max: 240 },
              unclearChoices: ["15", "30"],
            });
            if (minutes.kind === "ended") return "ended";
            if (minutes.kind === "keep") continue;
            if (minutes.kind === "action") {
              if (minutes.action === "cancel") return "cancelled";
              if (minutes.action === "back") return "back";
              if (minutes.action === "finish") return "finish";
              continue;
            }
            if (minutes.reply.kind === "patch" || minutes.reply.kind === "no") {
              if (Object.keys(minutes.reply.patch).length > 0) {
                const applied = await applyPatchWithAck(minutes.reply.patch);
                if (applied === "ended") return "ended";
              }
            }
          }
          continue;
        }
        const turn = await askTurn("extras", item.question, {
          allowConfirm: true,
          unclearChoices: [text.yes, text.no],
        });
        if (turn.kind === "ended") return "ended";
        if (turn.kind === "keep") continue;
        if (turn.kind === "action") {
          if (turn.action === "cancel") return "cancelled";
          if (turn.action === "back") return "back";
          if (turn.action === "finish") return "finish";
          continue;
        }
        if (turn.reply.kind === "yes" || turn.reply.kind === "no") {
          const patch: SetupPatch = {};
          const value = turn.reply.kind === "yes";
          (patch as Record<string, unknown>)[item.key] = value;
          if (turn.reply.kind === "no" && Object.keys(turn.reply.patch).length > 0) {
            const applied = await applyPatchWithAck(turn.reply.patch);
            if (applied === "ended") return "ended";
            continue;
          }
          const base = effective();
          setPending(item.key, value);
          markSettledForKeys([item.key]);
          const ack = await acknowledgePatch(patch, base);
          if (ack === "ended") return "ended";
          continue;
        }
        if (turn.reply.kind === "patch") {
          const applied = await applyPatchWithAck(turn.reply.patch);
          if (applied === "ended") return "ended";
        }
      }
      return "next";
    }

    // "more": the user asked for another change, which needs its own recap and its own yes.
    async function askStartTalkingAfterSave(): Promise<SetupOutcome | "more"> {
      const text = setupText(language);
      unclearCount = 0;
      for (;;) {
        // A yes opens the microphone for voice mode, so a model yes is unclear here, as at the recap.
        const turn = await askTurn("extras", text.saved, {
          allowConfirm: true,
          atRecap: true,
          unclearChoices: [text.yes, text.no],
        });
        if (turn.kind === "ended") return "saved";
        if (turn.kind === "reply" && turn.reply.kind === "yes") {
          if (turn.heard.uncertain !== true) return "saved-voice";
          trace("setup-uncertain-yes", "");
          continue;
        }
        if (turn.kind === "reply" && (turn.reply.kind === "no" || turn.reply.kind === "patch")) {
          if (Object.keys(turn.reply.patch).length > 0) {
            return (await applyPatchWithAck(turn.reply.patch)) === "ended" ? "saved" : "more";
          }
        }
        await say(text.end, language);
        return "saved";
      }
    }

    async function runRecap(): Promise<SetupOutcome> {
      const outcome = await recapAndSave();
      // An earlier save in this run stays, whatever happened to a later change.
      return settingsSaved && outcome !== "saved-voice" ? "saved" : outcome;
    }

    async function recapAndSave(): Promise<SetupOutcome> {
      const text = setupText(language);
      detail = "setup recap";
      unclearCount = 0;
      for (;;) {
        if (!isCurrent(run)) return "ended";
        const changedKeys = setupPatchKeys(voices).filter(
          (key) => hasPending(key) && !sameSettingValue(pendingValue(key), (saved as Record<string, unknown>)[key]),
        );
        if (changedKeys.length === 0) {
          await say(settingsSaved ? text.end : text.nothingChanged, language);
          return "ended";
        }
        const changes = changedKeys.map((key) =>
          describeSetting(language, key, pendingValue(key), { devices, voices, engines, base: saved }),
        );
        const eff = effective();
        const savedWake = activeWakePhrase(saved, voices);
        const nextWake = activeWakePhrase(eff, voices);
        const voiceOrLanguageChanged = changedKeys.some(
          (key) => voiceConfigKeys(voices).includes(key) || key === "languages",
        );
        if (
          voiceOrLanguageChanged &&
          eff.wakeWordEnabled === true &&
          !sameSettingValue(savedWake, nextWake) &&
          !changedKeys.includes("wakeWord")
        ) {
          changes.push(fill(text.wakePhraseNow, { wake: nextWake }));
        }
        const recapQuestion = recapText(language, changes);
        const turn = await askTurn("extras", recapQuestion, {
          allowConfirm: true,
          atRecap: true,
          unclearChoices: [text.yes, text.no],
        });
        if (turn.kind === "ended") return "ended";
        if (turn.kind === "keep") return "ended";
        if (turn.kind === "action") {
          if (turn.action === "cancel") {
            await say(settingsSaved ? text.stoppedAfterSave : text.cancelled, language);
            return "cancelled";
          }
          continue;
        }
        const reply = turn.reply;
        if (reply.kind === "yes") {
          if (turn.heard.uncertain !== false) {
            trace("setup-uncertain-yes", "");
            continue;
          }
          if (!questionRead) {
            // The recap was interrupted or cut, so this yes cannot cover all of it. Read it again.
            trace("setup-unread-yes", "");
            continue;
          }
          const patchToSave: SetupPatch = {};
          const livePatch: SetupPatch = {};
          const startupPatch: SetupPatch = {};
          for (const key of changedKeys) {
            (patchToSave as Record<string, unknown>)[key] = pendingValue(key);
            if (key === "sttEngine") {
              (startupPatch as Record<string, unknown>)[key] = pendingValue(key);
            } else {
              (livePatch as Record<string, unknown>)[key] = pendingValue(key);
            }
          }
          let savedResult: VoiceConfig = {};
          let failed = false;
          let saveThrew = false;
          let readBackOk = false;
          let restartRequired = Object.keys(startupPatch).length > 0;
          const mismatchNames = (): string[] => {
            const mismatched: string[] = [];
            for (const key of Object.keys(patchToSave)) {
              const returned = (savedResult as Record<string, unknown>)[key];
              if (!sameSettingValue(returned, (patchToSave as Record<string, unknown>)[key])) mismatched.push(key);
            }
            return mismatched;
          };
          try {
            if (typeof host!.saveConfigTransaction === "function") {
              const reply = await host!.saveConfigTransaction(livePatch, startupPatch);
              savedResult = (reply && reply.config) || {};
              restartRequired = Boolean(reply && reply.restart_required === true);
            } else {
              if (Object.keys(livePatch).length > 0) {
                savedResult = { ...savedResult, ...((await host!.saveConfig(livePatch)) || {}) };
              }
              if (Object.keys(startupPatch).length > 0) {
                if (typeof host!.saveStartupConfig !== "function") {
                  throw new Error("startup config save is unavailable");
                }
                savedResult = { ...savedResult, ...((await host!.saveStartupConfig(startupPatch)) || {}) };
              }
            }
          } catch (error) {
            if (!isCurrent(run)) return "ended";
            saveThrew = true;
            trace("setup-save-fail", errorText(error));
            try {
              const current = await host!.readConfig();
              if (current && typeof current === "object") {
                savedResult = current;
                readBackOk = true;
              }
            } catch (readError) {
              trace("setup-save-readback-fail", errorText(readError));
            }
          }
          if (!isCurrent(run)) return "ended";
          const mismatched = mismatchNames();
          if (mismatched.length > 0 && saveThrew && !readBackOk) {
            await say(text.saveUnknown, language);
            return "ended";
          }
          if (mismatched.length > 0) {
            const matchedCount = Object.keys(patchToSave).length - mismatched.length;
            if (saveThrew && readBackOk && matchedCount === 0) {
              failed = true;
            } else {
              if (matchedCount > 0) settingsSaved = true;
              const names = mismatched.map((key) => settingLabel(language, key, voices)).join(", ");
              await say(fill(text.mismatch, { settings: names }), language);
              return "ended";
            }
          }
          if (failed) {
            await say(text.saveFailed, language);
            return "ended";
          }
          if (mismatched.length === 0) settingsSaved = true;
          saved = { ...saved, ...savedResult };
          pending = {};
          if (restartRequired) {
            const note = await say(text.restartRequired, language);
            if (note === "ended") return "ended";
          }
          const next = await askStartTalkingAfterSave();
          if (next !== "more") return next;
          unclearCount = 0;
          continue;
        }
        if (reply.kind === "patch") {
          const applied = await applyPatchWithAck(reply.patch);
          if (applied === "ended") return "ended";
          continue;
        }
        if (reply.kind === "no") {
          if (Object.keys(reply.patch).length > 0) {
            const applied = await applyPatchWithAck(reply.patch);
            if (applied === "ended") return "ended";
            continue;
          }
          const modify = await askTurn("extras", text.recapNo, {
            allowConfirm: false,
            atRecap: true,
            unclearChoices: [text.no, text.next],
          });
          if (modify.kind === "ended") return "ended";
          if (modify.kind === "keep") return "ended";
          if (modify.kind === "action") {
            if (modify.action === "cancel") {
              await say(settingsSaved ? text.stoppedAfterSave : text.cancelled, language);
              return "cancelled";
            }
            continue;
          }
          if (modify.reply.kind === "patch" || modify.reply.kind === "no") {
            if (Object.keys(modify.reply.patch).length > 0) {
              const applied = await applyPatchWithAck(modify.reply.patch);
              if (applied === "ended") return "ended";
            }
          }
          continue;
        }
        continue;
      }
    }

    async function runPace(): Promise<StepResult> {
      const text = setupText(language);
      let question = text.paceAsk;
      for (;;) {
        if (!isCurrent(run)) return "ended";
        const turn = await askTurn("pace", question, {
          allowConfirm: true,
          unclearChoices: [text.yes, text.no],
        });
        if (turn.kind === "ended") return "ended";
        if (turn.kind === "keep") return "next";
        if (turn.kind === "action") return mapAction(turn.action);
        if (turn.reply.kind === "yes") return "next";
        if (turn.reply.kind === "no") {
          if (Object.keys(turn.reply.patch).length > 0) {
            const applied = await applyPatchWithAck(turn.reply.patch);
            return applied === "ended" ? "ended" : "next";
          }
          return "next";
        }
        if (turn.reply.kind === "patch") {
          const patch = turn.reply.patch;
          const hasSpeed = Object.prototype.hasOwnProperty.call(patch, "speed");
          const rest: SetupPatch = { ...patch };
          if (hasSpeed) delete (rest as Record<string, unknown>).speed;
          if (Object.keys(rest).length > 0) {
            const applied = await applyPatchWithAck(rest);
            if (applied === "ended") return "ended";
          }
          if (!hasSpeed) return "next";
          const nextSpeed = Number((patch as Record<string, unknown>).speed);
          const currentSpeed = Number(effective().speed ?? 1.2);
          if (nextSpeed === currentSpeed) {
            const intent = paceIntent(turn.heard.text);
            if (intent === "faster" || intent === "slower") {
              question = fill(text.paceLimit, { direction: paceLimitWord(language, intent) });
              continue;
            }
            return "next";
          }
          setPending("speed", nextSpeed);
          markSettledForKeys(["speed"]);
          const intent = paceIntent(turn.heard.text);
          const direction: "faster" | "slower" =
            intent === "faster" || intent === "slower" ? intent : nextSpeed > currentSpeed ? "faster" : "slower";
          question = fill(text.paceChanged, { direction: paceChangeWord(language, direction) });
          continue;
        }
        continue;
      }
    }

    async function runVoice(): Promise<StepResult> {
      const text = setupText(language);
      const effectiveLanguages = configuredLanguages(effective());
      const voiceLanguages = effectiveLanguages.filter((code) => {
        const codeLang = code as SetupLanguage;
        return Boolean(voiceKeyForLanguage(codeLang, voices)) && voicesForLanguage(codeLang, voices).length > 0;
      });
      if (voiceLanguages.length === 0) {
        const said = await say(text.voicesUnavailable, language);
        return said === "ended" ? "ended" : "next";
      }
      const firstLanguage: SetupLanguage = (
        voiceLanguages.includes(language) ? language : voiceLanguages[0]
      ) as SetupLanguage;
      const otherCandidates = voiceLanguages.filter((code) => code !== firstLanguage);
      const otherLanguage = otherCandidates.length > 0 ? (otherCandidates[0] as SetupLanguage) : null;
      let voiceDone = false;
      const keep = await askVoiceKeep(firstLanguage);
      if (keep.kind === "ended") return "ended";
      if (keep.kind === "keep") return "next";
      if (keep.kind === "action") return mapAction(keep.action);
      if (keep.reply.kind === "yes") {
        voiceDone = true;
      } else if (keep.reply.kind === "patch" || keep.reply.kind === "no") {
        const patch = keep.reply.patch;
        if (Object.keys(patch).length > 0) {
          const hasVoiceKey = Object.prototype.hasOwnProperty.call(patch, voiceKeyForLanguage(firstLanguage, voices));
          const applied = await applyVoicePatchIfPresent(patch, firstLanguage);
          if (applied === "ended") return "ended";
          if (applied === false) {
            const appliedPatch = await applyPatchWithAck(patch);
            if (appliedPatch === "ended") return "ended";
          }
          if (hasVoiceKey) voiceDone = true;
        }
      }
      if (!voiceDone) {
        const picked = await chooseFromKind(firstLanguage);
        if (picked.kind === "ended") return "ended";
        if (picked.kind === "cancelled") return "cancelled";
        if (picked.kind === "back") return "back";
        if (picked.kind === "finish") return "finish";
        if (picked.kind === "skip" || picked.kind === "keep") return "next";
        const key = voiceKeyForLanguage(firstLanguage, voices);
        setPending(key, picked.value);
        markSettledForKeys([key]);
        const confirmed = await confirmChosenVoice(firstLanguage, picked.value);
        if (confirmed === "ended") return "ended";
      }
      if (!otherLanguage) return "next";
      const currentOther = currentVoice(effective(), otherLanguage, voices);
      const question = fill(text.voiceOtherLanguage, { name: currentOther.name });
      const otherTurn = await askTurn("voice", question, {
        allowConfirm: true,
        unclearChoices: [text.yes, text.no],
      });
      if (otherTurn.kind === "ended") return "ended";
      if (otherTurn.kind === "keep") return "next";
      if (otherTurn.kind === "action") return mapAction(otherTurn.action);
      if (otherTurn.reply.kind === "yes") return "next";
      if (otherTurn.reply.kind === "patch" || otherTurn.reply.kind === "no") {
        const patch = otherTurn.reply.patch;
        if (Object.keys(patch).length > 0) {
          const applied = await applyVoicePatchIfPresent(patch, otherLanguage);
          if (applied === "ended") return "ended";
          if (applied === false) {
            const appliedPatch = await applyPatchWithAck(patch);
            if (appliedPatch === "ended") return "ended";
          }
          return "next";
        }
      }
      const picked = await chooseFromKind(otherLanguage);
      if (picked.kind === "ended") return "ended";
      if (picked.kind === "cancelled") return "cancelled";
      if (picked.kind === "back") return "back";
      if (picked.kind === "finish") return "finish";
      if (picked.kind === "skip" || picked.kind === "keep") return "next";
      const key = voiceKeyForLanguage(otherLanguage, voices);
      if (!key) return "next";
      setPending(key, picked.value);
      markSettledForKeys([key]);
      const confirmed = await confirmChosenVoice(otherLanguage, picked.value);
      if (confirmed === "ended") return "ended";
      return "next";
    }

    try {
      return await (async () => {
      if (!host) {
        toast("Voice setup is not available.", "error", "Voice");
        trace("setup-unavailable", "");
        return "unavailable" as SetupOutcome;
      }
      let sessionObj: VoiceSession;
      try {
        sessionObj = await adapter.ensureSession(sessionHint);
      } catch (error) {
        if (isCurrent(run)) {
          trace("setup-session-fail", errorText(error));
          toast(`Could not create or open a session: ${shorten(errorText(error), 140)}`, "error", "Voice");
        }
        return "ended" as SetupOutcome;
      }
      if (!isCurrent(run)) return "ended" as SetupOutcome;
      const sessionId = adapter.sessionId(sessionObj);
      if (!sessionId) {
        toast("Could not create or open a session.", "error", "Voice");
        return "ended" as SetupOutcome;
      }
      session = sessionObj;
      bindSession(sessionObj, sessionId);
      detail = "setup";
      setState(STATES.STARTING, "loading voice daemon");
      let ready = false;
      try {
        ready = await adapter.ensureDaemon();
      } catch (error) {
        if (isCurrent(run)) {
          trace("setup-daemon-fail", errorText(error));
          toast(`Voice daemon error: ${shorten(errorText(error), 140)}`, "error", "Voice");
        }
        return "ended" as SetupOutcome;
      }
      if (!isCurrent(run)) return "ended" as SetupOutcome;
      if (!ready) return "ended" as SetupOutcome;
      try {
        await adapter.claimDaemon?.(ownerFor(run));
      } catch (error) {
        if (movedAway(error)) return "ended" as SetupOutcome;
        if (isCurrent(run)) {
          trace("setup-claim-fail", errorText(error));
          toast(`Voice is busy: ${shorten(errorText(error), 140)}`, "error", "Voice");
        }
        return "ended" as SetupOutcome;
      }
      if (!isCurrent(run)) return "ended" as SetupOutcome;
      startLockMonitor(run);
      try {
        saved = (await host.readConfig()) || {};
        if (!isCurrent(run)) return "ended" as SetupOutcome;
        devices = (await host.readDevices()) || {};
        if (!isCurrent(run)) return "ended" as SetupOutcome;
        voices = (await host.readVoices()) || {};
        if (!isCurrent(run)) return "ended" as SetupOutcome;
        if (host.readEngines) {
          try {
            engines = (await host.readEngines()) || null;
          } catch (error) {
            if (isCurrent(run)) trace("setup-engines-fail", errorText(error));
            engines = null;
          }
        }
        if (!isCurrent(run)) return "ended" as SetupOutcome;
        if (host.readHealth) {
          try {
            const loadedHealth = await host.readHealth();
            health = loadedHealth && typeof loadedHealth === "object" ? loadedHealth : null;
            healthKnown = health !== null;
          } catch {
            health = null;
            healthKnown = false;
          }
        }
      } catch (error) {
        if (isCurrent(run)) {
          trace("setup-read-fail", errorText(error));
          toast(`Could not read voice settings: ${shorten(errorText(error), 140)}`, "error", "Voice");
        }
        return "ended" as SetupOutcome;
      }
      if (!isCurrent(run)) return "ended" as SetupOutcome;
      configured = configuredLanguages(saved);
      pending = {};
      language = configured[0] === "en" ? "en" : "fr";
      languageKnown = false;
      unclearCount = 0;
      const chosenLanguage = await askLanguage();
      if (chosenLanguage === "ended") return "ended" as SetupOutcome;
      if (chosenLanguage === "cancelled") {
        await say(setupText(language).cancelled, language);
        return "cancelled" as SetupOutcome;
      }
      unclearCount = 0;
      const opening = await askOpening();
      if (opening === "ended") return "ended" as SetupOutcome;
      if (opening === "cancelled") {
        await say(setupText(language).cancelled, language);
        return "cancelled" as SetupOutcome;
      }
      const steps = SETUP_STEPS.filter((step) => !settled.has(step));
      let index = 0;
      while (index < steps.length) {
        if (!isCurrent(run)) return "ended" as SetupOutcome;
        const step = steps[index];
        detail = `setup ${index + 1}/${steps.length}`;
        unclearCount = 0;
        let outcome: StepResult;
        if (step === "sound") outcome = await runSound();
        else if (step === "main") outcome = await runMain();
        else if (step === "voice") outcome = await runVoice();
        else if (step === "pace") outcome = await runPace();
        else if (step === "activation") outcome = await runActivation();
        else if (step === "sending") outcome = await runSending();
        else outcome = await runExtras();
        if (!isCurrent(run)) return "ended" as SetupOutcome;
        if (outcome === "ended") return "ended" as SetupOutcome;
        if (outcome === "cancelled") {
          await say(setupText(language).cancelled, language);
          return "cancelled" as SetupOutcome;
        }
        if (outcome === "back") {
          if (index > 0) index -= 1;
          continue;
        }
        if (outcome === "finish") break;
        index += 1;
      }
      if (!isCurrent(run)) return "ended" as SetupOutcome;
      return await runRecap();
      })();
    } finally {
      finishOperation(run);
    }
  }

  return { runSetup };
}

export { createSetup };
