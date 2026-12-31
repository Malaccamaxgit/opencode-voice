// Pure wording, choices, validation and value descriptions for guided Voice Setup.
// No state and no host calls.

const SETUP_STEPS: SetupStepId[] = ["sound", "main", "voice", "pace", "activation", "sending", "extras"];
const SETUP_CORE_PATCH_KEYS = [
  "inputDevice",
  "outputDevice",
  "audioSetup",
  "languages",
  "spokenLanguages",
  "sttEngine",
  "speed",
  "wakeWordEnabled",
  "wakeWord",
  "autoSend",
  "silenceMs",
  "voiceModeTimeoutMinutes",
  "stopWhileSpeaking",
  "speechRewrite",
  "beepOnStart",
  "stopOnLock",
] as const;

function voiceConfigKeysByLanguage(voices: VoiceCatalogue | null | undefined): Record<string, string> {
  const map = voices && voices.configKeysByLanguage;
  const out: Record<string, string> = {};
  if (!map || typeof map !== "object") return out;
  for (const [language, key] of Object.entries(map)) {
    if (typeof key === "string" && key) out[language] = key;
  }
  return out;
}

function voiceConfigKeys(voices: VoiceCatalogue | null | undefined): string[] {
  const keys: string[] = [];
  for (const key of Object.values(voiceConfigKeysByLanguage(voices))) {
    if (!keys.includes(key)) keys.push(key);
  }
  return keys;
}

function setupPatchKeys(voices: VoiceCatalogue | null | undefined): string[] {
  const keys: string[] = [...SETUP_CORE_PATCH_KEYS];
  const anchor = keys.indexOf("languages");
  const voiceKeys = voiceConfigKeys(voices).filter((key) => !keys.includes(key));
  keys.splice(anchor >= 0 ? anchor : keys.length, 0, ...voiceKeys);
  return keys;
}

const PACE_STEP = 0.15;
const PACE_MIN = 0.7;
const PACE_MAX = 1.6;

