import test from "node:test";
import assert from "node:assert/strict";
import * as steps from "../../gui/voice_setup_steps.ts";

const textFr = steps.setupText("fr");
const textEn = steps.setupText("en");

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
const TWO_ENGINES = {
  stt: { active: "phonon", engines: [PHONON_ENGINE, WHISPER_ENGINE] },
  tts: { active: "phonon", engines: [] },
  settings: [],
};
const THREE_ENGINES = {
  stt: { active: "phonon", engines: [PHONON_ENGINE, WHISPER_ENGINE, ACME_ENGINE] },
  tts: { active: "phonon", engines: [] },
  settings: [],
};

test("engine wording fills the installed catalogue sentences and keeps the owner text", () => {
  assert.equal(steps.setupText("fr").engineAsk.includes("{engines}"), true);
  assert.equal(steps.setupText("en").engineAsk.includes("{engines}"), true);
  assert.equal(steps.setupText("fr").helpMain.includes("{help}"), true);
  assert.equal(steps.setupText("en").helpMain.includes("{help}"), true);
  assert.equal(
    steps.setupText("fr", TWO_ENGINES).engineAsk,
    "Quel moteur de reconnaissance vocale voulez-vous utiliser ? Phonon est le choix par défaut, sur processeur. Whisper utilise le GPU quand il est disponible. Un changement s'applique au prochain démarrage.",
  );
  assert.equal(
    steps.setupText("en", TWO_ENGINES).engineAsk,
    "Which speech recognition engine would you like to use? Phonon is the default and runs on the CPU. Whisper uses the GPU when available. A change applies at the next start.",
  );
  assert.equal(
    steps.helpFor("main", "fr", TWO_ENGINES),
    "Si vous parlez une seule langue, je l'utilise directement. Si vous parlez les deux, je reconnais la langue à chaque phrase. Phonon fonctionne sur le processeur. Whisper utilise le GPU.",
  );
  assert.equal(
    steps.helpFor("main", "en", TWO_ENGINES),
    "If you speak one language, I use it directly. If you speak both, I recognise the language of each phrase. Phonon runs on the CPU. Whisper uses the GPU.",
  );
});

test("sttEngineChoices maps installed engines of the catalogue", () => {
  const choices = steps.sttEngineChoices("en", THREE_ENGINES);
  assert.deepEqual(choices.map((item) => item.value), ["phonon", "whisper", "acme"]);
  const acme = choices.find((item) => item.value === "acme");
  assert.equal(acme.label, "Acme in the cloud");
  assert.ok(acme.aliases.includes("acme") && acme.aliases.includes("cloud"));
  assert.equal(steps.sttEngineChoices("fr", THREE_ENGINES).find((item) => item.value === "acme").label, "Acme sur le nuage");
  const missing = {
    stt: { active: "phonon", engines: [PHONON_ENGINE, { ...ACME_ENGINE, installed: false }] },
    tts: { active: "phonon", engines: [] },
    settings: [],
  };
  assert.deepEqual(steps.sttEngineChoices("en", missing).map((item) => item.value), ["phonon"]);
  assert.deepEqual(steps.sttEngineChoices("en", null), []);
  assert.equal(steps.validateSetupValue("sttEngine", "acme", { engines: THREE_ENGINES }), true);
  assert.equal(steps.validateSetupValue("sttEngine", "acme", { engines: missing }), false);
  assert.equal(steps.validateSetupValue("sttEngine", "phonon", {}), false);
  assert.equal(steps.describeSetting("en", "sttEngine", "acme", { engines: THREE_ENGINES }), "Acme recognition");
  assert.equal(steps.describeSetting("fr", "sttEngine", "acme", { engines: THREE_ENGINES }), "reconnaissance Acme");
});

