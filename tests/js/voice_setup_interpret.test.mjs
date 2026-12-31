import test from "node:test";
import assert from "node:assert/strict";
import { buildSetupPrompt, interpret } from "../../gui/voice_setup_interpret.ts";

const config = {
  languages: ["fr", "en"],
  speed: 1.2,
  phononVoiceFr: "noemie",
  phononVoiceEn: "easton",
  wakeWord: "auto",
};
const devices = {
  inputs: [{ name: "Microphone (Logitech BRIO)" }],
  outputs: [{ name: "Speakers (2- FiiO K11)" }],
};
const voices = {
  voicesByLanguage: {
    fr: [
      { value: "noemie", label: "Noémie (female)", name: "Noémie", gender: "female" },
      { value: "augustin", label: "Augustin (male)", name: "Augustin", gender: "male" },
    ],
    en: [{ value: "easton", label: "Easton (male)", name: "Easton", gender: "male" }],
  },
  configKeysByLanguage: { fr: "phononVoiceFr", en: "phononVoiceEn" },
};
const ENGINE_CATALOGUE = {
  stt: {
    active: "phonon",
    engines: [
      {
        id: "phonon",
        label: "Phonon",
        licence: "Apache-2.0",
        installed: true,
        ask: { fr: "Phonon est le choix par défaut, sur processeur.", en: "Phonon is the default and runs on the CPU." },
        help: { fr: "Phonon fonctionne sur le processeur.", en: "Phonon runs on the CPU." },
        recap: { fr: "reconnaissance Phonon sur CPU", en: "Phonon recognition on CPU" },
        option: { fr: "Phonon sur CPU", en: "Phonon on CPU" },
        aliases: { fr: ["phonon"], en: ["phonon"] },
      },
      {
        id: "whisper",
        label: "Whisper",
        licence: "MIT",
        installed: true,
        ask: { fr: "Whisper utilise le GPU quand il est disponible.", en: "Whisper uses the GPU when available." },
        help: { fr: "Whisper utilise le GPU.", en: "Whisper uses the GPU." },
        recap: { fr: "reconnaissance Whisper sur GPU", en: "Whisper recognition on GPU" },
        option: { fr: "Whisper sur GPU", en: "Whisper on GPU" },
        aliases: { fr: ["whisper"], en: ["whisper"] },
      },
      {
        id: "acme",
        label: "Acme",
        licence: "MIT",
        installed: true,
        ask: { fr: "Acme reconnaît sur le nuage.", en: "Acme recognises in the cloud." },
        help: { fr: "Acme fonctionne sur le nuage.", en: "Acme runs in the cloud." },
        recap: { fr: "reconnaissance Acme", en: "Acme recognition" },
        option: { fr: "Acme sur le nuage", en: "Acme in the cloud" },
        aliases: { fr: ["acme"], en: ["acme"] },
      },
    ],
  },
  tts: { active: "phonon", engines: [] },
  settings: [],
};

function makeContext(overrides = {}) {
  const calls = { match: [], generate: [], trace: [] };
  const { match: matchOverride, generate: generateOverride, trace: traceOverride, ...rest } = overrides;
  const context = {
    language: "fr",
    question: "On garde ça ?",
    config,
    devices,
    voices,
    ...rest,
    match: async (mode, transcript, options) => {
      calls.match.push({ mode, transcript, options });
      if (matchOverride) return await matchOverride(mode, transcript, options);
      return null;
    },
    generate: generateOverride
      ? async (prompt) => {
          calls.generate.push(prompt);
          return await generateOverride(prompt);
        }
      : undefined,
    trace: (event, value) => {
      calls.trace.push({ event, value });
      if (traceOverride) traceOverride(event, value);
    },
  };
  return { context, calls };
}

function heard(text, extra = {}) {
  return { text, language: "fr", ...extra };
}

test("a stop command and navigation words are handled first", async () => {
  const nav = { label: "Retour", value: "back", aliases: ["retour"] };
  const a = makeContext({ match: async (mode, transcript) => (mode === "exact" ? { matched: nav } : null) });
  const stop = await interpret(heard("Retour"), "voice", a.context);
  assert.deepEqual(stop, { kind: "navigate", to: "back" });
  assert.equal(a.calls.match[0].mode, "exact");
  const b = makeContext();
  assert.deepEqual(await interpret(heard("N'importe quoi", { command: "stop" }), "pace", b.context), {
    kind: "navigate",
    to: "cancel",
  });
});

test("pace words apply only in the pace step", async () => {
  const a = makeContext();
  assert.deepEqual(await interpret(heard("plus vite"), "pace", a.context), { kind: "patch", patch: { speed: 1.35 } });
  assert.deepEqual(await interpret(heard("ralenti"), "pace", a.context), { kind: "patch", patch: { speed: 1.05 } });
  assert.deepEqual(await interpret(heard("normal"), "pace", a.context), { kind: "patch", patch: { speed: 1 } });
  const b = makeContext();
  assert.deepEqual(await interpret(heard("plus vite"), "voice", b.context), { kind: "unclear" });
});