const WORDING: Record<SetupLanguage, Record<string, string>> = {
  fr: {
    languageFrench: "Bonjour ! Voulez-vous faire la configuration en français ?",
    languageEnglish: "Or would you prefer English?",
    opening: "Très bien. Dites-moi ce que vous aimeriez changer, ou dites guide moi.",
    openingPatchContinue: "On continue avec le reste.",
    soundAsk: "Je vous parle sur {output} et je vous écoute avec {input}. On garde ça ? Sinon, on change la sortie ou le micro.",
    soundWhat: "On change la sortie, là où je parle, ou le micro, là où je vous écoute ? Je fais un essai ensuite.",
    soundChoose: "J'ai {a}, {b} ou {c}. Laquelle ?",
    soundChooseTwo: "J'ai {a} ou {b}. Laquelle ?",
    soundChooseOne: "J'ai {a}. Laquelle ?",
    soundMore: "Ou dites : suivant.",
    soundTryOutput: "Voici {name}. Vous m'entendez bien ? Dites oui pour le garder.",
    soundTryMicrophone: "J'écoute avec {name}. Dites oui si tout va bien.",
    soundRevert: "Je n'ai pas eu de réponse claire. Je reviens à {old}.",
    mainAsk: "Quelle langue parlez-vous : français, anglais, ou les deux ? Une seule langue est plus fiable. Les deux détecte la langue à chaque phrase.",
    engineAsk:
      "Quel moteur de reconnaissance vocale voulez-vous utiliser ? {engines} Un changement s'applique au prochain démarrage.",
    voicesUnavailable: "Les voix ne sont pas disponibles.",
    voiceAsk: "Ma voix actuelle est {name}. Vous voulez la garder ? Vous pouvez aussi en écouter d'autres.",
    voiceKindQuestion: "Plutôt une voix féminine, ou masculine ? Je vous fais écouter des exemples.",
    voiceSample: "Bonjour, je suis {name}.",
    voiceChoose: "Laquelle préférez-vous ? Ou dites : suivante.",
    voiceChosen: "Entendu, je suis {name}.",
    voiceOtherLanguage: "Et pour l'anglais, je garde {name} ? Vous pouvez aussi en changer.",
    paceAsk: "C'est la vitesse de mes réponses. Est-ce que ce rythme vous convient ? Dites plus vite ou plus lentement.",
    paceChanged: "Voilà, un peu plus {direction}. C'est mieux ?",
    paceLimit: "Je ne peux pas aller plus {direction}. On garde ça ?",
    activationAsk: "Voulez-vous que j'écoute en continu, ou seulement quand vous dites {wake} ? En continu, j'écoute tout le temps. Avec le mot d'activation, j'ignore le reste.",
    activationSpeakers: "Avec des haut-parleurs, je conseille le mot d'activation.",
    activationPhrase: "Un mot court et clair est plus facile à reconnaître. On garde {wake}, ou vous préférez un autre mot ?",
    activationNewPhrase: "Quel mot voulez-vous dire ? Choisissez un mot court, de 3 à 64 lettres.",
    activationTry: "Essayons. Dites : {wake}.",
    activationWorked: "Parfait, je vous reconnais.",
    activationFailed: "Je l'entends mal. Je conseille {auto}. On prend {auto} ?",
    sendingAsk:
      "Quand vous avez fini de parler, j'envoie tout de suite, ou vous relisez d'abord ? L'envoi direct est plus fluide, mais tout ce que le micro entend peut devenir une demande.",
    extrasAsk: "Pour le reste, ce sont des réglages de confort. Vos réglages actuels sont conservés. Voulez-vous les passer en revue ?",
    extrasSilence: "C'est ce qui décide quand votre tour est fini. Quand vous faites une pause, j'attends {s} secondes. Plus court, plus long, ou on garde ?",
    extrasTimeout: "Sans parole, le mode vocal s'arrête après {n} minutes. Ça vous va ?",
    extrasTimeoutNever: "Sans parole, le mode vocal ne s'arrête jamais. Ça vous va ?",
    extrasTimeoutHowMany: "Combien de minutes ? Zéro pour ne jamais arrêter.",
    extrasStopWhileSpeaking: "Pendant que je parle, voulez-vous pouvoir dire stop ? Sinon, le raccourci clavier reste disponible.",
    extrasSpeechRewrite: "Quand une réponse contient du code, je la reformule pour l'oral ? Ça ajoute un appel au modèle. Sinon, la réponse est lue telle quelle.",
    extrasBeep: "Un petit son quand je suis prêt à écouter ?",
    extrasStopOnLock: "Je m'arrête quand Windows se verrouille ? Ça libère le micro.",
    nothingChanged: "Rien n'a changé, tout est prêt.",
    recap: "Je résume : {changes}. J'enregistre ?",
    recapNo: "Que voulez-vous modifier ? Ou dites : annule.",
    saved: "C'est enregistré. On commence à parler maintenant ?",
    restartRequired: "Le changement de moteur de reconnaissance s'appliquera au prochain démarrage du daemon.",
    mismatch: "Je n'ai pas pu enregistrer {settings}. Le reste est en place.",
    saveFailed: "L'enregistrement a échoué. Rien n'a changé.",
    saveUnknown: "Je ne peux pas confirmer l'enregistrement. Vérifiez les réglages.",
    end: "Très bien. À bientôt !",
    cancelled: "D'accord, je n'ai rien changé.",
    firstUnclear: "Je n'ai pas bien compris. {question}",
    secondUnclear: "Vous pouvez dire : {choiceA}, ou {choiceB}.",
    thirdUnclear: "On garde le réglage actuel, et on continue.",
    firstSilence: "Vous êtes toujours là ?",
    secondSilence: "Je m'arrête ici. Rien n'a changé.",
    stoppedAfterSave: "Je m'arrête ici. Ce qui est enregistré reste en place.",
    helpSound: "Je peux utiliser le son et le micro de Windows, ou un appareil précis.",
    helpMain:
      "Si vous parlez une seule langue, je l'utilise directement. Si vous parlez les deux, je reconnais la langue à chaque phrase. {help}",
    helpVoice: "Chaque langue a sa propre voix. Vous pouvez en écouter plusieurs.",
    helpPace: "Dites plus vite, plus lentement, ou oui si c'est bien.",
    helpActivation: "En continu, j'écoute tout le temps. Avec un mot d'activation, j'ignore tout ce qui ne commence pas par ce mot.",
    helpSending: "La relecture vous laisse corriger le texte avant de l'envoyer.",
    helpExtras: "Ce sont des réglages de confort. Les valeurs actuelles conviennent à la plupart des gens.",
    yes: "oui",
    no: "non",
    next: "suivante",
    ack0: "D'accord.",
    ack1: "Entendu.",
    ack2: "Très bien.",
    ack3: "Parfait.",
    descInputDevice: "micro {name}",
    descOutputDevice: "sortie {name}",
    descHeadphones: "mode casque",
    descSpeakers: "mode haut-parleurs",
    descAuto: "mode automatique",
    descVoice: "voix {name}",
    descLanguageFirst: "{language} en premier",
    descSpokenFr: "je parle français",
    descSpokenEn: "je parle anglais",
    descSpokenBoth: "je parle français et anglais",
    descSpeedFaster: "un peu plus rapide",
    descSpeedSlower: "un peu plus lente",
    descSpeedNormal: "vitesse normale",
    descSpeedValue: "vitesse {value}x",
    descWakeOn: "mot d'activation activé",
    descWakeOff: "mot d'activation désactivé",
    descWakePhrase: "mot d'activation : {phrase}",
    descAutoSendOn: "envoi direct",
    descAutoSendOff: "relecture avant envoi",
    descSilence: "pause de {s} secondes",
    descTimeout: "arrêt après {n} minutes",
    descTimeoutNever: "sans arrêt automatique",
    descStopWhileSpeakingOn: "arrêt à la voix activé",
    descStopWhileSpeakingOff: "arrêt à la voix désactivé",
    descSpeechRewriteOn: "réécriture pour l'oral activée",
    descSpeechRewriteOff: "réécriture pour l'oral désactivée",
    descBeepOnStartOn: "bip au démarrage activé",
    descBeepOnStartOff: "bip au démarrage désactivé",
    descStopOnLockOn: "arrêt au verrouillage activé",
    descStopOnLockOff: "arrêt au verrouillage désactivé",
    wakePhraseNow: "Le mot d'activation est {wake}.",
    labelInputDevice: "micro",
    labelOutputDevice: "sortie",
    labelAudioSetup: "mode audio",
    labelVoiceFr: "voix française",
    labelVoiceEn: "voix anglaise",
    labelLanguages: "langue principale",
    labelSpokenLanguages: "langue parlée",
    labelSttEngine: "moteur de reconnaissance",
    labelSpeed: "vitesse",
    labelWakeWordEnabled: "mot d'activation",
    labelWakeWord: "mot d'activation",
    labelAutoSend: "envoi",
    labelSilenceMs: "pause",
    labelVoiceModeTimeoutMinutes: "délai",
    labelStopWhileSpeaking: "arrêt à la voix",
    labelSpeechRewrite: "réécriture",
    labelBeepOnStart: "bip",
    labelStopOnLock: "verrouillage",
    langFr: "français",
    langEn: "anglais",
    langBoth: "les deux",
  },
  en: {
    languageFrench: "Bonjour ! Voulez-vous faire la configuration en français ?",
    languageEnglish: "Or would you prefer English?",
    opening: "Great. Tell me what you would like to change, or say: guide me.",
    openingPatchContinue: "Let's go through the rest.",
    soundAsk: "I am speaking through {output} and listening with {input}. Shall we keep that? If not, we can change the output or the microphone.",
    soundWhat: "Change the output, where I speak, or the microphone, where I listen? I will test it afterwards.",
    soundChoose: "I have {a}, {b} or {c}. Which one?",
    soundChooseTwo: "I have {a} or {b}. Which one?",
    soundChooseOne: "I have {a}. Which one?",
    soundMore: "Or say: next.",
    soundTryOutput: "This is {name}. Can you hear me? Say yes to keep it.",
    soundTryMicrophone: "I am listening with {name}. Say yes if all is well.",
    soundRevert: "I did not get a clear answer. I am going back to {old}.",
    mainAsk: "Which language do you speak: French, English, or both? One language is more reliable. Both detects the language of each phrase.",
    engineAsk:
      "Which speech recognition engine would you like to use? {engines} A change applies at the next start.",
    voicesUnavailable: "Voices are unavailable.",
    voiceAsk: "My current voice is {name}. Would you like to keep it? You can listen to others too.",
    voiceKindQuestion: "Would you prefer a female voice, or a male one? I will play a few examples.",
    voiceSample: "Hello, I am {name}.",
    voiceChoose: "Which one do you prefer? Or say: next.",
    voiceChosen: "All right, I am {name}.",
    voiceOtherLanguage: "And for French, shall I keep {name}? You can change it too.",
    paceAsk: "This is the speed of my replies. Is this pace right for you? Say faster or slower.",
    paceChanged: "There, a little {direction}. Is that better?",
    paceLimit: "I cannot go any {direction}. Shall we keep this?",
    activationAsk: "Should I listen all the time, or only when you say {wake}? All the time listens constantly. With the wake word, I ignore everything else.",
    activationSpeakers: "With speakers, I recommend the wake word.",
    activationPhrase: "A short, clear phrase is easier to recognise. Shall we keep {wake}, or would you like another phrase?",
    activationNewPhrase: "What would you like to say? Choose a short phrase, 3 to 64 letters.",
    activationTry: "Let's try it. Say: {wake}.",
    activationWorked: "Perfect, I recognised you.",
    activationFailed: "I do not hear it well. I recommend {auto}. Shall we use {auto}?",
    sendingAsk:
      "When you finish speaking, should I send it at once, or would you review it first? Sending at once is smoother, but anything the microphone hears can become a request.",
    extrasAsk: "The rest are comfort settings. Your current values stay as they are. Would you like to go through them?",
    extrasSilence: "This decides when your turn is finished. When you pause, I wait {s} seconds. Shorter, longer, or keep it?",
    extrasTimeout: "Without speech, voice mode stops after {n} minutes. Is that fine?",
    extrasTimeoutNever: "Without speech, voice mode never stops. Is that fine?",
    extrasTimeoutHowMany: "How many minutes? Zero to never stop.",
    extrasStopWhileSpeaking: "While I speak, would you like to be able to say stop? Otherwise the keyboard shortcut still works.",
    extrasSpeechRewrite: "When an answer contains code, shall I rephrase it for speech? This adds one model call. Otherwise the answer is read as it is.",
    extrasBeep: "A short sound when I am ready to listen?",
    extrasStopOnLock: "Shall I stop when Windows locks? That releases the microphone.",
    nothingChanged: "Nothing has changed. You are all set.",
    recap: "To sum up: {changes}. Shall I save?",
    recapNo: "What would you like to change? Or say: cancel.",
    saved: "Saved. Shall we start talking now?",
    restartRequired: "The recognition engine change will apply the next time the daemon starts.",
    mismatch: "I could not save {settings}. The rest is in place.",
    saveFailed: "Saving failed. Nothing has changed.",
    saveUnknown: "I cannot confirm the save. Check the settings.",
    end: "All right. Talk to you soon!",
    cancelled: "All right, I have not changed anything.",
    firstUnclear: "I did not quite get that. {question}",
    secondUnclear: "You can say: {choiceA}, or {choiceB}.",
    thirdUnclear: "We will keep the current setting and move on.",
    firstSilence: "Are you still there?",
    secondSilence: "I will stop here. Nothing has changed.",
    stoppedAfterSave: "I will stop here. What was saved stays in place.",
    helpSound: "I can use the Windows sound devices, or one specific device.",
    helpMain:
      "If you speak one language, I use it directly. If you speak both, I recognise the language of each phrase. {help}",
    helpVoice: "Each language has its own voice. You can listen to several.",
    helpPace: "Say faster, slower, or yes if it is fine.",
    helpActivation: "All the time listens constantly. With a wake word, I ignore everything that does not start with it.",
    helpSending: "Review lets you correct the text before it is sent.",
    helpExtras: "These are comfort settings. The current values suit most people.",
    yes: "yes",
    no: "no",
    next: "next",
    ack0: "All right.",
    ack1: "Got it.",
    ack2: "Great.",
    ack3: "Perfect.",
    descInputDevice: "microphone {name}",
    descOutputDevice: "output {name}",
    descHeadphones: "headphones mode",
    descSpeakers: "speakers mode",
    descAuto: "automatic mode",
    descVoice: "voice {name}",
    descLanguageFirst: "{language} first",
    descSpokenFr: "I speak French",
    descSpokenEn: "I speak English",
    descSpokenBoth: "I speak French and English",
    descSpeedFaster: "a little faster",
    descSpeedSlower: "a little slower",
    descSpeedNormal: "normal speed",
    descSpeedValue: "speed {value}x",
    descWakeOn: "wake word on",
    descWakeOff: "wake word off",
    descWakePhrase: "wake word: {phrase}",
    descAutoSendOn: "sent at once",
    descAutoSendOff: "reviewed first",
    descSilence: "{s} second pause",
    descTimeout: "stops after {n} minutes",
    descTimeoutNever: "never stops automatically",
    descStopWhileSpeakingOn: "voice stop on",
    descStopWhileSpeakingOff: "voice stop off",
    descSpeechRewriteOn: "speech rewrite on",
    descSpeechRewriteOff: "speech rewrite off",
    descBeepOnStartOn: "start beep on",
    descBeepOnStartOff: "start beep off",
    descStopOnLockOn: "stop on lock on",
    descStopOnLockOff: "stop on lock off",
    wakePhraseNow: "The wake word is {wake}.",
    labelInputDevice: "microphone",
    labelOutputDevice: "output",
    labelAudioSetup: "audio mode",
    labelVoiceFr: "French voice",
    labelVoiceEn: "English voice",
    labelLanguages: "main language",
    labelSpokenLanguages: "spoken language",
    labelSttEngine: "recognition engine",
    labelSpeed: "speed",
    labelWakeWordEnabled: "wake word",
    labelWakeWord: "wake word",
    labelAutoSend: "sending",
    labelSilenceMs: "pause",
    labelVoiceModeTimeoutMinutes: "timeout",
    labelStopWhileSpeaking: "voice stop",
    labelSpeechRewrite: "speech rewrite",
    labelBeepOnStart: "start beep",
    labelStopOnLock: "lock stop",
    langFr: "French",
    langEn: "English",
    langBoth: "both",
  },
};

