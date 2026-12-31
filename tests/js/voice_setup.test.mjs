import test from "node:test";
import assert from "node:assert/strict";
import { createSetup } from "../../gui/voice_setup.ts";

const BASE_CONFIG = {
  port: 8765,
  languages: ["fr", "en"],
  spokenLanguages: ["fr", "en"],
  inputDevice: "default",
  outputDevice: "default",
  audioSetup: "auto",
  phononVoiceFr: "noemie",
  phononVoiceEn: "easton",
  phononModel: "dedicated",
  sttEngine: "whisper",
  sttModel: "large-v3-turbo",
  sttDevice: "auto",
  speed: 1.2,
  autoSend: true,
  speechRewrite: true,
  stopWhileSpeaking: true,
  stopOnLock: true,
  beepOnStart: true,
  voiceModeTimeoutMinutes: 15,
  maxSpeakChars: 1200,
  silenceMs: 1200,
  minVoiceMs: 160,
  maxUtteranceMs: 60000,
  idleExitMinutes: 15,
  wakeWordEnabled: false,
  wakeWord: "auto",
};

const DEVICES = {
  inputs: [{ name: "Microphone (Logitech BRIO)", default: true }],
  outputs: [
    { name: "Speakers (2- FiiO K11)", default: true },
    { name: "LG HDR WQHD+ (NVIDIA High Defin)" },
    { name: "USB Headset" },
    { name: "HDMI Monitor" },
  ],
  effectiveSetup: "headphones",
};

function voice(value, name, gender) {
  return { value, label: `${name} (${gender})`, name, gender };
}

const PHONON_ENGINE = {
  id: "phonon",
  label: "Phonon",
  licence: "Apache-2.0",
  installed: true,
  ask: { fr: "Phonon est le choix par défaut, sur processeur.", en: "Phonon is the default and runs on the CPU." },
  help: { fr: "Phonon fonctionne sur le processeur.", en: "Phonon runs on the CPU." },
  recap: { fr: "reconnaissance Phonon sur CPU", en: "Phonon recognition on CPU" },
  option: { fr: "Phonon sur CPU", en: "Phonon on CPU" },
  aliases: { fr: ["phonon", "cpu", "phonon sur cpu"], en: ["phonon", "cpu", "phonon on cpu"] },
};
const WHISPER_ENGINE = {
  id: "whisper",
  label: "Whisper",
  licence: "MIT",
  installed: true,
  ask: { fr: "Whisper utilise le GPU quand il est disponible.", en: "Whisper uses the GPU when available." },
  help: { fr: "Whisper utilise le GPU.", en: "Whisper uses the GPU." },
  recap: { fr: "reconnaissance Whisper sur GPU", en: "Whisper recognition on GPU" },
  option: { fr: "Whisper sur GPU", en: "Whisper on GPU" },
  aliases: { fr: ["whisper", "gpu", "nvidia", "whisper sur gpu"], en: ["whisper", "gpu", "nvidia", "whisper on gpu"] },
};
const ACME_ENGINE = {
  id: "acme",
  label: "Acme",
  licence: "MIT",
  installed: true,
  ask: { fr: "Acme reconnaît sur le nuage.", en: "Acme recognises in the cloud." },
  help: { fr: "Acme fonctionne sur le nuage.", en: "Acme runs in the cloud." },
  recap: { fr: "reconnaissance Acme", en: "Acme recognition" },
  option: { fr: "Acme sur le nuage", en: "Acme in the cloud" },
  aliases: { fr: ["acme", "nuage"], en: ["acme", "cloud"] },
};
const ENGINES = {
  stt: { active: "phonon", engines: [PHONON_ENGINE, WHISPER_ENGINE] },
  tts: { active: "phonon", engines: [] },
  settings: [],
};
const ENGINES_WITH_ACME = {
  stt: { active: "phonon", engines: [PHONON_ENGINE, WHISPER_ENGINE, ACME_ENGINE] },
  tts: { active: "phonon", engines: [] },
  settings: [],
};

const VOICES = {
  voicesByLanguage: {
    fr: [
      voice("noemie", "Noémie", "female"),
      voice("coralie", "Coralie", "female"),
      voice("tiphaine", "Tiphaine", "female"),
      voice("maelys", "Maëlys", "female"),
      voice("orianne", "Orianne", "female"),
      voice("solene", "Solène", "female"),
      voice("augustin", "Augustin", "male"),
      voice("arnaud", "Arnaud", "male"),
      voice("jules", "Jules", "male"),
    ],
    en: [
      voice("easton", "Easton", "male"),
      voice("zoey", "Zoey", "female"),
      voice("juniper", "Juniper", "female"),
      voice("everly", "Everly", "female"),
      voice("micah", "Micah", "male"),
      voice("trevor", "Trevor", "male"),
    ],
  },
  defaults: { fr: "noemie", en: "easton" },
  configKeysByLanguage: { fr: "phononVoiceFr", en: "phononVoiceEn" },
};