test("voice keys and patch keys come from the voice catalogue", () => {
  const voices = {
    voicesByLanguage: {
      fr: [{ value: "augustin", label: "Augustin (male)", name: "Augustin", gender: "male" }],
      en: [{ value: "zoey", label: "Zoey (female)", name: "Zoey", gender: "female" }],
    },
    configKeysByLanguage: { fr: "acmeVoiceFr", en: "acmeVoiceEn" },
  };
  assert.equal(steps.voiceKeyForLanguage("fr", voices), "acmeVoiceFr");
  assert.equal(steps.voiceKeyForLanguage("en", voices), "acmeVoiceEn");
  assert.equal(steps.voiceKeyForLanguage("fr", {}), "");
  assert.equal(steps.voiceKeyForLanguage("fr", null), "");
  assert.equal(steps.SETUP_CORE_PATCH_KEYS.includes("phononVoiceFr"), false);
  const keys = steps.setupPatchKeys(voices);
  assert.equal(keys.includes("acmeVoiceFr"), true);
  assert.equal(keys.includes("acmeVoiceEn"), true);
  assert.equal(keys.includes("speed"), true);
  assert.deepEqual(steps.setupPatchKeys(null), steps.SETUP_CORE_PATCH_KEYS);
  assert.equal(steps.validateSetupValue("acmeVoiceFr", "augustin", { voices }), true);
  assert.equal(steps.validateSetupValue("acmeVoiceFr", "ghost", { voices }), false);
  assert.equal(steps.validateSetupValue("acmeVoiceFr", "augustin", {}), false);
  assert.equal(steps.describeSetting("fr", "acmeVoiceFr", "augustin", { voices }), "voix Augustin");
  assert.equal(steps.settingLabel("en", "acmeVoiceFr"), "French voice");
});

test("every wording key exists in both languages with the same placeholders and no long dashes", () => {
  assert.deepEqual(Object.keys(textFr).sort(), Object.keys(textEn).sort());
  for (const key of Object.keys(textFr)) {
    assert.equal(typeof textFr[key], "string", key);
    assert.equal(typeof textEn[key], "string", key);
    for (const value of [textFr[key], textEn[key]]) {
      assert.ok(value.length > 0, key);
      assert.equal(/[\u2013\u2014]/.test(value), false, `${key}: ${value}`);
    }
    const placeholders = (value) => (value.match(/\{\w+\}/g) || []).sort();
    assert.deepEqual(placeholders(textFr[key]), placeholders(textEn[key]), key);
  }
});