const NAVIGATION: Record<SetupLanguage, Record<string, string[]>> = {
  fr: {
    repeat: ["répète", "répétez", "pardon"],
    back: ["retour", "reviens en arrière", "précédent"],
    skip: ["passe", "passer", "garde", "on garde"],
    help: ["aide", "explique", "c'est quoi"],
    cancel: ["annule", "annuler", "laisse tomber"],
    finish: ["c'est tout", "j'ai fini", "termine"],
  },
  en: {
    repeat: ["repeat", "say again", "pardon"],
    back: ["back", "go back", "previous"],
    skip: ["skip", "keep", "keep it"],
    help: ["help", "explain", "what is that"],
    cancel: ["cancel", "never mind"],
    finish: ["that's all", "I'm done", "finish"],
  },
};

function fill(template: string, params: Record<string, string | number>): string {
  return String(template).replace(/\{(\w+)\}/g, (match, key) => (key in params ? String(params[key]) : match));
}

function engineSentences(
  engines: EngineCatalogue | null | undefined,
  language: SetupLanguage,
  field: "ask" | "help",
): string {
  const list = engines && engines.stt && Array.isArray(engines.stt.engines) ? engines.stt.engines : [];
  return list
    .filter((engine) => engine && engine.installed === true)
    .map((engine) => {
      const texts = engine[field];
      return texts && typeof texts === "object" ? String(texts[language] || "").trim() : "";
    })
    .filter(Boolean)
    .join(" ");
}