test("choices use option matching, skip yes/no questions and never pass once or always", async () => {
  const choices = [
    { label: "Tout de suite", value: "direct", aliases: [] },
    { label: "Je relis", value: "review", aliases: [] },
    { label: "Une fois", value: "once", aliases: [] },
  ];
  const a = makeContext({
    match: async (mode) => (mode === "option" ? { matched: choices[1] } : null),
  });
  const reply = await interpret(heard("je relis"), "sending", { ...a.context, choices });
  assert.deepEqual(reply, { kind: "choice", option: choices[1] });
  const optionCalls = a.calls.match.filter((item) => item.mode === "option");
  assert.equal(optionCalls.length, 1);
  assert.equal(optionCalls[0].options.some((item) => item.value === "once" || item.value === "always"), false);

  const b = makeContext({
    match: async (mode) => (mode === "confirm" ? { answer: "yes" } : { matched: choices[0] }),
  });
  const yes = await interpret(heard("oui"), "sending", { ...b.context, choices, allowConfirm: true });
  assert.deepEqual(yes, { kind: "yes" });
  assert.equal(b.calls.match.some((item) => item.mode === "option"), false);
  assert.equal(b.calls.match.some((item) => item.mode === "confirm"), true);
});

test("yes and no use confirmation; a long no still asks the model for its second half", async () => {
  const a = makeContext({ match: async () => ({ answer: "no" }) });
  assert.deepEqual(await interpret(heard("non"), "sound", { ...a.context, allowConfirm: true }), {
    kind: "no",
    patch: {},
  });

  const b = makeContext({
    match: async () => ({ answer: "no" }),
    generate: async () =>
      '{"intent":"no","patch":{"phononVoiceFr":"augustin"},"navigate":"","reply":""}',
  });
  assert.deepEqual(
    await interpret(heard("non, plutôt une voix d'homme"), "voice", { ...b.context, allowConfirm: true }),
    { kind: "no", patch: { phononVoiceFr: "augustin" } },
  );
  assert.equal(b.calls.generate.length, 1);
});

test("a model proposal cannot select an engine missing from the catalogue", async () => {
  const whisperOnly = {
    ...ENGINE_CATALOGUE,
    stt: { active: "whisper", engines: [ENGINE_CATALOGUE.stt.engines[1]] },
  };
  const phonon = await interpret(heard("utilise phonon"), "main", {
    ...makeContext({
      engines: whisperOnly,
      generate: async () => '{"intent":"set","patch":{"sttEngine":"phonon"},"reply":""}',
    }).context,
  });
  assert.deepEqual(phonon, { kind: "unclear" });
  const unknown = makeContext({
    generate: async () => '{"intent":"set","patch":{"sttEngine":"whisper"},"reply":""}',
  });
  assert.deepEqual(await interpret(heard("utilise whisper"), "main", unknown.context), { kind: "unclear" });
  const acme = makeContext({
    engines: ENGINE_CATALOGUE,
    generate: async () => '{"intent":"set","patch":{"sttEngine":"acme"},"reply":""}',
  });
  assert.deepEqual(await interpret(heard("utilise acme"), "main", acme.context), {
    kind: "patch",
    patch: { sttEngine: "acme" },
  });
});

test("an acme voice key is allowed through the prompt, model patch and validation", async () => {
  const acmeVoices = {
    voicesByLanguage: voices.voicesByLanguage,
    configKeysByLanguage: { fr: "acmeVoiceFr", en: "acmeVoiceEn" },
  };
  const context = makeContext({
    voices: acmeVoices,
    config: { ...config, acmeVoiceFr: "noemie", acmeVoiceEn: "easton" },
    generate: async () => '{"intent":"set","patch":{"acmeVoiceFr":"augustin"},"reply":""}',
  });
  const promptFor = buildSetupPrompt("voice", "une voix d'homme", {
    ...context.context,
    question: "Laquelle ?",
  });
  assert.ok(promptFor.includes('"acmeVoiceFr":[{"value":"noemie"'));
  assert.deepEqual(await interpret(heard("augustin"), "voice", context.context), {
    kind: "patch",
    patch: { acmeVoiceFr: "augustin" },
  });
});