function norm(value) {
  return String(value === undefined || value === null ? "" : value)
    .normalize("NFD")
    .replace(/\p{M}/gu, "")
    .toLowerCase()
    .replace(/[^a-z0-9\s]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function defaultMatch(mode, transcript, options) {
  const text = norm(transcript);
  if (mode === "confirm") {
    if (["oui", "yes", "ok", "d accord", "confirme"].includes(text)) return { mode, answer: "yes" };
    if (["non", "no", "nope"].includes(text) || text.startsWith("non ") || text.startsWith("no ")) {
      return { mode, answer: "no" };
    }
    return { mode, answer: null };
  }
  if (mode === "exact") {
    const found = (options || []).filter((option) => {
      const names = [option.label, ...(option.aliases || [])].map(norm);
      return names.includes(text);
    });
    return { mode, matched: found.length === 1 ? found[0] : null };
  }
  if (mode === "option") {
    const found = (options || []).filter((option) => {
      const names = [option.label, ...(option.aliases || [])].map(norm);
      return names.includes(text);
    });
    if (found.length === 1) return { mode, matched: found[0] };
    return { mode, matched: null };
  }
  return { mode, matched: null };
}

function makeHarness(overrides = {}) {
  const calls = {
    speaks: [],
    listens: [],
    matches: [],
    saves: [],
    startupSaves: [],
    transactions: [],
    toasts: [],
    traces: [],
    states: [],
    previews: [],
    generate: [],
    finishes: 0,
    claims: 0,
    locks: 0,
    bound: "",
    movedAway: 0,
  };
  let current = true;
  const replies = (overrides.replies || []).slice();
  let config = { ...BASE_CONFIG, ...(overrides.config || {}) };
  const devices = overrides.devices || DEVICES;
  const voices = overrides.voices || VOICES;
  if (overrides.setup === false) {
    // handled by adapter construction below
  }
  const provider = {
    readConfig: async () => {
      if (overrides.readConfig) return await overrides.readConfig(config);
      return { ...config };
    },
    readDevices: async () => devices,
    readVoices: async () => voices,
    readEngines: async () => overrides.engines,
    readHealth: async () => overrides.health || undefined,
    saveConfigTransaction: async (live, startup) => {
      calls.transactions.push({ live: { ...live }, startup: { ...startup } });
      if (overrides.saveConfigTransaction) {
        return await overrides.saveConfigTransaction(live, startup, config, calls);
      }
      let result = { ...config };
      if (Object.keys(live).length > 0) result = { ...result, ...(await provider.saveConfig(live)) };
      if (Object.keys(startup).length > 0) result = { ...result, ...(await provider.saveStartupConfig(startup)) };
      return { config: result, restart_required: Object.keys(startup).length > 0 };
    },
    saveConfig: async (patch) => {
      calls.saves.push({ ...patch });
      if (overrides.saveConfig) return await overrides.saveConfig(patch, config);
      return { ...config, ...patch };
    },
    saveStartupConfig: async (patch) => {
      calls.startupSaves.push({ ...patch });
      if (overrides.saveStartupConfig) return await overrides.saveStartupConfig(patch, config);
      return { ...config, ...patch };
    },
    ...(overrides.generate
      ? {
          generate: async (session, prompt) => {
            calls.generate.push(prompt);
            return await overrides.generate(prompt, calls, harness);
          },
        }
      : {}),
  };
  const adapter = {
    clientId: "test",
    setup: overrides.setup === false ? undefined : provider,
    ensureSession: async () => ({ id: "ses_setup", serverId: "local" }),
    sessionId: (session) => session.id,
    ensureDaemon: overrides.ensureDaemon || (async () => true),
    claimDaemon: async () => {
      calls.claims += 1;
    },
    speak: async (text, language, owner, watchStop, speakOverrides) => {
      calls.speaks.push({ text, language, watchStop, overrides: speakOverrides ? { ...speakOverrides } : undefined });
      if (overrides.speak) return await overrides.speak(text, language, calls);
      return { engine: "fake", chunks: 1, spoken_chunks: 1, interrupted: false, verbatim: true };
    },
    listen: async (owner, options) => {
      calls.listens.push(options ? { ...options, overrides: options.overrides ? { ...options.overrides } : undefined } : undefined);
      const next = replies.shift();
      const withUncertainty = (value) =>
        value && typeof value === "object" && value.uncertain === undefined ? { uncertain: false, ...value } : value;
      if (typeof next === "function") return withUncertainty(await next({ calls, adapter, harness }));
      if (next === undefined) return { text: "", reason: "no_speech_timeout" };
      return withUncertainty(next);
    },
    match: async (mode, transcript, options) => {
      calls.matches.push({ mode, transcript, options });
      if (overrides.match) return await overrides.match(mode, transcript, options, calls);
      return defaultMatch(mode, transcript, options);
    },
  };
  const core = {
    adapter,
    bindSession: (session, sessionId) => {
      calls.bound = sessionId;
    },
    finishOperation: () => {
      calls.finishes += 1;
      current = false;
    },
    isCurrent: (run) => current && run === 1,
    ownerFor: (run) => ({ clientId: "test", generation: run }),
    movedAway: () => {
      calls.movedAway += 1;
      current = false;
      return true;
    },
    setState: (state, detail) => calls.states.push({ state, detail: detail || "" }),
    setPreview: (value) => calls.previews.push(value),
    toast: (message, variant, title) => calls.toasts.push({ message, variant, title }),
    trace: (event, value) => calls.traces.push({ event, value }),
    startLockMonitor: () => {
      calls.locks += 1;
    },
  };
  const harness = {
    calls,
    core,
    adapter,
    setCurrent(value) {
      current = value;
    },
    isCurrent() {
      return current;
    },
    get replies() {
      return replies;
    },
  };
  return harness;
}

const fr = (text, extra = {}) => ({ text, language: "fr", ...extra });
const en = (text, extra = {}) => ({ text, language: "en", ...extra });
const silent = () => ({ text: "", reason: "no_speech_timeout" });

function spoken(harness) {
  return harness.calls.speaks.map((item) => item.text);
}

async function start(harness) {
  const setup = createSetup(harness.core);
  return await setup.runSetup(1);
}

test("French, keep everything ends with Rien n'a changé and saves nothing", async () => {
  const h = makeHarness({
    replies: [
      fr("français"),
      fr("guide-moi"),
      fr("oui", { uncertain: false }),
      fr("les deux"),
      fr("oui"),
      fr("oui"),
      fr("oui"),
      fr("en continu"),
      fr("tout de suite"),
      fr("non"),
    ],
  });
  const outcome = await start(h);
  assert.equal(outcome, "ended");
  assert.equal(h.calls.saves.length, 0);
  assert.ok(spoken(h).some((text) => text.includes("Rien n'a changé, tout est prêt.")));
  assert.equal(h.calls.finishes, 1);
});

test("a voice and pace patch in the opening settles those steps and saves both keys once", async () => {
  const h = makeHarness({
    replies: [
      fr("français"),
      fr("Une voix d'homme, un peu plus lente."),
      fr("oui"),
      fr("les deux"),
      fr("en continu"),
      fr("tout de suite"),
      fr("non"),
      fr("oui"),
      fr("non"),
    ],
    generate: async () =>
      JSON.stringify({ intent: "set", patch: { phononVoiceFr: "augustin", speed: 1.05 }, navigate: "", reply: "" }),
  });
  const outcome = await start(h);
  assert.equal(outcome, "saved");
  assert.equal(h.calls.saves.length, 1);
  assert.deepEqual(h.calls.saves[0], { phononVoiceFr: "augustin", speed: 1.05 });
  const texts = spoken(h);
  assert.equal(texts.some((text) => text.includes("Ma voix actuelle")), false);
  assert.equal(texts.some((text) => text.includes("Est-ce que ce rythme")), false);
  assert.ok(texts.some((text) => text.includes("On continue avec le reste.")));
  const ack = h.calls.speaks.find((item) => /voix Augustin, un peu plus lente/.test(item.text));
  assert.ok(ack);
  assert.equal(ack.overrides.phononVoiceFr, "augustin");
  assert.equal(ack.overrides.speed, 1.05);
  assert.equal(h.calls.generate.length, 1);
});

test("French-only spoken choice saves spokenLanguages and leaves TTS languages alone", async () => {
  const h = makeHarness({
    replies: [
      fr("français"),
      fr("guide-moi"),
      fr("oui"),
      fr("français"),
      fr("oui"),
      fr("oui"),
      fr("oui"),
      fr("en continu"),
      fr("tout de suite"),
      fr("non"),
      fr("oui"),
      fr("non"),
    ],
  });
  assert.equal(await start(h), "saved");
  assert.equal(h.calls.saves.length, 1);
  assert.deepEqual(h.calls.saves[0], { spokenLanguages: ["fr"] });
  assert.equal(h.calls.saves[0].languages, undefined);
});

test("engine choices are offered only when the catalogue lists them as installed", async () => {
  const h = makeHarness({
    health: { ok: true, protocol: 7, ready: true, stt_engines: ["whisper", "phonon"] },
    engines: ENGINES,
    replies: [
      fr("français"),
      fr("guide-moi"),
      fr("oui"),
      fr("les deux"),
      fr("phonon"),
      fr("oui"),
      fr("oui"),
      fr("oui"),
      fr("en continu"),
      fr("tout de suite"),
      fr("non"),
      fr("oui"),
      fr("non"),
    ],
  });
  assert.equal(await start(h), "saved");
  assert.ok(
    spoken(h).some((text) =>
      text.includes(
        "Quel moteur de reconnaissance vocale voulez-vous utiliser ? Phonon est le choix par défaut, sur processeur. Whisper utilise le GPU quand il est disponible. Un changement s'applique au prochain démarrage.",
      ),
    ),
  );
  assert.equal(h.calls.saves.length, 0);
  assert.deepEqual(h.calls.startupSaves[0], { sttEngine: "phonon" });
  assert.deepEqual(h.calls.transactions.at(-1).startup, { sttEngine: "phonon" });
  assert.ok(spoken(h).some((text) => text.includes("prochain démarrage du daemon")));

  const whisperOnly = makeHarness({
    health: { ok: true, protocol: 7, ready: true, stt_engines: ["whisper"] },
    engines: {
      stt: { active: "whisper", engines: [{ ...PHONON_ENGINE, installed: false }, WHISPER_ENGINE] },
      tts: { active: "phonon", engines: [] },
      settings: [],
    },
    replies: [
      fr("français"),
      fr("guide-moi"),
      fr("oui"),
      fr("les deux"),
      fr("oui"),
      fr("oui"),
      fr("oui"),
      fr("en continu"),
      fr("tout de suite"),
      fr("non"),
      fr("non"),
    ],
  });
  assert.equal(await start(whisperOnly), "ended");
  assert.equal(spoken(whisperOnly).some((text) => text.includes("Quel moteur de reconnaissance vocale")), false);
});

test("a catalogue with a third engine acme shows, selects, recaps and saves acme", async () => {
  const h = makeHarness({
    health: { ok: true, protocol: 7, ready: true, stt_engines: ["phonon", "whisper"] },
    engines: ENGINES_WITH_ACME,
    replies: [
      fr("français"),
      fr("guide-moi"),
      fr("oui"),
      fr("les deux"),
      fr("acme"),
      fr("oui"),
      fr("oui"),
      fr("oui"),
      fr("en continu"),
      fr("tout de suite"),
      fr("non"),
      fr("oui"),
      fr("non"),
    ],
  });
  assert.equal(await start(h), "saved");
  const texts = spoken(h);
  assert.ok(texts.some((text) => text.includes("Acme reconnaît sur le nuage.")));
  assert.ok(texts.some((text) => text.includes("reconnaissance Acme")));
  assert.equal(h.calls.saves.length, 0);
  assert.deepEqual(h.calls.startupSaves[0], { sttEngine: "acme" });
  assert.deepEqual(h.calls.transactions.at(-1).startup, { sttEngine: "acme" });
  assert.ok(texts.some((text) => text.includes("prochain démarrage du daemon")));
});

test("Voice Setup does not offer an engine that lacks the chosen spoken language", async () => {
  const englishOnly = {
    ...ACME_ENGINE,
    id: "english",
    label: "English",
    option: { fr: "Anglais seulement", en: "English only" },
    recap: { fr: "reconnaissance English", en: "English recognition" },
    aliases: { fr: ["english"], en: ["english"] },
    languages: ["en"],
  };
  const h = makeHarness({
    health: { ok: true, protocol: 7, ready: true, stt_engines: ["phonon", "whisper", "english"] },
    engines: {
      stt: { active: "phonon", engines: [PHONON_ENGINE, WHISPER_ENGINE, englishOnly] },
      tts: { active: "phonon", engines: [] },
      settings: [],
    },
    replies: [
      fr("français"),
      fr("guide-moi"),
      fr("oui"),
      fr("les deux"),
      fr("wibble"),
      fr("annule"),
    ],
  });
  assert.equal(await start(h), "cancelled");
  const engineMatch = h.calls.matches.find(
    (call) =>
      Array.isArray(call.options) &&
      call.options.some((option) => option.value === "phonon") &&
      call.options.some((option) => option.value === "whisper"),
  );
  assert.ok(engineMatch);
  assert.deepEqual(
    engineMatch.options.map((option) => option.value),
    ["phonon", "whisper"],
  );
});

test("activation trial uses wake aliases from the voice catalogue, not a fixed name", async () => {
  const aliasedVoices = {
    voicesByLanguage: {
      fr: [
        { ...voice("noemie", "Noémie", "female"), wakeAliases: ["noemi"] },
        { ...voice("coralie", "Coralie", "female"), wakeAliases: ["cora"] },
      ],
      en: [voice("easton", "Easton", "male")],
    },
    defaults: { fr: "noemie", en: "easton" },
    configKeysByLanguage: { fr: "phononVoiceFr", en: "phononVoiceEn" },
  };
  const withAlias = makeHarness({
    voices: aliasedVoices,
    config: { phononVoiceFr: "coralie" },
    replies: [
      fr("français"),
      fr("guide-moi"),
      fr("oui"),
      fr("les deux"),
      fr("oui"),
      fr("oui"),
      fr("oui"),
      fr("mot d'activation"),
      fr("oui"),
      fr("cora"),
      fr("tout de suite"),
      fr("non"),
    ],
  });
  await start(withAlias);
  assert.ok(spoken(withAlias).some((text) => text.includes("Parfait, je vous reconnais.")));
  const withoutAlias = makeHarness({
    voices: {
      ...aliasedVoices,
      voicesByLanguage: {
        ...aliasedVoices.voicesByLanguage,
        fr: [voice("noemie", "Noémie", "female"), voice("coralie", "Coralie", "female")],
      },
    },
    config: { phononVoiceFr: "noemie" },
    replies: [
      fr("français"),
      fr("guide-moi"),
      fr("oui"),
      fr("les deux"),
      fr("oui"),
      fr("oui"),
      fr("oui"),
      fr("mot d'activation"),
      fr("oui"),
      fr("noemi"),
      fr("noemi"),
      fr("non"),
      fr("tout de suite"),
      fr("non"),
    ],
  });
  await start(withoutAlias);
  assert.equal(spoken(withoutAlias).some((text) => text.includes("Parfait, je vous reconnais.")), false);
});

test("a missing engine catalogue skips the engine step", async () => {
  const h = makeHarness({
    health: { ok: true, protocol: 7, ready: true, stt_engines: ["phonon", "whisper"] },
    replies: [
      fr("français"),
      fr("guide-moi"),
      fr("oui"),
      fr("les deux"),
      fr("oui"),
      fr("oui"),
      fr("oui"),
      fr("en continu"),
      fr("tout de suite"),
      fr("non"),
    ],
  });
  assert.equal(await start(h), "ended");
  assert.equal(spoken(h).some((text) => text.includes("Quel moteur de reconnaissance vocale")), false);
  assert.equal(h.calls.startupSaves.length, 0);
});

test("a missing health answer skips the engine step, not assumes a default", async () => {
  const h = makeHarness({
    engines: ENGINES,
    replies: [
      fr("français"),
      fr("guide-moi"),
      fr("oui"),
      fr("les deux"),
      fr("oui"),
      fr("oui"),
      fr("oui"),
      fr("en continu"),
      fr("tout de suite"),
      fr("non"),
    ],
  });
  assert.equal(await start(h), "ended");
  assert.equal(spoken(h).some((text) => text.includes("Quel moteur de reconnaissance vocale")), false);
  assert.equal(h.calls.startupSaves.length, 0);
});

test("an unknown engine answer saves nothing", async () => {
  const h = makeHarness({
    health: { ok: true, protocol: 7, ready: true, stt_engines: ["phonon", "whisper"] },
    engines: ENGINES,
    replies: [
      fr("français"),
      fr("guide-moi"),
      fr("oui"),
      fr("les deux"),
      fr("bogus"),
      fr("passe"),
      fr("oui"),
      fr("oui"),
      fr("oublie le moteur"),
      fr("en continu"),
      fr("tout de suite"),
      fr("non"),
    ],
    generate: async (prompt) => '{"intent":"set","patch":{"sttEngine":"bogus"},"reply":""}',
  });
  const outcome = await start(h);
  assert.notEqual(outcome, "saved-voice");
  assert.equal(h.calls.startupSaves.length, 0);
  assert.equal(h.calls.transactions.some((item) => "sttEngine" in item.startup), false);
});

test("an acme voice key works through preview, recap and save", async () => {
  const acmeVoices = {
    voicesByLanguage: {
      fr: [voice("augustin", "Augustin", "male"), voice("noemie", "Noémie", "female")],
      en: [voice("easton", "Easton", "male")],
    },
    defaults: { fr: "augustin", en: "easton" },
    configKeysByLanguage: { fr: "acmeVoiceFr", en: "acmeVoiceEn" },
  };
  const h = makeHarness({
    voices: acmeVoices,
    config: { phononVoiceFr: undefined, phononVoiceEn: undefined, acmeVoiceFr: "noemie", acmeVoiceEn: "easton" },
    replies: [
      fr("français"),
      fr("Une voix d'homme, un peu plus lente."),
      fr("oui"),
      fr("les deux"),
      fr("en continu"),
      fr("tout de suite"),
      fr("non"),
      fr("oui"),
      fr("non"),
    ],
    generate: async () =>
      JSON.stringify({ intent: "set", patch: { acmeVoiceFr: "augustin", speed: 1.05 }, navigate: "", reply: "" }),
  });
  assert.equal(await start(h), "saved");
  assert.equal(h.calls.saves.length, 1);
  assert.deepEqual(h.calls.saves[0], { acmeVoiceFr: "augustin", speed: 1.05 });
  const texts = spoken(h);
  assert.ok(texts.some((text) => text.includes("On continue avec le reste.")));
  const ack = h.calls.speaks.find((item) => /voix Augustin, un peu plus lente/.test(item.text));
  assert.ok(ack);
  assert.equal(ack.overrides.acmeVoiceFr, "augustin");
  assert.equal(ack.overrides.speed, 1.05);
});

test("missing voices make the voice step say voices are unavailable and invent no key", async () => {
  const h = makeHarness({
    voices: {},
    replies: [
      fr("français"),
      fr("guide-moi"),
      fr("oui"),
      fr("les deux"),
      fr("oui"),
      fr("en continu"),
      fr("tout de suite"),
      fr("non"),
    ],
  });
  assert.equal(await start(h), "ended");
  const texts = spoken(h);
  assert.ok(texts.some((text) => text.includes("Les voix ne sont pas disponibles.")));
  assert.equal(texts.some((text) => text.includes("Ma voix actuelle")), false);
  assert.equal(h.calls.saves.length, 0);
});

test("one configured English language runs setup in English even when spoken languages are French", async () => {
  const h = makeHarness({
    config: { languages: ["en"], spokenLanguages: ["fr"] },
    replies: [
      en("guide me"),
      en("yes"),
      en("French"),
      en("yes"),
      en("yes"),
      en("all the time"),
      en("at once"),
      en("no"),
    ],
  });
  const outcome = await start(h);
  assert.equal(outcome, "ended");
  const texts = spoken(h);
  assert.equal(texts[0], "Great. Tell me what you would like to change, or say: guide me.");
  assert.equal(texts.some((text) => text.includes("Très bien. Dites-moi")), false);
  assert.equal(texts.some((text) => text.includes("Quelle langue parlez-vous")), false);
  assert.ok(texts.some((text) => text.includes("Which language do you speak: French, English, or both?")));
});

test("English setup with no English voices offers, recaps and saves a French voice", async () => {
  const voicesWithoutEnglish = {
    voicesByLanguage: {
      fr: VOICES.voicesByLanguage.fr,
      en: [],
    },
    defaults: { fr: "noemie", en: "easton" },
    configKeysByLanguage: { fr: "phononVoiceFr", en: "phononVoiceEn" },
  };
  const h = makeHarness({
    config: { languages: ["fr", "en"], spokenLanguages: ["fr"] },
    voices: voicesWithoutEnglish,
    replies: [
      en("English"),
      en("guide me"),
      en("yes"),
      en("French"),
      en("no"),
      en("female"),
      en("Coralie"),
      en("yes"),
      en("all the time"),
      en("at once"),
      en("no"),
      en("yes"),
      en("no"),
    ],
  });
  const outcome = await start(h);
  assert.equal(outcome, "saved");
  const texts = spoken(h);
  assert.ok(texts.some((text) => text.includes("My current voice is Noémie.")));
  assert.ok(texts.some((text) => text.includes("Would you prefer a female voice")));
  assert.ok(texts.some((text) => text.includes("Which one do you prefer")));
  assert.equal(texts.some((text) => text.includes("Voices are unavailable.")), false);
  assert.equal(texts.some((text) => text.includes("And for French, shall I keep")), false);
  assert.deepEqual(h.calls.saves, [{ phononVoiceFr: "coralie" }]);
  assert.ok(texts.some((text) => text.includes("To sum up: voice Coralie")));
});

test("English setup keeps TTS languages and records Both with English first", async () => {
  const h = makeHarness({
    replies: [
      en("English"),
      en("guide me"),
      en("yes"),
      en("both"),
      en("yes"),
      en("yes"),
      en("yes"),
      en("all the time"),
      en("review first"),
      en("no"),
      en("yes"),
      en("no"),
    ],
  });
  const outcome = await start(h);
  assert.equal(outcome, "saved");
  const texts = spoken(h);
  assert.ok(texts.some((text) => text.includes("Which language do you speak: French, English, or both?")));
  assert.equal(h.calls.saves.length, 1);
  assert.deepEqual(h.calls.saves[0].spokenLanguages, ["en", "fr"]);
  assert.equal(h.calls.saves[0].languages, undefined);
  assert.equal(h.calls.saves[0].autoSend, false);
});

test("one configured TTS language still asks the spoken-language question", async () => {
  const h = makeHarness({
    config: { languages: ["fr"] },
    replies: [fr("guide-moi"), fr("oui"), fr("oui"), fr("oui"), fr("en continu"), fr("tout de suite"), fr("non")],
  });
  const outcome = await start(h);
  assert.equal(outcome, "ended");
  const texts = spoken(h);
  assert.equal(texts.some((text) => text.includes("Voulez-vous faire la configuration en français")), false);
  assert.ok(texts.some((text) => text.includes("Quelle langue parlez-vous : français, anglais, ou les deux ?")));
  assert.equal(texts[0], "Très bien. Dites-moi ce que vous aimeriez changer, ou dites guide moi.");
  assert.ok(texts.some((text) => text.includes("Rien n'a changé")));
});

test("non plus lent lowers the pace and the next question plays at the new speed", async () => {
  const h = makeHarness({
    replies: [
      fr("français"),
      fr("guide-moi"),
      fr("oui"),
      fr("les deux"),
      fr("oui"),
      fr("oui"),
      fr("non, plus lent"),
      fr("oui"),
      fr("en continu"),
      fr("tout de suite"),
      fr("non"),
      fr("annule"),
    ],
  });
  const outcome = await start(h);
  assert.equal(outcome, "cancelled");
  assert.equal(h.calls.saves.length, 0);
  const changed = h.calls.speaks.find((item) => item.text.includes("Voilà, un peu plus lent. C'est mieux ?"));
  assert.ok(changed);
  assert.equal(changed.overrides.speed, 1.05);
  assert.ok(spoken(h).some((text) => text.includes("D'accord, je n'ai rien changé.")));
});

test("a new output device with two silences reverts to the old device and clears the trial", async () => {
  const h = makeHarness({
    replies: [
      fr("français"),
      fr("guide-moi"),
      fr("non"),
      fr("la sortie"),
      fr("LG HDR WQHD+"),
      silent(),
      silent(),
      fr("annule"),
    ],
  });
  const outcome = await start(h);
  assert.equal(outcome, "cancelled");
  assert.equal(h.calls.saves.length, 0);
  const trial = h.calls.speaks.find((item) => item.text.includes("Voici LG HDR WQHD+."));
  assert.ok(trial);
  assert.equal(trial.overrides.outputDevice, "LG HDR WQHD+ (NVIDIA High Defin)");
  const revert = h.calls.speaks.find((item) => item.text.includes("Je n'ai pas eu de réponse claire. Je reviens à FiiO K11."));
  assert.ok(revert);
  assert.equal(Boolean(revert.overrides && "outputDevice" in revert.overrides), false);
  const last = h.calls.speaks[h.calls.speaks.length - 1];
  assert.equal(last.text, "D'accord, je n'ai rien changé.");
  assert.equal(Boolean(last.overrides && "outputDevice" in last.overrides), false);
});

test("voice choice suivante plays the next three and an earlier name is not matched by position", async () => {
  const h = makeHarness({
    replies: [
      fr("français"),
      fr("guide-moi"),
      fr("oui"),
      fr("les deux"),
      fr("non"),
      fr("féminine"),
      fr("suivante"),
      fr("Noémie"),
      fr("maelys"),
      fr("oui"),
      fr("annule"),
    ],
  });
  const outcome = await start(h);
  assert.equal(outcome, "cancelled");
  const texts = spoken(h);
  const samples = h.calls.speaks.filter((item) => item.text.startsWith("Bonjour, je suis "));
  assert.deepEqual(
    samples.slice(0, 6).map((item) => item.text),
    [
      "Bonjour, je suis Noémie.",
      "Bonjour, je suis Coralie.",
      "Bonjour, je suis Tiphaine.",
      "Bonjour, je suis Maëlys.",
      "Bonjour, je suis Orianne.",
      "Bonjour, je suis Solène.",
    ],
  );
  assert.ok(texts.some((text) => text.includes("Je n'ai pas bien compris.")));
  const chosen = h.calls.speaks.find((item) => item.text === "Entendu, je suis Maëlys.");
  assert.ok(chosen);
  assert.equal(chosen.language, "fr");
  assert.equal(texts.includes("Entendu, je suis Noémie."), false);
  assert.equal(chosen.overrides.phononVoiceFr, "maelys");
});

test("retour at the activation step reopens the pace step", async () => {
  const h = makeHarness({
    replies: [
      fr("français"),
      fr("guide-moi"),
      fr("oui"),
      fr("les deux"),
      fr("oui"),
      fr("oui"),
      fr("oui"),
      fr("retour"),
      fr("oui"),
      fr("en continu"),
      fr("je relis"),
      fr("non"),
      fr("annule"),
    ],
  });
  const outcome = await start(h);
  assert.equal(outcome, "cancelled");
  const paceAsks = spoken(h).filter((text) => text.includes("Est-ce que ce rythme vous convient ?"));
  assert.equal(paceAsks.length, 2);
});

test("annule at every step ends setup without saving", async () => {
  const prefixes = {
    sound: [fr("français"), fr("guide-moi")],
    voice: [fr("français"), fr("guide-moi"), fr("oui")],
    pace: [fr("français"), fr("guide-moi"), fr("oui"), fr("oui"), fr("oui")],
    activation: [fr("français"), fr("guide-moi"), fr("oui"), fr("oui"), fr("oui"), fr("oui")],
    sending: [fr("français"), fr("guide-moi"), fr("oui"), fr("oui"), fr("oui"), fr("oui"), fr("en continu")],
    extras: [
      fr("français"),
      fr("guide-moi"),
      fr("oui"),
      fr("oui"),
      fr("oui"),
      fr("oui"),
      fr("en continu"),
      fr("tout de suite"),
    ],
  };
  for (const [step, prefix] of Object.entries(prefixes)) {
    const h = makeHarness({ replies: [...prefix, fr("annule")] });
    const outcome = await start(h);
    assert.equal(outcome, "cancelled", step);
    assert.equal(h.calls.saves.length, 0, step);
    assert.equal(spoken(h).at(-1), "D'accord, je n'ai rien changé.", step);
  }
  const english = makeHarness({
    config: { languages: ["en", "fr"] },
    replies: [en("français"), fr("guide-moi"), fr("oui"), fr("annule")],
  });
  assert.equal(await start(english), "cancelled");
  assert.equal(english.calls.saves.length, 0);
  assert.ok(spoken(english).some((text) => text.includes("Quelle langue parlez-vous : français, anglais, ou les deux ?")));
});

function recapReplies(extra = {}) {
  return [
    fr("français"),
    fr("guide-moi"),
    fr("oui"),
    fr("les deux"),
    fr("oui"),
    fr("oui"),
    fr("oui"),
    fr("en continu"),
    fr("je relis"),
    fr("non"),
    ...extra,
  ];
}

test("an uncertain oui at the recap repeats the question and a clear oui saves once", async () => {
  const h = makeHarness({
    replies: recapReplies([{ text: "oui", language: "fr", uncertain: true }, fr("oui"), fr("oui")]),
  });
  const outcome = await start(h);
  assert.equal(outcome, "saved-voice");
  assert.equal(h.calls.saves.length, 1);
  assert.deepEqual(h.calls.saves[0], { autoSend: false });
  const recaps = spoken(h).filter((text) => text.includes("J'enregistre ?"));
  assert.equal(recaps.length, 2);
  assert.ok(h.calls.traces.some((item) => item.event === "setup-uncertain-yes"));
});

test("a model yes at the recap never saves", async () => {
  const h = makeHarness({
    replies: recapReplies([fr("je crois que oui"), fr("annule")]),
    generate: async () => '{"intent":"yes"}',
  });
  const outcome = await start(h);
  assert.equal(outcome, "cancelled");
  assert.equal(h.calls.saves.length, 0);
  assert.equal(h.calls.generate.length, 1);
  assert.ok(spoken(h).some((text) => text.includes("Je n'ai pas bien compris.")));
});

test("a save that returns another value names the setting", async () => {
  const h = makeHarness({
    replies: [
      fr("français"),
      fr("guide-moi"),
      fr("oui"),
      fr("les deux"),
      fr("oui"),
      fr("oui"),
      fr("plus lent"),
      fr("oui"),
      fr("en continu"),
      fr("tout de suite"),
      fr("non"),
      fr("oui"),
    ],
    saveConfig: async (patch, config) => ({ ...config, ...patch, speed: 1.2 }),
  });
  const outcome = await start(h);
  assert.equal(outcome, "ended");
  assert.equal(h.calls.saves.length, 1);
  assert.ok(spoken(h).some((text) => text.includes("Je n'ai pas pu enregistrer vitesse. Le reste est en place.")));
});

test("two silences in a row end setup and save nothing", async () => {
  const h = makeHarness({
    replies: [fr("français"), fr("guide-moi"), silent(), silent()],
  });
  const outcome = await start(h);
  assert.equal(outcome, "ended");
  assert.equal(h.calls.saves.length, 0);
  const texts = spoken(h);
  assert.ok(texts.includes("Vous êtes toujours là ?"));
  assert.ok(texts.includes("Je m'arrête ici. Rien n'a changé."));
});

test("a run that ends during a pending model call speaks nothing afterwards and saves nothing", async () => {
  let release;
  let started;
  const waiting = new Promise((resolve) => {
    started = resolve;
  });
  const model = new Promise((resolve) => {
    release = resolve;
  });
  const h = makeHarness({
    replies: [fr("français"), fr("une voix d'homme")],
    generate: async () => {
      started();
      return await model;
    },
  });
  const setup = createSetup(h.core);
  const resultPromise = setup.runSetup(1);
  await waiting;
  const speakCount = h.calls.speaks.length;
  h.setCurrent(false);
  release('{"intent":"set","patch":{"phononVoiceFr":"augustin"},"reply":""}');
  const outcome = await resultPromise;
  assert.equal(outcome, "ended");
  assert.equal(h.calls.speaks.length, speakCount);
  assert.equal(h.calls.saves.length, 0);
  assert.equal(h.calls.finishes, 1);
});

test("without a model every step can be finished with local matching only", async () => {
  const h = makeHarness({
    replies: [
      fr("français"),
      fr("guide-moi"),
      fr("oui"),
      fr("les deux"),
      fr("oui"),
      fr("oui"),
      fr("oui"),
      fr("en continu"),
      fr("je relis"),
      fr("non"),
      fr("oui"),
      fr("non"),
    ],
  });
  const outcome = await start(h);
  assert.equal(outcome, "saved");
  assert.equal(h.calls.generate.length, 0);
  assert.equal(h.calls.saves.length, 1);
  assert.deepEqual(h.calls.saves[0], { autoSend: false });
  assert.equal(spoken(h).at(-1), "Très bien. À bientôt !");
});

test("a wake word on during setup does not block replies and every listen skips the wake gate", async () => {
  const h = makeHarness({
    config: { wakeWordEnabled: true, wakeWord: "auto" },
    replies: [fr("français"), fr("guide-moi"), fr("annule")],
  });
  const outcome = await start(h);
  assert.equal(outcome, "cancelled");
  assert.ok(h.calls.listens.length >= 3);
  for (const options of h.calls.listens) {
    assert.equal(options.wakeGate, false);
    assert.equal(options.startTimeoutMs, 20000);
  }
  assert.equal(h.calls.listens[0].overrides, undefined);
  assert.deepEqual(h.calls.listens[1].overrides, { languages: ["fr"], spokenLanguages: ["fr"] });
});

test("an absent setup host reports unavailability and finishes the operation once", async () => {
  const h = makeHarness({ setup: false });
  const outcome = await start(h);
  assert.equal(outcome, "unavailable");
  assert.equal(h.calls.finishes, 1);
  assert.ok(h.calls.toasts.some((item) => item.message === "Voice setup is not available."));
});

const whole = {
  engine: "fake",
  chunks: 1,
  spoken_chunks: 1,
  interrupted: false,
  truncated: false,
  verbatim: true,
};
const isRecap = (text) => text.includes("J'enregistre ?");

for (const [name, partial] of [
  ["interrupted", { interrupted: true }],
  ["truncated", { truncated: true }],
  ["missing its last chunk", { chunks: 2, spoken_chunks: 1 }],
  ["replaced during speech", { verbatim: false }],
  ["missing its verbatim result", { verbatim: undefined }],
]) {
  test(`a yes after a recap that was ${name} reads the recap again before saving`, async () => {
    let recaps = 0;
    const savesAtRecap = [];
    const h = makeHarness({
      replies: recapReplies([fr("oui"), fr("oui"), fr("non")]),
      speak: async (text, _language, calls) => {
        if (!isRecap(text)) return whole;
        recaps += 1;
        savesAtRecap.push(calls.saves.length);
        return recaps === 1 ? { ...whole, ...partial } : whole;
      },
    });
    assert.equal(await start(h), "saved");
    assert.deepEqual(savesAtRecap, [0, 0]);
    assert.equal(h.calls.saves.length, 1);
    assert.ok(h.calls.traces.some((item) => item.event === "setup-unread-yes"));
  });
}

test("an empty speech result cannot mark the recap as read", async () => {
  let recaps = 0;
  const h = makeHarness({
    replies: recapReplies([fr("oui"), fr("oui"), fr("non")]),
    speak: async (text) => {
      if (!isRecap(text)) return whole;
      recaps += 1;
      return recaps === 1 ? {} : whole;
    },
  });
  assert.equal(await start(h), "saved");
  assert.equal(recaps, 2);
  assert.equal(h.calls.saves.length, 1);
});

test("a yes after a silence prompt still counts when the recap was read in full", async () => {
  const h = makeHarness({ replies: recapReplies([silent(), fr("oui"), fr("non")]) });
  assert.equal(await start(h), "saved");
  assert.equal(h.calls.saves.length, 1);
  assert.equal(spoken(h).filter(isRecap).length, 1);
});

test("a recap longer than the speech cap is read in parts that all fit", async () => {
  const cap = 200;
  const patch = {
    phononVoiceFr: "augustin",
    phononVoiceEn: "zoey",
    speed: 1.05,
    autoSend: false,
    silenceMs: 2000,
    voiceModeTimeoutMinutes: 30,
    stopWhileSpeaking: false,
    speechRewrite: false,
    beepOnStart: false,
    stopOnLock: false,
  };
  const h = makeHarness({
    config: { maxSpeakChars: cap },
    replies: [fr("français"), fr("change tout"), fr("termine"), fr("oui"), fr("non")],
    generate: async () => JSON.stringify({ intent: "set", patch }),
    speak: async (text) => ({ ...whole, truncated: text.length > cap }),
  });
  assert.equal(await start(h), "saved");
  assert.deepEqual(h.calls.saves, [patch]);
  const texts = spoken(h);
  const first = texts.findIndex((text) => text.startsWith("Je résume"));
  const last = texts.findIndex(isRecap);
  assert.ok(last > first);
  assert.ok(texts.slice(first, last + 1).every((text) => text.length <= cap));
});

test("an uncertain yes after the save asks again and does not start voice mode", async () => {
  const h = makeHarness({ replies: recapReplies([fr("oui"), fr("oui", { uncertain: true }), fr("non")]) });
  assert.equal(await start(h), "saved");
  assert.equal(spoken(h).filter((text) => text.includes("On commence à parler maintenant ?")).length, 2);
});

test("a model yes after the save never starts voice mode", async () => {
  const h = makeHarness({
    replies: recapReplies([fr("oui"), fr("bof peut être"), fr("non")]),
    generate: async () => '{"intent":"yes"}',
  });
  assert.equal(await start(h), "saved");
});

test("a speech failure after the save never says that nothing was saved", async () => {
  const h = makeHarness({
    replies: recapReplies([fr("oui")]),
    speak: async (text) => (text.includes("On commence") ? { error: "device lost" } : whole),
  });
  assert.equal(await start(h), "saved");
  assert.equal(h.calls.saves.length, 1);
  assert.deepEqual(
    h.calls.toasts.map((item) => item.message),
    ["Voice setup stopped. The saved settings stay in place."],
  );
});

test("silence after the save never says that nothing changed", async () => {
  const h = makeHarness({ replies: recapReplies([fr("oui"), silent(), silent()]) });
  assert.equal(await start(h), "saved");
  assert.equal(spoken(h).at(-1), "Je m'arrête ici. Ce qui est enregistré reste en place.");
});

for (const intent of ["no", "set"]) {
  test(`a setting asked for after the save (${intent}) gets its own recap and its own yes`, async () => {
    const generate = async () => JSON.stringify({ intent, patch: { speed: 1.05 } });
    const more = fr("non mais parle plus lentement");
    const saved = makeHarness({ replies: recapReplies([fr("oui"), more, fr("oui"), fr("non")]), generate });
    assert.equal(await start(saved), "saved");
    assert.deepEqual(saved.calls.saves, [{ autoSend: false }, { speed: 1.05 }]);

    const refused = makeHarness({ replies: recapReplies([fr("oui"), more, fr("annule")]), generate });
    assert.equal(await start(refused), "saved");
    assert.deepEqual(refused.calls.saves, [{ autoSend: false }]);
    assert.equal(spoken(refused).at(-1), "Je m'arrête ici. Ce qui est enregistré reste en place.");
  });
}

test("one approved recap uses one config transaction and reconciles a lost response", async () => {
  let persisted = false;
  const h = makeHarness({
    replies: recapReplies([fr("oui"), fr("oui"), fr("non")]),
    saveConfigTransaction: async (live, startup, config, calls) => {
      calls.saves.push({ ...live });
      persisted = true;
      throw new Error("response proof failed");
    },
    readConfig: async (config) => (persisted ? { ...config, autoSend: false } : { ...config }),
  });
  assert.equal(await start(h), "saved-voice");
  assert.equal(h.calls.transactions.length, 1);
  assert.deepEqual(h.calls.transactions[0], { live: { autoSend: false }, startup: {} });
  assert.equal(spoken(h).some((text) => text.includes("Rien n'a changé")), false);
});

test("an unknown save outcome never claims that nothing changed", async () => {
  let saving = false;
  const h = makeHarness({
    replies: recapReplies([fr("oui"), fr("oui"), fr("non")]),
    saveConfigTransaction: async () => {
      saving = true;
      throw new Error("response proof failed");
    },
    readConfig: async (config) => {
      if (saving) throw new Error("daemon unavailable");
      return { ...config };
    },
  });
  assert.equal(await start(h), "ended");
  assert.equal(spoken(h).at(-1), "Je ne peux pas confirmer l'enregistrement. Vérifiez les réglages.");
  assert.equal(spoken(h).some((text) => text.includes("Rien n'a changé")), false);
});

test("a speech failure after a partial save never says that nothing was saved", async () => {
  const h = makeHarness({
    replies: [fr("français"), fr("change deux choses"), fr("termine"), fr("oui")],
    generate: async () => JSON.stringify({ intent: "set", patch: { speed: 1.05, autoSend: false } }),
    saveConfig: async (patch, config) => ({ ...config, ...patch, speed: 1.2 }),
    speak: async (text) => (text.includes("Je n'ai pas pu enregistrer") ? { error: "device lost" } : whole),
  });
  assert.equal(await start(h), "saved");
  assert.deepEqual(
    h.calls.toasts.map((item) => item.message),
    ["Voice setup stopped. The saved settings stay in place."],
  );
});

const ENGLISH_HINT_PREFIXES = [
  {
    name: "voice kind",
    prefix: [en("guide me"), en("yes"), en("English"), en("no")],
    hint: "You can say: Female, or Male.",
    french: ["féminine", "masculine"],
  },
  {
    name: "sound target",
    prefix: [en("guide me"), en("no")],
    hint: "You can say: The output, or The microphone.",
    french: ["la sortie", "le micro"],
  },
  {
    name: "activation",
    prefix: [en("guide me"), en("yes"), en("English"), en("yes"), en("yes")],
    hint: "You can say: All the time, or Wake word.",
    french: ["en continu", "mot d'activation"],
  },
  {
    name: "sending",
    prefix: [
      en("guide me"),
      en("yes"),
      en("English"),
      en("yes"),
      en("yes"),
      en("all the time"),
    ],
    hint: "You can say: At once, or Review first.",
    french: ["tout de suite", "je relis"],
  },
];

for (const item of ENGLISH_HINT_PREFIXES) {
  test(`English setup speaks the ${item.name} choices in English after two unclear answers`, async () => {
    const h = makeHarness({
      config: { languages: ["en"], spokenLanguages: ["en"] },
      replies: [...item.prefix, en("wibble"), en("wibble"), en("cancel")],
    });
    assert.equal(await start(h), "cancelled");
    const texts = spoken(h);
    const hint = texts.find((text) => text.startsWith("You can say:"));
    assert.equal(hint, item.hint);
    for (const french of item.french) {
      assert.equal(hint.toLowerCase().includes(french.toLowerCase()), false);
    }
  });
}

test("French setup speaks the sound target choices in French after two unclear answers", async () => {
  const h = makeHarness({
    replies: [fr("français"), fr("guide-moi"), fr("non"), fr("wibble"), fr("wibble"), fr("annule")],
  });
  assert.equal(await start(h), "cancelled");
  const hint = spoken(h).find((text) => text.startsWith("Vous pouvez dire :"));
  assert.equal(hint, "Vous pouvez dire : La sortie, ou Le micro.");
});