function fillEnginePlaceholders(template: string, language: SetupLanguage, engines: EngineCatalogue | null | undefined): string {
  const withEngines = template.includes("{engines}")
    ? fill(template, { engines: engineSentences(engines, language, "ask") })
    : template;
  const withHelp = withEngines.includes("{help}")
    ? fill(withEngines, { help: engineSentences(engines, language, "help") })
    : withEngines;
  return withHelp.replace(/ {2,}/g, " ").trim();
}

function setupText(language: SetupLanguage, engines?: EngineCatalogue | null): Record<string, string> {
  const base = WORDING[language === "en" ? "en" : "fr"];
  if (engines === undefined) return base;
  const text = setupText(language);
  return {
    ...text,
    engineAsk: fillEnginePlaceholders(text.engineAsk, language === "en" ? "en" : "fr", engines),
    helpMain: fillEnginePlaceholders(text.helpMain, language === "en" ? "en" : "fr", engines),
  };
}

function normalizeText(text: unknown): string {
  return String(text === undefined || text === null ? "" : text)
    .normalize("NFD")
    .replace(/\p{M}/gu, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, " ")
    .trim();
}

function helpFor(step: SetupStepId, language: SetupLanguage, engines?: EngineCatalogue | null): string {
  const key =
    step === "sound"
      ? "helpSound"
      : step === "main"
        ? "helpMain"
        : step === "voice"
          ? "helpVoice"
          : step === "pace"
            ? "helpPace"
            : step === "activation"
              ? "helpActivation"
              : step === "sending"
                ? "helpSending"
                : "helpExtras";
  return setupText(language, engines === undefined ? null : engines)[key];
}

function helpQuestion(
  step: SetupStepId,
  language: SetupLanguage,
  question: string,
  engines?: EngineCatalogue | null,
): string {
  const help = helpFor(step, language, engines).replace(/\.\s*$/, "");
  return `${help}. ${question}`;
}

function navigationChoices(language: SetupLanguage): VoiceOption[] {
  const words = NAVIGATION[language === "en" ? "en" : "fr"];
  return ["repeat", "back", "skip", "help", "cancel", "finish"].map((action) => ({
    label: words[action][0],
    value: action,
    aliases: words[action].slice(),
  }));
}

function activationChoices(language: SetupLanguage, wake: string): VoiceOption[] {
  if (language === "en") {
    return [
      {
        label: "All the time",
        value: "continuous",
        aliases: ["all the time", "continuously", "no wake word"],
      },
      {
        label: "Wake word",
        value: "wake",
        aliases: ["wake word", "only when I say it", wake].filter(Boolean),
      },
    ];
  }
  return [
    {
      label: "En continu",
      value: "continuous",
      aliases: ["en continu", "tout le temps", "toujours en écoute", "sans mot"],
    },
    {
      label: "Mot d'activation",
      value: "wake",
      aliases: ["mot d'activation", "seulement quand je le dis", "avec le mot", wake].filter(Boolean),
    },
  ];
}

function sendingChoices(language: SetupLanguage): VoiceOption[] {
  if (language === "en") {
    return [
      { label: "At once", value: "direct", aliases: ["at once", "right away", "send it", "automatically"] },
      { label: "Review first", value: "review", aliases: ["review", "review first", "let me check"] },
    ];
  }
  return [
    { label: "Tout de suite", value: "direct", aliases: ["tout de suite", "direct", "envoie", "automatiquement"] },
    { label: "Je relis", value: "review", aliases: ["je relis", "relire", "d'abord relire", "vérifier"] },
  ];
}

function engineCoversLanguages(engine: EngineOption, languages: string[]): boolean {
  const supported = engine.languages;
  if (!Array.isArray(supported)) return true;
  return languages.every((code) => supported.includes(code));
}

function spokenLanguageChoices(language: SetupLanguage, engines?: EngineCatalogue | null): VoiceOption[] {
  const all =
    language === "en"
      ? [
          { label: "French", value: "fr", aliases: ["french", "francais", "français", "fr", "only french"] },
          { label: "English", value: "en", aliases: ["english", "anglais", "en", "only english"] },
          { label: "Both", value: "both", aliases: ["both", "both languages", "french and english", "les deux", "français et anglais"] },
        ]
      : [
          { label: "Français", value: "fr", aliases: ["français", "francais", "french", "fr", "seulement français"] },
          { label: "Anglais", value: "en", aliases: ["anglais", "english", "en", "seulement anglais"] },
          { label: "Les deux", value: "both", aliases: ["les deux", "both", "français et anglais", "french and english"] },
        ];
  if (!engines || !engines.stt || !Array.isArray(engines.stt.engines)) return all;
  const installed = engines.stt.engines.filter((engine) => engine && engine.installed === true);
  return all.filter((choice) => {
    const needed = choice.value === "both" ? ["fr", "en"] : [String(choice.value)];
    return installed.some((engine) => engineCoversLanguages(engine, needed));
  });
}

function spokenLanguagesForChoice(value: unknown, setupLanguage: SetupLanguage): SetupLanguage[] {
  const choice = String(value || "").toLowerCase();
  if (choice === "fr") return ["fr"];
  if (choice === "en") return ["en"];
  if (choice === "both") return setupLanguage === "en" ? ["en", "fr"] : ["fr", "en"];
  return ["fr", "en"];
}