test("choice questions explain in one short sentence what the choice does or implies", () => {
  const expected = {
    soundAsk: {
      fr: [/Sinon/, /change la sortie ou le micro/],
      en: [/If not/, /change the output or the microphone/],
    },
    soundWhat: {
      fr: [/là où je parle/, /là où je vous écoute/, /essai/],
      en: [/where I speak/, /where I listen/, /test it/],
    },
    soundTryOutput: {
      fr: [/Dites oui pour le garder/],
      en: [/Say yes to keep it/],
    },
    mainAsk: {
      fr: [/plus fiable/, /détecte la langue/],
      en: [/more reliable/, /detects the language/],
    },
    engineAsk: {
      fr: [/par défaut/, /processeur/, /GPU/, /prochain démarrage/],
      en: [/default/, /CPU/, /GPU/, /next start/],
    },
    voiceAsk: {
      fr: [/écouter d'autres/],
      en: [/listen to others/],
    },
    voiceKindQuestion: {
      fr: [/exemples/],
      en: [/examples/],
    },
    voiceOtherLanguage: {
      fr: [/en changer/],
      en: [/change it/],
    },
    paceAsk: {
      fr: [/vitesse de mes réponses/, /plus vite ou plus lentement/],
      en: [/speed of my replies/, /faster or slower/],
    },
    activationAsk: {
      fr: [/tout le temps/, /ignore le reste/],
      en: [/listens constantly/, /ignore everything else/],
    },
    activationPhrase: {
      fr: [/court et clair/, /facile à reconnaître/],
      en: [/short, clear phrase/, /easier to recognise/],
    },
    activationNewPhrase: {
      fr: [/mot court/, /3 à 64 lettres/],
      en: [/short phrase/, /3 to 64 letters/],
    },
    extrasAsk: {
      fr: [/réglages de confort/, /conservés/],
      en: [/comfort settings/, /stay as they are/],
    },
    extrasSilence: {
      fr: [/quand votre tour est fini/],
      en: [/when your turn is finished/],
    },
    extrasTimeout: {
      fr: [/mode vocal/, /minutes/],
      en: [/voice mode/, /minutes/],
    },
    extrasTimeoutNever: {
      fr: [/mode vocal/, /jamais/],
      en: [/voice mode/, /never/],
    },
    extrasTimeoutHowMany: {
      fr: [/Zéro pour ne jamais arrêter/],
      en: [/Zero to never stop/],
    },
    extrasStopWhileSpeaking: {
      fr: [/raccourci clavier/],
      en: [/keyboard shortcut/],
    },
    extrasSpeechRewrite: {
      fr: [/appel au modèle/, /lue telle quelle/],
      en: [/model call/, /read as it is/],
    },
    extrasBeep: {
      fr: [/prêt à écouter/],
      en: [/ready to listen/],
    },
    extrasStopOnLock: {
      fr: [/libère le micro/],
      en: [/releases the microphone/],
    },
    helpMain: {
      fr: [/Phonon fonctionne sur le processeur/, /Whisper utilise le GPU/],
      en: [/Phonon runs on the CPU/, /Whisper uses the GPU/],
    },
    helpActivation: {
      fr: [/En continu, j'écoute tout le temps/],
      en: [/All the time listens constantly/],
    },
  };
  for (const [key, languages] of Object.entries(expected)) {
    for (const language of ["fr", "en"]) {
      const value =
        key === "engineAsk" || key === "helpMain"
          ? steps.setupText(language, TWO_ENGINES)[key]
          : steps.setupText(language)[key];
      assert.equal(typeof value, "string", `${language} ${key}`);
      for (const pattern of languages[language]) {
        assert.match(value, pattern, `${language} ${key}: ${value}`);
      }
    }
  }
});

test("step order and choice aliases follow the setup spec", () => {
  assert.deepEqual(steps.SETUP_STEPS, ["sound", "main", "voice", "pace", "activation", "sending", "extras"]);
  assert.equal(steps.navigationChoices("fr").find((item) => item.value === "cancel").aliases.includes("laisse tomber"), true);
  assert.equal(steps.navigationChoices("en").find((item) => item.value === "skip").aliases.includes("keep it"), true);
  const choices = steps.activationChoices("fr", "Noémie");
  assert.equal(choices.find((item) => item.value === "continuous").aliases.includes("sans mot"), true);
  assert.equal(choices.find((item) => item.value === "wake").aliases.includes("Noémie"), true);
  const sending = steps.sendingChoices("en");
  assert.equal(sending.find((item) => item.value === "review").aliases.includes("let me check"), true);
  const sound = steps.soundTargetChoices("fr");
  assert.equal(sound.find((item) => item.value === "output").aliases.includes("haut-parleur"), true);
  const kind = steps.voiceKindChoices("en");
  assert.equal(kind.find((item) => item.value === "male").aliases.includes("a man"), true);
});

test("spoken language and engine choices follow the setup contract", () => {
  const spokenFr = steps.spokenLanguageChoices("fr");
  assert.deepEqual(spokenFr.map((item) => item.value), ["fr", "en", "both"]);
  assert.deepEqual(steps.spokenLanguagesForChoice("fr", "fr"), ["fr"]);
  assert.deepEqual(steps.spokenLanguagesForChoice("en", "fr"), ["en"]);
  assert.deepEqual(steps.spokenLanguagesForChoice("both", "fr"), ["fr", "en"]);
  assert.deepEqual(steps.spokenLanguagesForChoice("both", "en"), ["en", "fr"]);
  const engines = steps.sttEngineChoices("en", TWO_ENGINES);
  assert.deepEqual(engines.map((item) => item.value), ["phonon", "whisper"]);
  const phononOnly = {
    stt: { active: "phonon", engines: [PHONON_ENGINE, { ...WHISPER_ENGINE, installed: false }] },
    tts: { active: "phonon", engines: [] },
    settings: [],
  };
  const whisperOnly = {
    stt: { active: "whisper", engines: [{ ...PHONON_ENGINE, installed: false }, WHISPER_ENGINE] },
    tts: { active: "phonon", engines: [] },
    settings: [],
  };
  assert.deepEqual(steps.sttEngineChoices("en", phononOnly).map((item) => item.value), ["phonon"]);
  assert.deepEqual(steps.sttEngineChoices("en", whisperOnly).map((item) => item.value), ["whisper"]);
  const context = { languages: ["fr", "en"], engines: TWO_ENGINES };
  assert.equal(steps.validateSetupValue("spokenLanguages", ["fr"], context), true);
  assert.equal(steps.validateSetupValue("spokenLanguages", ["en", "fr"], context), true);
  assert.equal(steps.validateSetupValue("spokenLanguages", ["fr", "fr"], context), false);
  assert.equal(steps.validateSetupValue("spokenLanguages", ["de"], context), false);
  assert.equal(steps.validateSetupValue("sttEngine", "phonon", context), true);
  assert.equal(steps.validateSetupValue("sttEngine", "other", context), false);
  assert.equal(steps.validateSetupValue("sttEngine", "whisper", { engines: { ...TWO_ENGINES, stt: { active: "phonon", engines: [PHONON_ENGINE] } } }), false);
  assert.equal(steps.validateSetupValue("sttEngine", "phonon", { engines: whisperOnly }), false);
  assert.equal(steps.validateSetupValue("sttEngine", "phonon", {}), false);
  assert.equal(steps.validateSetupValue("sttEngine", "phonon", { engines: { stt: { active: "phonon", engines: [] } } }), false);
  assert.match(steps.describeSetting("fr", "spokenLanguages", ["fr"], {}), /français/);
  assert.match(steps.describeSetting("en", "sttEngine", "phonon", {}), /Phonon/);
});

test("engine and spoken-language choices respect catalogued languages", () => {
  const englishOnly = {
    ...ACME_ENGINE,
    id: "english",
    label: "English",
    option: { fr: "Anglais seulement", en: "English only" },
    aliases: { fr: ["english"], en: ["english"] },
    languages: ["en"],
  };
  const frenchOnly = {
    ...ACME_ENGINE,
    id: "french",
    label: "French",
    option: { fr: "Français seulement", en: "French only" },
    aliases: { fr: ["french"], en: ["french"] },
    languages: ["fr"],
  };
  const mixed = {
    stt: { active: "phonon", engines: [PHONON_ENGINE, englishOnly] },
    tts: { active: "phonon", engines: [] },
    settings: [],
  };
  assert.deepEqual(steps.sttEngineChoices("en", mixed, ["fr"]).map((item) => item.value), ["phonon"]);
  assert.deepEqual(steps.sttEngineChoices("en", mixed, ["en"]).map((item) => item.value), ["phonon", "english"]);
  assert.deepEqual(
    steps.sttEngineChoices("en", mixed, ["fr", "en"]).map((item) => item.value),
    ["phonon"],
  );
  assert.deepEqual(
    steps.sttEngineChoices("en", TWO_ENGINES, ["fr"]).map((item) => item.value),
    ["phonon", "whisper"],
  );

  const split = {
    stt: { active: "french", engines: [frenchOnly, englishOnly] },
    tts: { active: "phonon", engines: [] },
    settings: [],
  };
  assert.deepEqual(
    steps.spokenLanguageChoices("en", split).map((item) => item.value),
    ["fr", "en"],
  );
  const english = {
    stt: { active: "english", engines: [englishOnly] },
    tts: { active: "phonon", engines: [] },
    settings: [],
  };
  assert.deepEqual(
    steps.spokenLanguageChoices("en", english).map((item) => item.value),
    ["en"],
  );
  assert.deepEqual(
    steps.spokenLanguageChoices("en", TWO_ENGINES).map((item) => item.value),
    ["fr", "en", "both"],
  );
});

test("device names are shortened from the Windows names", () => {
  assert.equal(steps.deviceName("Speakers (2- FiiO K11)"), "FiiO K11");
  assert.equal(steps.deviceName("LG HDR WQHD+ (NVIDIA High Defin"), "LG HDR WQHD+");
  assert.equal(steps.deviceName("Microphone (Logitech BRIO)"), "Logitech BRIO");
  assert.equal(steps.deviceName("Speakers (Realtek(R) Audio)"), "Realtek(R) Audio");
  assert.equal(steps.deviceName("USB Mic"), "USB Mic");
  const devices = {
    inputs: [{ name: "Microphone (Logitech BRIO)", default: true }],
    outputs: [{ name: "Speakers (2- FiiO K11)" }, { name: "LG HDR WQHD+ (NVIDIA High Defin)", default: true }],
  };
  assert.equal(steps.deviceDisplayName("input", "default", devices), "Logitech BRIO");
  assert.equal(steps.deviceDisplayName("output", "default", devices), "LG HDR WQHD+");
  assert.equal(steps.deviceDisplayName("output", "Speakers (2- FiiO K11)", devices), "FiiO K11");
});

test("pace words are tested in the specified order and pace stays bounded", () => {
  assert.equal(steps.paceIntent("C'est trop vite"), "slower");
  assert.equal(steps.paceIntent("too fast"), "slower");
  assert.equal(steps.paceIntent("trop lent"), "faster");
  assert.equal(steps.paceIntent("too slow"), "faster");
  assert.equal(steps.paceIntent("moins vite"), "slower");
  assert.equal(steps.paceIntent("plus lent, s'il te plaît"), "slower");
  assert.equal(steps.paceIntent("accélère"), "faster");
  assert.equal(steps.paceIntent("plus rapide"), "faster");
  assert.equal(steps.paceIntent("normal"), "normal");
  assert.equal(steps.paceIntent("bonjour"), null);
  assert.equal(steps.adjustPace(1.2, "faster"), 1.35);
  assert.equal(steps.adjustPace(1.2, "slower"), 1.05);
  assert.equal(steps.adjustPace(1.6, "faster"), 1.6);
  assert.equal(steps.adjustPace(0.7, "slower"), 0.7);
  assert.equal(steps.adjustPace(1.55, "faster"), 1.6);
  assert.equal(steps.paceChangeWord("fr", "faster"), "rapide");
  assert.equal(steps.paceChangeWord("fr", "slower"), "lent");
  assert.equal(steps.paceLimitWord("fr", "faster"), "vite");
  assert.equal(steps.paceLimitWord("fr", "slower"), "lentement");
  assert.equal(steps.paceChangeWord("en", "slower"), "slower");
});

test("validators accept good values and refuse bad ones", () => {
  const context = {
    languages: ["fr", "en"],
    devices: {
      inputs: [{ name: "Microphone (Logitech BRIO)" }],
      outputs: [{ name: "Speakers (2- FiiO K11)" }],
    },
    voices: {
      voicesByLanguage: {
        fr: [{ value: "noemie", label: "Noémie (female)", name: "Noémie", gender: "female" }],
        en: [{ value: "easton", label: "Easton (male)", name: "Easton", gender: "male" }],
      },
      configKeysByLanguage: { fr: "phononVoiceFr", en: "phononVoiceEn" },
    },
    engines: TWO_ENGINES,
  };
  const good = {
    inputDevice: "Microphone (Logitech BRIO)",
    outputDevice: "default",
    audioSetup: "headphones",
    phononVoiceFr: "noemie",
    phononVoiceEn: "easton",
    languages: ["en", "fr"],
    speed: 1.35,
    wakeWordEnabled: true,
    wakeWord: "Open Code",
    autoSend: false,
    silenceMs: 900,
    voiceModeTimeoutMinutes: 30,
    stopWhileSpeaking: false,
    speechRewrite: true,
    beepOnStart: false,
    stopOnLock: true,
  };
  for (const [key, value] of Object.entries(good)) {
    assert.equal(steps.validateSetupValue(key, value, context), true, key);
  }
  assert.equal(steps.validateSetupValue("wakeWord", "auto", context), true);
  assert.equal(steps.validateSetupValue("languages", ["fr", "en"], context), true);
  const bad = {
    inputDevice: "Ghost Mic",
    outputDevice: "Not A Speaker",
    audioSetup: "turbo",
    phononVoiceFr: "ghost",
    phononVoiceEn: "noemie",
    languages: ["fr"],
    speed: 0.69,
    wakeWordEnabled: "true",
    wakeWord: "ab",
    autoSend: 1,
    silenceMs: 200,
    voiceModeTimeoutMinutes: 241,
    stopWhileSpeaking: "no",
    speechRewrite: null,
    beepOnStart: 0,
    stopOnLock: "false",
  };
  for (const [key, value] of Object.entries(bad)) {
    assert.equal(steps.validateSetupValue(key, value, context), false, key);
  }
  assert.equal(steps.validateSetupValue("speed", 1.61, context), false);
  assert.equal(steps.validateSetupValue("speed", 0.7, context), true);
  assert.equal(steps.validateSetupValue("wakeWord", "Open\nCode", context), false);
  assert.equal(steps.validateSetupValue("wakeWord", "Ok!", context), true);
  assert.equal(steps.validateSetupValue("port", 9000, context), false);
  assert.equal(steps.validateSetupValue("maxSpeakChars", 500, context), false);
  const cleaned = steps.sanitizeSetupPatch({ ...good, speed: 9, ghost: 1, wakeWordEnabled: "yes" }, context);
  assert.equal("ghost" in cleaned, false);
  assert.equal("speed" in cleaned, false);
  assert.equal("wakeWordEnabled" in cleaned, false);
  assert.equal(cleaned.audioSetup, "headphones");
  assert.equal(steps.isValidWakePhrase("Noémie"), true);
  assert.equal(steps.isValidWakePhrase("ab"), false);
  assert.equal(steps.isValidWakePhrase("123"), false);
});

test("value descriptions and recap use the setup spec wording", () => {
  const context = {
    devices: {
      inputs: [{ name: "Microphone (Logitech BRIO)", default: true }],
      outputs: [{ name: "Speakers (2- FiiO K11)", default: true }],
    },
    voices: {
      voicesByLanguage: {
        fr: [{ value: "augustin", label: "Augustin (male)", name: "Augustin", gender: "male" }],
        en: [{ value: "zoey", label: "Zoey (female)", name: "Zoey", gender: "female" }],
      },
      configKeysByLanguage: { fr: "phononVoiceFr", en: "phononVoiceEn" },
    },
    base: { speed: 1.2 },
  };
  assert.equal(steps.describeSetting("fr", "phononVoiceFr", "augustin", context), "voix Augustin");
  assert.equal(steps.describeSetting("fr", "speed", 1.05, context), "un peu plus lente");
  assert.equal(steps.describeSetting("en", "speed", 1.35, context), "a little faster");
  assert.equal(steps.describePatch("fr", { phononVoiceFr: "augustin", speed: 1.05 }, context), "voix Augustin, un peu plus lente");
  assert.equal(steps.describeSetting("fr", "inputDevice", "default", context), "micro Logitech BRIO");
  assert.equal(steps.describeSetting("en", "outputDevice", "default", context), "output FiiO K11");
  assert.equal(steps.describeSetting("fr", "silenceMs", 1200, context), "pause de 1.2 secondes");
  assert.equal(steps.describeSetting("fr", "voiceModeTimeoutMinutes", 0, context), "sans arrêt automatique");
  assert.equal(steps.describeSetting("en", "languages", ["en", "fr"], context), "English first");
  assert.equal(steps.settingLabel("en", "speed"), "speed");
  assert.equal(
    steps.recapText("fr", ["voix Augustin", "un peu plus lente"]),
    "Je résume : voix Augustin, un peu plus lente. J'enregistre ?",
  );
  const long = steps.recapText("en", ["a", "b", "c", "d", "e"]);
  assert.ok(long.startsWith("To sum up: a, b, c, d."));
  assert.ok(long.endsWith("Shall I save?"));
  assert.ok(long.includes("e"));
});

test("wake phrase, recommendations and number answers", () => {
  const voices = {
    voicesByLanguage: {
      fr: [{ value: "coralie", label: "Coralie (female)", name: "Coralie", gender: "female" }],
      en: [{ value: "easton", label: "Easton (male)", name: "Easton", gender: "male" }],
    },
  };
  assert.equal(steps.activeWakePhrase({ languages: ["fr", "en"], wakeWord: "auto", phononVoiceFr: "coralie" }, voices), "Coralie");
  assert.equal(steps.activeWakePhrase({ languages: ["en", "fr"], wakeWord: "auto", phononVoiceEn: "easton" }, voices), "Easton");
  assert.equal(steps.activeWakePhrase({ languages: ["fr"], wakeWord: "Open Code" }, voices), "Open Code");
  assert.equal(steps.currentVoice({ phononVoiceFr: "coralie" }, "fr", voices).name, "Coralie");
  assert.equal(steps.recommendWakeWord({ audioSetup: "auto" }, { effectiveSetup: "speakers" }), true);
  assert.equal(steps.recommendWakeWord({ audioSetup: "auto" }, { effectiveSetup: "headphones" }), false);
  assert.equal(steps.recommendWakeWord({ audioSetup: "speakers" }, {}), true);
  assert.equal(steps.configuredLanguages({ languages: ["fr", "en"] }).join(","), "fr,en");
  assert.equal(steps.configuredLanguages({ languages: ["en"] }).join(","), "en");
  assert.equal(steps.parseNumberAnswer("quarante cinq"), 45);
  assert.equal(steps.parseNumberAnswer("30"), 30);
  assert.equal(steps.parseNumberAnswer("zéro"), 0);
  assert.equal(steps.parseNumberAnswer("beaucoup"), null);
});

test("help text is combined with the question without a double period", () => {
  const combined = steps.helpQuestion("pace", "fr", textFr.paceAsk);
  assert.equal(combined.startsWith("Dites plus vite, plus lentement, ou oui si c'est bien. "), true);
  assert.equal(combined.includes(".."), false);
  assert.equal(steps.helpFor("extras", "en"), textEn.helpExtras);
});