test("model output is read from a code fence, sanitized and mapped to a reply", async () => {
  const raw =
    '```json\n{"intent":"set","patch":{"speed":1.4,"phononVoiceFr":"ghost","maxSpeakChars":500,"saved":true},"navigate":"","reply":""}\n```';
  const a = makeContext({ generate: async () => raw });
  assert.deepEqual(await interpret(heard("un peu plus vite"), "voice", a.context), {
    kind: "patch",
    patch: { speed: 1.4 },
  });

  const b = makeContext({ generate: async () => '{"intent":"set","patch":{"ghost":1}}' });
  assert.deepEqual(await interpret(heard("bof"), "voice", b.context), { kind: "unclear" });

  const c = makeContext({ generate: async () => "not json at all" });
  assert.deepEqual(await interpret(heard("bof"), "voice", c.context), { kind: "unclear" });

  const d = makeContext({ generate: async () => '{"intent":"save","saved":true}' });
  assert.deepEqual(await interpret(heard("enregistre"), "voice", d.context), { kind: "unclear" });
});

test("the model answers questions, navigates, and never saves at the recap", async () => {
  const long = "x".repeat(260);
  const question = makeContext({ generate: async () => JSON.stringify({ intent: "question", reply: long }) });
  const answer = await interpret(heard("c'est quoi ça"), "pace", question.context);
  assert.equal(answer.kind, "answer");
  assert.equal(answer.text.length, 200);

  const nav = makeContext({ generate: async () => '{"intent":"navigate","navigate":"back"}' });
  assert.deepEqual(await interpret(heard("reviens"), "voice", nav.context), { kind: "navigate", to: "back" });
  const badNav = makeContext({ generate: async () => '{"intent":"navigate","navigate":"save"}' });
  assert.deepEqual(await interpret(heard("reviens"), "voice", badNav.context), { kind: "unclear" });

  const recapYes = makeContext({ generate: async () => '{"intent":"yes"}' });
  assert.deepEqual(await interpret(heard("je crois que oui"), "extras", { ...recapYes.context, atRecap: true }), {
    kind: "unclear",
  });
  const recapConfirm = makeContext({ match: async () => ({ answer: "yes" }) });
  assert.deepEqual(
    await interpret(heard("oui"), "extras", { ...recapConfirm.context, atRecap: true, allowConfirm: true }),
    { kind: "yes" },
  );
});

test("a model timeout or no model leaves the reply unclear", async () => {
  const slow = makeContext({
    generate: () => new Promise(() => {}),
    modelTimeoutMs: 20,
  });
  const started = Date.now();
  assert.deepEqual(await interpret(heard("euh"), "voice", slow.context), { kind: "unclear" });
  assert.ok(Date.now() - started < 2000);
  assert.ok(slow.calls.trace.some((item) => /stage=model intent=timeout/.test(item.value || "")));

  const none = makeContext();
  assert.deepEqual(await interpret(heard("euh"), "voice", none.context), { kind: "unclear" });
});

test("the model prompt carries state, allowed values, facts and the reply last", () => {
  const { context } = makeContext();
  const prompt = buildSetupPrompt("voice", "une voix d'homme", { ...context, question: "Laquelle ?" });
  assert.ok(prompt.includes("Language: fr"));
  assert.ok(prompt.includes("Question asked: Laquelle ?"));
  assert.ok(prompt.includes('"phononVoiceFr":[{"value":"noemie"'));
  assert.ok(prompt.includes("Microphone (Logitech BRIO)"));
  assert.ok(prompt.includes("Chaque langue a sa propre voix."));
  assert.ok(prompt.includes("REPLY START\nune voix d'homme\nREPLY END"));
  assert.equal(prompt.includes("maxSpeakChars"), false);
});

test("traces record stage, intent and key names but no transcript, values or reply", async () => {
  const a = makeContext({
    generate: async () => '{"intent":"set","patch":{"speed":1.4,"speechRewrite":false},"reply":"secret reply"}',
  });
  await interpret(heard("phrase secret 1.4"), "voice", a.context);
  const joined = a.calls.trace.map((item) => item.value).join("|");
  assert.match(joined, /stage=model intent=set keys=(speed,speechRewrite|speechRewrite,speed)/);
  assert.equal(joined.includes("secret"), false);
  assert.equal(joined.includes("1.4"), false);
});

test("the model prompt carries the setup settings and no other config key", () => {
  const prompt = buildSetupPrompt("pace", "plus vite", {
    language: "fr",
    config: { ...config, port: 9123, maxSpeakChars: 777, privateNote: "keep-me-local" },
    devices,
    voices,
    match: async () => null,
  });
  const line = prompt.split("\n").find((item) => item.startsWith("Current settings: "));
  const sent = JSON.parse(line.slice("Current settings: ".length));
  assert.deepEqual(sent, {
    languages: ["fr", "en"],
    speed: 1.2,
    phononVoiceFr: "noemie",
    phononVoiceEn: "easton",
    wakeWord: "auto",
  });
  for (const hidden of ["port", "maxSpeakChars", "privateNote", "keep-me-local"]) {
    assert.ok(!prompt.includes(`"${hidden}"`), hidden);
  }
});