function sttEngineChoices(
  language: SetupLanguage,
  engines: EngineCatalogue | null | undefined,
  spokenLanguages: string[] = [],
): VoiceOption[] {
  const list = engines && engines.stt && Array.isArray(engines.stt.engines) ? engines.stt.engines : [];
  const result: VoiceOption[] = [];
  for (const engine of list) {
    if (!engine || engine.installed !== true) continue;
    if (!engineCoversLanguages(engine, spokenLanguages)) continue;
    const labelText = engine.option && typeof engine.option === "object" ? engine.option[language] : "";
    const aliasList = engine.aliases && Array.isArray(engine.aliases[language]) ? engine.aliases[language] : [];
    const aliases = aliasList.filter((item): item is string => typeof item === "string" && item.length > 0);
    result.push({
      label: String(labelText || engine.label || engine.id),
      value: String(engine.id),
      aliases: aliases.slice(),
    });
  }
  return result;
}

function voiceKindChoices(language: SetupLanguage): VoiceOption[] {
  if (language === "en") {
    return [
      { label: "Female", value: "female", aliases: ["female", "a woman", "feminine"] },
      { label: "Male", value: "male", aliases: ["male", "a man", "masculine"] },
    ];
  }
  return [
    { label: "Féminine", value: "female", aliases: ["féminine", "femme", "une femme"] },
    { label: "Masculine", value: "male", aliases: ["masculine", "homme", "un homme"] },
  ];
}

function soundTargetChoices(language: SetupLanguage): VoiceOption[] {
  if (language === "en") {
    return [
      { label: "The output", value: "output", aliases: ["output", "sound", "speaker"] },
      { label: "The microphone", value: "microphone", aliases: ["microphone", "input"] },
    ];
  }
  return [
    { label: "La sortie", value: "output", aliases: ["la sortie", "le son", "haut-parleur"] },
    { label: "Le micro", value: "microphone", aliases: ["le micro", "l'entrée"] },
  ];
}

function configuredLanguages(config: VoiceConfig | null | undefined): SetupLanguage[] {
  const raw = config && Array.isArray(config.languages) ? config.languages : [];
  const result: SetupLanguage[] = [];
  for (const item of raw) {
    const code = String(item || "").toLowerCase().slice(0, 2);
    if ((code === "fr" || code === "en") && !result.includes(code)) result.push(code);
  }
  if (result.length === 0) return ["fr", "en"];
  return result;
}

function voiceKeyForLanguage(language: SetupLanguage, voices: VoiceCatalogue | null | undefined): string {
  const map = voiceConfigKeysByLanguage(voices);
  return map[language] || "";
}

function voicesForLanguage(language: SetupLanguage, voices: VoiceCatalogue | null | undefined): Array<{
  value: string;
  label: string;
  name: string;
  gender: "female" | "male";
  wakeAliases: string[];
}> {
  const catalogue = voices && voices.voicesByLanguage ? voices.voicesByLanguage : {};
  const list = Array.isArray(catalogue[language]) ? catalogue[language]! : [];
  return list.map((voice) => {
    const label = String(voice.label || voice.value);
    const gender = voice.gender === "male" ? "male" : voice.gender === "female" ? "female" : /\bmale\b/i.test(label) ? "male" : "female";
    const wakeAliases = Array.isArray(voice.wakeAliases)
      ? voice.wakeAliases.filter((alias): alias is string => typeof alias === "string" && alias.length > 0)
      : [];
    return {
      value: String(voice.value),
      label,
      name: String(voice.name || label || voice.value),
      gender,
      wakeAliases,
    };
  });
}

function voiceWakeAliases(voices: VoiceCatalogue | null | undefined, name: string): string[] {
  const wanted = normalizeText(name);
  if (!wanted) return [];
  const catalogue = voices && voices.voicesByLanguage ? voices.voicesByLanguage : {};
  for (const list of Object.values(catalogue)) {
    if (!Array.isArray(list)) continue;
    for (const voice of list) {
      const voiceName = String((voice && (voice.name || voice.label || voice.value)) || "");
      if (normalizeText(voiceName) !== wanted) continue;
      const aliases = voice && Array.isArray(voice.wakeAliases) ? voice.wakeAliases : [];
      return aliases.filter((alias): alias is string => typeof alias === "string" && alias.length > 0);
    }
  }
  return [];
}

function defaultVoiceName(voices: VoiceCatalogue | null | undefined, language: SetupLanguage): string {
  const list = voicesForLanguage(language, voices);
  const defaults = voices && voices.defaults && typeof voices.defaults === "object" ? voices.defaults : {};
  const defaultId = String(defaults[language] || "");
  const entry = list.find((voice) => voice.value === defaultId) || list[0];
  if (entry) return entry.name;
  return defaultId ? defaultId.charAt(0).toUpperCase() + defaultId.slice(1) : "";
}

function voiceName(language: SetupLanguage, value: unknown, voices: VoiceCatalogue | null | undefined): string {
  const wanted = String(value || "");
  const found = voicesForLanguage(language, voices).find((voice) => voice.value === wanted);
  if (found) return found.name;
  if (wanted) return wanted.charAt(0).toUpperCase() + wanted.slice(1);
  return defaultVoiceName(voices, language);
}

function currentVoice(config: VoiceConfig | null | undefined, language: SetupLanguage, voices: VoiceCatalogue | null | undefined) {
  const list = voicesForLanguage(language, voices);
  const key = voiceKeyForLanguage(language, voices);
  const value = String(config && key ? config[key] || "" : "");
  const defaults = voices && voices.defaults && typeof voices.defaults === "object" ? voices.defaults : {};
  const defaultId = String(defaults[language] || "");
  const fallbackName = defaultVoiceName(voices, language);
  return (
    list.find((voice) => voice.value === value) ||
    list.find((voice) => voice.value === defaultId) ||
    list[0] || {
      value: value || defaultId,
      label: value || defaultId,
      name: value ? value.charAt(0).toUpperCase() + value.slice(1) : fallbackName,
      gender: "female" as const,
    }
  );
}

function activeWakePhrase(config: VoiceConfig | null | undefined, voices: VoiceCatalogue | null | undefined): string {
  const raw = config && typeof config.wakeWord === "string" ? config.wakeWord.trim() : "auto";
  if (raw && raw.toLowerCase() !== "auto") return raw;
  const primary = configuredLanguages(config)[0];
  const key = voiceKeyForLanguage(primary, voices);
  const value = config && key ? config[key] : "";
  return voiceName(primary, value, voices);
}

function isValidWakePhrase(value: unknown): boolean {
  if (typeof value !== "string" || !value || value !== value.trim()) return false;
  if (value.length < 3 || value.length > 64) return false;
  if (/[\r\n\t]/.test(value)) return false;
  return /[A-Za-zÀ-ÖØ-öø-ÿŒœ]/.test(value);
}

const GENERIC_DEVICE_OUTER = new Set([
  "speakers",
  "headphones",
  "headset",
  "headset earphone",
  "microphone",
  "line",
  "haut-parleurs",
  "casque",
  "micro",
  "écouteurs",
]);

function deviceName(raw: unknown): string {
  const text = String(raw === undefined || raw === null ? "" : raw).trim();
  if (!text) return "";
  const split = text.indexOf(" (");
  if (split < 0) return text.replace(/\)$/, "").trim();
  const outer = text.slice(0, split).trim();
  let inner = text.slice(split + 2).trim();
  if (inner.endsWith(")")) inner = inner.slice(0, -1).trim();
  if (inner && GENERIC_DEVICE_OUTER.has(outer.toLowerCase())) {
    return inner.replace(/^\d+\s*-\s*/, "").trim();
  }
  return outer;
}

function deviceDisplayName(kind: "input" | "output", value: unknown, devices: VoiceDevices | null | undefined): string {
  const raw = String(value === undefined || value === null || value === "" ? "default" : value);
  if (raw.toLowerCase() !== "default") return deviceName(raw);
  const list = kind === "input" ? (devices && devices.inputs) || [] : (devices && devices.outputs) || [];
  const fallback = list.find((device) => device && device.default) || list[0];
  if (fallback && fallback.name) return deviceName(fallback.name);
  return raw;
}

function effectiveSetupValue(config: VoiceConfig | null | undefined, devices: VoiceDevices | null | undefined): string {
  if (devices && (devices.effectiveSetup === "headphones" || devices.effectiveSetup === "speakers")) {
    return devices.effectiveSetup;
  }
  const value = config ? String(config.audioSetup || "auto").toLowerCase() : "auto";
  return value === "headphones" || value === "speakers" ? value : "auto";
}

function recommendWakeWord(config: VoiceConfig | null | undefined, devices: VoiceDevices | null | undefined): boolean {
  return effectiveSetupValue(config, devices) === "speakers";
}

function paceIntent(text: unknown): "faster" | "slower" | "normal" | null {
  const value = normalizeText(text);
  if (!value) return null;
  if (/\btrop (vite|rapide)\b/.test(value) || /\btoo fast\b/.test(value)) return "slower";
  if (/\btrop lent\b/.test(value) || /\btoo slow\b/.test(value)) return "faster";
  if (
    /\bmoins (vite|rapide)\b/.test(value) ||
    /\bplus lent\b/.test(value) ||
    /\bralenti\b/.test(value) ||
    /\bslower\b/.test(value) ||
    /\bslow down\b/.test(value)
  ) {
    return "slower";
  }
  if (
    /\bplus (vite|rapide)\b/.test(value) ||
    /\baccelere\b/.test(value) ||
    /\bfaster\b/.test(value) ||
    /\bspeed up\b/.test(value)
  ) {
    return "faster";
  }
  if (/\bnormal(e)?\b/.test(value)) return "normal";
  return null;
}

function adjustPace(speed: number, direction: "faster" | "slower"): number {
  const value = Math.round((Number(speed) + (direction === "faster" ? PACE_STEP : -PACE_STEP)) * 100) / 100;
  return Math.min(PACE_MAX, Math.max(PACE_MIN, value));
}

function paceChangeWord(language: SetupLanguage, direction: "faster" | "slower"): string {
  if (language === "en") return direction === "faster" ? "faster" : "slower";
  return direction === "faster" ? "rapide" : "lent";
}

function paceLimitWord(language: SetupLanguage, direction: "faster" | "slower"): string {
  if (language === "en") return direction === "faster" ? "faster" : "slower";
  return direction === "faster" ? "vite" : "lentement";
}

interface SetupValidationContext {
  languages?: string[];
  devices?: VoiceDevices | null;
  voices?: VoiceCatalogue | null;
  health?: Partial<VoiceHealth> | null;
  engines?: EngineCatalogue | null;
}

function installedSttEngines(context: SetupValidationContext): string[] | null {
  const list = context.engines && context.engines.stt && Array.isArray(context.engines.stt.engines) ? context.engines.stt.engines : null;
  if (!list) return null;
  const ids: string[] = [];
  for (const engine of list) {
    if (engine && engine.installed === true && typeof engine.id === "string" && !ids.includes(engine.id)) ids.push(engine.id);
  }
  return ids;
}

function voiceLanguageForKey(key: string, voices: VoiceCatalogue | null | undefined): string {
  for (const [language, configKey] of Object.entries(voiceConfigKeysByLanguage(voices))) {
    if (configKey === key) return language;
  }
  if (/Fr$/.test(key)) return "fr";
  if (/En$/.test(key)) return "en";
  return "";
}

function configuredValidationLanguages(context: SetupValidationContext): string[] {
  const raw = Array.isArray(context.languages) ? context.languages : ["fr", "en"];
  const langs: string[] = [];
  for (const item of raw) {
    const code = String(item || "").toLowerCase().slice(0, 2);
    if ((code === "fr" || code === "en") && !langs.includes(code)) langs.push(code);
  }
  return langs.length ? langs : ["fr", "en"];
}

function validateSetupValue(key: string, value: unknown, context: SetupValidationContext): boolean {
  if (!setupPatchKeys(context.voices).includes(key)) return false;
  if (key === "inputDevice" || key === "outputDevice") {
    if (value === "default") return true;
    if (typeof value !== "string" || !value) return false;
    const list = key === "inputDevice" ? (context.devices && context.devices.inputs) || [] : (context.devices && context.devices.outputs) || [];
    return list.some((device) => device && device.name === value);
  }
  if (key === "audioSetup") return value === "auto" || value === "headphones" || value === "speakers";
  if (voiceConfigKeys(context.voices).includes(key)) {
    const language = voiceLanguageForKey(key, context.voices);
    if (!language || typeof value !== "string") return false;
    const catalogue = context.voices && context.voices.voicesByLanguage ? context.voices.voicesByLanguage[language] || [] : [];
    return catalogue.some((voice) => voice && voice.value === value);
  }
  if (key === "languages") {
    if (!Array.isArray(value) || !value.every((item) => typeof item === "string")) return false;
    const configured = configuredValidationLanguages(context);
    if (value.length !== configured.length) return false;
    const sortedValue = value.slice().sort().join(",");
    const sortedConfigured = configured.slice().sort().join(",");
    return sortedValue === sortedConfigured;
  }
  if (key === "spokenLanguages") {
    if (!Array.isArray(value) || value.length < 1 || value.length > 2) return false;
    if (!value.every((item) => item === "fr" || item === "en")) return false;
    return new Set(value).size === value.length;
  }
  if (key === "sttEngine") {
    const engines = installedSttEngines(context);
    return engines !== null && typeof value === "string" && engines.includes(value);
  }
  if (key === "speed") return typeof value === "number" && Number.isFinite(value) && value >= PACE_MIN && value <= PACE_MAX;
  if (key === "wakeWordEnabled" || key === "autoSend" || key === "stopWhileSpeaking" || key === "speechRewrite" || key === "beepOnStart" || key === "stopOnLock") {
    return typeof value === "boolean";
  }
  if (key === "wakeWord") return value === "auto" || isValidWakePhrase(value);
  if (key === "silenceMs") {
    return typeof value === "number" && Number.isInteger(value) && value >= 250 && value <= 5000;
  }
  if (key === "voiceModeTimeoutMinutes") {
    return typeof value === "number" && Number.isInteger(value) && value >= 0 && value <= 240;
  }
  return false;
}

function sanitizeSetupPatch(raw: unknown, context: SetupValidationContext): SetupPatch {
  const out: SetupPatch = {};
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return out;
  const source = raw as Record<string, unknown>;
  for (const key of setupPatchKeys(context.voices)) {
    if (!Object.prototype.hasOwnProperty.call(source, key)) continue;
    const value = source[key];
    if (validateSetupValue(key, value, context)) {
      (out as Record<string, unknown>)[key] = value;
    }
  }
  return out;
}

function sameSettingValue(a: unknown, b: unknown): boolean {
  if (Array.isArray(a) && Array.isArray(b)) {
    return a.length === b.length && a.every((item, index) => item === b[index]);
  }
  return a === b;
}

function languageName(language: SetupLanguage, target: SetupLanguage): string {
  const text = setupText(language);
  return target === "en" ? text.langEn : text.langFr;
}

interface SetupDescribeOptions {
  devices?: VoiceDevices | null;
  voices?: VoiceCatalogue | null;
  engines?: EngineCatalogue | null;
  base?: VoiceConfig | null;
}

function describeSetting(
  language: SetupLanguage,
  key: string,
  value: unknown,
  options: SetupDescribeOptions = {},
): string {
  const text = setupText(language);
  const devices = options.devices || null;
  const voices = options.voices || null;
  const base = options.base || null;
  if (voiceConfigKeys(voices).includes(key) || /^(?:.*)(?:VoiceFr|VoiceEn)$/.test(key)) {
    const voiceLanguage = voiceLanguageForKey(key, voices) || "fr";
    return fill(text.descVoice, { name: voiceName(voiceLanguage as SetupLanguage, value, voices) });
  }
  switch (key) {
    case "inputDevice":
      return fill(text.descInputDevice, { name: deviceDisplayName("input", value, devices) });
    case "outputDevice":
      return fill(text.descOutputDevice, { name: deviceDisplayName("output", value, devices) });
    case "audioSetup": {
      const setting = String(value);
      return setting === "headphones" ? text.descHeadphones : setting === "speakers" ? text.descSpeakers : text.descAuto;
    }
    case "languages": {
      const first = Array.isArray(value) && value[0] === "en" ? "en" : "fr";
      return fill(text.descLanguageFirst, { language: languageName(language, first) });
    }
    case "spokenLanguages": {
      const list = Array.isArray(value) ? value : [];
      if (list.length === 1) return list[0] === "en" ? text.descSpokenEn : text.descSpokenFr;
      return text.descSpokenBoth;
    }
    case "sttEngine": {
      const catalogue = options.engines;
      const listed = [
        ...((catalogue && catalogue.stt && Array.isArray(catalogue.stt.engines) ? catalogue.stt.engines : []) as EngineOption[]),
        ...((catalogue && catalogue.tts && Array.isArray(catalogue.tts.engines) ? catalogue.tts.engines : []) as EngineOption[]),
      ];
      const found = listed.find((engine) => engine && engine.id === String(value));
      if (found) {
        const recap = found.recap && typeof found.recap === "object" ? found.recap[language] : "";
        const option = found.option && typeof found.option === "object" ? found.option[language] : "";
        return String(recap || option || found.label || found.id);
      }
      const fallback = String(value || "");
      return fallback ? fallback.charAt(0).toUpperCase() + fallback.slice(1) : "";
    }
    case "speed": {
      const next = Number(value);
      const previous = base && typeof base.speed === "number" ? base.speed : undefined;
      if (previous !== undefined && next > previous) return text.descSpeedFaster;
      if (previous !== undefined && next < previous) return text.descSpeedSlower;
      if (next === 1) return text.descSpeedNormal;
      return fill(text.descSpeedValue, { value: String(next) });
    }
    case "wakeWordEnabled":
      return value === true ? text.descWakeOn : text.descWakeOff;
    case "wakeWord":
      return fill(text.descWakePhrase, { phrase: String(value) });
    case "autoSend":
      return value === true ? text.descAutoSendOn : text.descAutoSendOff;
    case "silenceMs":
      return fill(text.descSilence, { s: String(Number(value) / 1000) });
    case "voiceModeTimeoutMinutes":
      return Number(value) === 0 ? text.descTimeoutNever : fill(text.descTimeout, { n: String(value) });
    case "stopWhileSpeaking":
      return value === true ? text.descStopWhileSpeakingOn : text.descStopWhileSpeakingOff;
    case "speechRewrite":
      return value === true ? text.descSpeechRewriteOn : text.descSpeechRewriteOff;
    case "beepOnStart":
      return value === true ? text.descBeepOnStartOn : text.descBeepOnStartOff;
    case "stopOnLock":
      return value === true ? text.descStopOnLockOn : text.descStopOnLockOff;
    default:
      return `${key} ${String(value)}`;
  }
}

function describePatch(
  language: SetupLanguage,
  patch: SetupPatch,
  options: SetupDescribeOptions = {},
): string {
  const parts: string[] = [];
  for (const key of setupPatchKeys(options.voices)) {
    if (Object.prototype.hasOwnProperty.call(patch, key)) {
      parts.push(describeSetting(language, key, (patch as Record<string, unknown>)[key], options));
    }
  }
  return parts.join(", ");
}

function settingLabel(language: SetupLanguage, key: string, voices?: VoiceCatalogue | null): string {
  const text = setupText(language);
  const voiceLanguage = voiceLanguageForKey(key, voices);
  if (voiceLanguage) return voiceLanguage === "en" ? text.labelVoiceEn : text.labelVoiceFr;
  switch (key) {
    case "inputDevice":
      return text.labelInputDevice;
    case "outputDevice":
      return text.labelOutputDevice;
    case "audioSetup":
      return text.labelAudioSetup;
    case "languages":
      return text.labelLanguages;
    case "spokenLanguages":
      return text.labelSpokenLanguages;
    case "sttEngine":
      return text.labelSttEngine;
    case "speed":
      return text.labelSpeed;
    case "wakeWordEnabled":
      return text.labelWakeWordEnabled;
    case "wakeWord":
      return text.labelWakeWord;
    case "autoSend":
      return text.labelAutoSend;
    case "silenceMs":
      return text.labelSilenceMs;
    case "voiceModeTimeoutMinutes":
      return text.labelVoiceModeTimeoutMinutes;
    case "stopWhileSpeaking":
      return text.labelStopWhileSpeaking;
    case "speechRewrite":
      return text.labelSpeechRewrite;
    case "beepOnStart":
      return text.labelBeepOnStart;
    case "stopOnLock":
      return text.labelStopOnLock;
    default:
      return key;
  }
}

function recapText(language: SetupLanguage, changes: string[]): string {
  const text = setupText(language);
  if (changes.length <= 4) return fill(text.recap, { changes: changes.join(", ") });
  const marker = "{changes}";
  const index = text.recap.indexOf(marker);
  const prefix = index >= 0 ? text.recap.slice(0, index) : "";
  const suffix = index >= 0 ? text.recap.slice(index + marker.length) : "";
  const groups: string[] = [];
  for (let start = 0; start < changes.length; start += 4) {
    const chunk = changes.slice(start, start + 4).join(", ");
    groups.push(start === 0 ? prefix + chunk : chunk);
  }
  return groups.join(". ") + suffix;
}

function soundChooseQuestion(language: SetupLanguage, names: string[]): string {
  const text = setupText(language);
  if (names.length >= 3) return fill(text.soundChoose, { a: names[0], b: names[1], c: names[2] });
  if (names.length === 2) return fill(text.soundChooseTwo, { a: names[0], b: names[1] });
  if (names.length === 1) return fill(text.soundChooseOne, { a: names[0] });
  return text.soundMore;
}

function parseNumberAnswer(text: unknown): number | null {
  const value = normalizeText(text);
  if (!value) return null;
  const digits = value.match(/\d+/);
  if (digits) {
    const number = Number(digits[0]);
    return Number.isFinite(number) ? number : null;
  }
  const units: Record<string, number> = {
    zero: 0,
    one: 1,
    two: 2,
    three: 3,
    four: 4,
    five: 5,
    six: 6,
    seven: 7,
    eight: 8,
    nine: 9,
    ten: 10,
    eleven: 11,
    twelve: 12,
    thirteen: 13,
    fourteen: 14,
    fifteen: 15,
    sixteen: 16,
    seventeen: 17,
    eighteen: 18,
    nineteen: 19,
    un: 1,
    une: 1,
    deux: 2,
    trois: 3,
    quatre: 4,
    cinq: 5,
    sept: 7,
    huit: 8,
    neuf: 9,
    dix: 10,
    onze: 11,
    douze: 12,
    treize: 13,
    quatorze: 14,
    quinze: 15,
    seize: 16,
    "dix sept": 17,
    "dix huit": 18,
    "dix neuf": 19,
    vingt: 20,
    trente: 30,
    quarante: 40,
    cinquante: 50,
    soixante: 60,
    "soixante dix": 70,
    "soixante et onze": 71,
    "quatre vingt": 80,
    "quatre vingt dix": 90,
    cent: 100,
  };
  if (value in units) return units[value];
  const tokens = value.split(" ");
  let total = 0;
  let found = false;
  for (const token of tokens) {
    if (token in units) {
      total += units[token];
      found = true;
    } else if (token === "hundred") {
      total = Math.max(1, total) * 100;
      found = true;
    } else if (token === "et") {
      continue;
    } else if (token === "zero" || token === "oh") {
      continue;
    } else {
      return null;
    }
  }
  return found ? total : null;
}

export {
  PACE_MAX,
  PACE_MIN,
  PACE_STEP,
  SETUP_CORE_PATCH_KEYS,
  SETUP_STEPS,
  activeWakePhrase,
  activationChoices,
  adjustPace,
  configuredLanguages,
  currentVoice,
  describePatch,
  describeSetting,
  deviceDisplayName,
  deviceName,
  effectiveSetupValue,
  fill,
  helpFor,
  helpQuestion,
  installedSttEngines,
  isValidWakePhrase,
  languageName,
  navigationChoices,
  normalizeText,
  paceChangeWord,
  paceIntent,
  paceLimitWord,
  parseNumberAnswer,
  recapText,
  recommendWakeWord,
  sameSettingValue,
  sanitizeSetupPatch,
  sendingChoices,
  settingLabel,
  setupPatchKeys,
  setupText,
  soundChooseQuestion,
  soundTargetChoices,
  spokenLanguageChoices,
  spokenLanguagesForChoice,
  sttEngineChoices,
  validateSetupValue,
  voiceConfigKeys,
  voiceConfigKeysByLanguage,
  voiceKeyForLanguage,
  voiceKindChoices,
  voiceName,
  voiceWakeAliases,
  voicesForLanguage,
};
