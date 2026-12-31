import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  createSaveQueue,
  createSettingsPage,
  engineSelectorRows,
  engineSettingRows,
  persistSetting,
  persistStartupSetting,
  voiceSettingRows,
} from "../../gui/settings_page.ts";

function createPageHarness(options = {}) {
  const calls = { saves: [], startupSaves: [], readEngines: 0, toasts: [] };
  const config = options.config || {};
  const health = options.health || { ready: true, tts_ready: true };
  const ui = {
    col: (_props, children) => ({ type: "col", children: children || [] }),
    text: () => ({ type: "text" }),
    button: () => ({ type: "button" }),
    settingsRow: (props, control) => ({ type: "row", props, control }),
    settingsList: (props, rows) => ({ type: "list", props, rows: rows || [] }),
    select: (props) => ({ type: "select", props }),
  };
  const client = {
    async ensureDaemonUp() {
      return true;
    },
    async get(path) {
      if (path === "/voices") return options.voices || { voicesByLanguage: {}, configKeysByLanguage: {}, defaults: {} };
      throw new Error("unexpected GET " + path);
    },
    async readConfig() {
      return options.currentConfig ? await options.currentConfig() : config;
    },
    async readEngines() {
      calls.readEngines += 1;
      if (options.readEngines) return await options.readEngines(calls);
      return options.engines || null;
    },
    async saveConfig(patch) {
      calls.saves.push({ ...patch });
      if (options.saveConfig) return await options.saveConfig(patch, config, calls);
      return { ...config, ...patch };
    },
    async saveStartupConfig(patch) {
      calls.startupSaves.push({ ...patch });
      if (options.saveStartupConfig) return await options.saveStartupConfig(patch, config, calls);
      return { ...config, ...patch };
    },
  };
  const page = createSettingsPage({
    ui,
    Toast: {
      Success: (message) => calls.toasts.push(message),
      Error: (message) => calls.toasts.push(message),
    },
    VOICE_CLIENT: client,
    changed: { Version: () => 0 },
    isDisposed: () => false,
    refresh: () => {},
    testVoiceOutput: async () => {},
    startGuidedSetup: () => {},
    toastError: (_title, detail) => calls.toasts.push(String(detail)),
    onConfig: () => {},
  });
  page.settings.config = config;
  page.settings.devices = { inputs: [], outputs: [] };
  page.settings.voices = options.voices || { voicesByLanguage: {}, configKeysByLanguage: {}, defaults: {} };
  page.settings.engines = options.engines || null;
  page.settings.health = health;
  page.settings.loaded = true;
  page.settings.loading = false;
  page.settings.attempted = true;
  const view = { Memo: (_key, _version, build) => build() };
  return { page, calls, client, render: () => page.renderSettings(view) };
}

function findNodes(node, predicate, out = []) {
  if (!node || typeof node !== "object") return out;
  if (predicate(node)) out.push(node);
  if (Array.isArray(node.children)) {
    for (const child of node.children) findNodes(child, predicate, out);
  }
  if (Array.isArray(node.rows)) {
    for (const row of node.rows) findNodes(row, predicate, out);
  }
  if (node.control) findNodes(node.control, predicate, out);
  return out;
}

function findRow(tree, id) {
  return findNodes(tree, (node) => node.type === "row" && node.props && node.props.id === id)[0];
}

const VOICES = {
  voicesByLanguage: {
    fr: [{ value: "coralie", label: "Coralie (female)", name: "Coralie", gender: "female" }],
    en: [{ value: "easton", label: "Easton (male)", name: "Easton", gender: "male" }],
  },
  configKeysByLanguage: { fr: "phononVoiceFr", en: "phononVoiceEn" },
  defaults: { fr: "noemie", en: "easton" },
};

function engine(id, installed = true) {
  return {
    id,
    label: id.charAt(0).toUpperCase() + id.slice(1),
    licence: "MIT",
    installed,
    ask: {},
    help: {},
    recap: {},
    option: {},
    aliases: {},
  };
}

function deferred() {
  let resolve;
  const promise = new Promise((done) => (resolve = done));
  return { promise, resolve };
}

test("settings writes run in order and never overlap", async () => {
  const enqueue = createSaveQueue();
  const first = deferred();
  const second = deferred();
  const order = [];
  let active = 0;
  let maxActive = 0;
  const p1 = enqueue(async () => {
    active += 1;
    maxActive = Math.max(maxActive, active);
    await first.promise;
    order.push("first");
    active -= 1;
  });
  const p2 = enqueue(async () => {
    active += 1;
    maxActive = Math.max(maxActive, active);
    await second.promise;
    order.push("second");
    active -= 1;
  });
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.deepEqual(order, []);
  first.resolve();
  await p1;
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.deepEqual(order, ["first"]);
  second.resolve();
  await p2;
  assert.deepEqual(order, ["first", "second"]);
  assert.equal(maxActive, 1);
});

test("a failed settings write does not block the next write", async () => {
  const enqueue = createSaveQueue();
  const failed = enqueue(async () => {
    throw new Error("offline");
  });
  await assert.rejects(() => failed, /offline/);
  assert.equal(await enqueue(async () => "saved"), "saved");
});

test("a settings save returns the final daemon readback when available", async () => {
  const calls = [];
  const client = {
    async saveConfig(patch) {
      calls.push(["save", patch]);
      return { autoSend: false, stopOnLock: true };
    },
    async readConfig() {
      calls.push(["read"]);
      return { autoSend: false, stopOnLock: false };
    },
  };
  const result = await persistSetting(client, "stopOnLock", false);
  assert.equal(result.stopOnLock, false);
  assert.deepEqual(calls, [["save", { stopOnLock: false }], ["read"]]);
});

test("the rendered wake word options save On as true and Off (default) as false", async () => {
  const pending = [];
  const previousTask = globalThis.task;
  globalThis.task = {
    spawn: (work) => {
      pending.push(work());
    },
    defer: (work) => {
      pending.push(work());
    },
  };
  try {
    const h = createPageHarness({ config: { wakeWordEnabled: false } });
    const row = findRow(h.render(), "voice-wake-word");
    assert.ok(row);
    const select = findNodes(row, (node) => node.type === "select")[0];
    assert.deepEqual(select.props.options, [
      { value: "true", label: "On" },
      { value: "false", label: "Off (default)" },
    ]);
    const onOption = select.props.options.find((option) => option.label === "On");
    select.props.onChange({ value: onOption.value });
    await Promise.all(pending.splice(0));
    const offOption = select.props.options.find((option) => option.label === "Off (default)");
    select.props.onChange({ value: offOption.value });
    await Promise.all(pending.splice(0));
    assert.deepEqual(h.calls.saves, [{ wakeWordEnabled: true }, { wakeWordEnabled: false }]);
  } finally {
    globalThis.task = previousTask;
  }
});

test("voice rows follow the configured languages and look up each key in the catalogue", () => {
  const catalogue = {
    ...VOICES,
    configKeysByLanguage: { fr: "phononVoiceFr", en: "phononVoiceEn", de: "phononVoiceDe" },
  };
  const rows = voiceSettingRows({ languages: ["fr"], phononVoiceFr: "coralie" }, catalogue);
  assert.deepEqual(rows.map((row) => row.id), ["voice-fr"]);
  assert.equal(rows[0].language, "fr");
  assert.equal(rows[0].key, "phononVoiceFr");
  assert.equal(rows[0].title, "French voice");
  assert.ok(rows[0].hint.includes("Coralie"));
  const both = voiceSettingRows(
    { languages: ["en", "fr"], phononVoiceFr: "coralie", phononVoiceEn: "easton" },
    catalogue,
  );
  assert.deepEqual(both.map((row) => row.id), ["voice-en", "voice-fr"]);
  assert.deepEqual(voiceSettingRows({ languages: ["fr"] }, {}), []);
  assert.deepEqual(voiceSettingRows({ languages: ["fr"] }, null), []);
});

test("active engine settings replace the fixed model row and skip voice keys and startup settings", () => {
  const engines = {
    stt: { active: "phonon", engines: [engine("phonon")] },
    tts: { active: "acme", engines: [engine("phonon"), engine("acme")] },
    settings: [
      {
        key: "phononModel",
        component: "tts",
        engine: "phonon",
        startupOnly: false,
        choices: [{ value: "dedicated", label: { fr: "Dédié", en: "Dedicated" } }],
        label: { fr: "modèle vocal", en: "Speech model" },
        hint: { fr: "h", en: "Old model hint" },
      },
      {
        key: "phononVoiceFr",
        component: "tts",
        engine: "phonon",
        startupOnly: false,
        choices: [],
        label: { fr: "voix française", en: "French voice" },
        hint: {},
      },
      {
        key: "acmeTone",
        component: "tts",
        engine: "acme",
        startupOnly: false,
        choices: [{ value: "warm", label: { fr: "Chaud", en: "Warm" } }],
        label: { fr: "ton", en: "Tone" },
        hint: { fr: "aide", en: "Tone hint" },
      },
      {
        key: "acmeStartup",
        component: "tts",
        engine: "acme",
        startupOnly: true,
        choices: [],
        label: { en: "Startup" },
        hint: {},
      },
    ],
  };
  const rows = engineSettingRows({ acmeTone: "warm" }, engines, VOICES);
  assert.deepEqual(rows.map((row) => row.key), ["acmeTone"]);
  assert.equal(rows[0].id, "voice-setting-acmeTone");
  assert.equal(rows[0].title, "Tone");
  assert.equal(rows[0].hint, "Tone hint");
  assert.deepEqual(rows[0].options, [{ value: "warm", label: "Warm" }]);
  const phonon = engineSettingRows(
    { phononModel: "dedicated" },
    { ...engines, tts: { ...engines.tts, active: "phonon" } },
    VOICES,
  );
  assert.deepEqual(phonon.map((row) => row.key), ["phononModel"]);
  assert.equal(phonon[0].value, "dedicated");
  assert.deepEqual(phonon[0].options, [{ value: "dedicated", label: "Dedicated" }]);
});

test("an engine setting with no config value uses the catalogue default, not the first choice", () => {
  const engines = {
    stt: { active: "phonon", engines: [engine("phonon")] },
    tts: { active: "acme", engines: [engine("acme")] },
    settings: [
      {
        key: "acmeTone",
        component: "tts",
        engine: "acme",
        startupOnly: false,
        language: null,
        default: "second",
        choices: [
          { value: "first", label: { en: "First" } },
          { value: "second", label: { en: "Second" } },
        ],
        label: { en: "Tone" },
        hint: {},
      },
      {
        key: "acmeNoDefault",
        component: "tts",
        engine: "acme",
        startupOnly: false,
        language: null,
        choices: [{ value: "only", label: { en: "Only" } }],
        label: { en: "Fallback" },
        hint: {},
      },
    ],
  };
  const rows = engineSettingRows({}, engines, VOICES);
  assert.equal(rows.find((row) => row.key === "acmeTone").value, "second");
  assert.equal(rows.find((row) => row.key === "acmeNoDefault").value, "only");
  const set = engineSettingRows({ acmeTone: "first" }, engines, VOICES);
  assert.equal(set.find((row) => row.key === "acmeTone").value, "first");
});

test("each settings search entry points to a rendered row", () => {
  const source = readFileSync(new URL("../../gui/init.ts", import.meta.url), "utf8");
  const start = source.indexOf("entries: [");
  const end = source.indexOf("],", start);
  assert.ok(start >= 0 && end > start);
  const entries = [...source.slice(start, end).matchAll(/\{\s*id:\s*"([^"]+)"/g)].map((match) => match[1]);
  assert.ok(entries.length > 0);
  const h = createPageHarness({
    config: {},
    voices: VOICES,
    engines: {
      stt: { active: "phonon", engines: [engine("phonon")] },
      tts: { active: "phonon", engines: [engine("phonon")] },
      settings: [],
    },
  });
  const rowIds = new Set(
    findNodes(h.render(), (node) => node.type === "row" && node.props && node.props.id).map(
      (node) => node.props.id,
    ),
  );
  for (const id of entries) {
    assert.ok(rowIds.has(id), `search entry ${id} has no rendered row`);
  }
});

test("engine settings with a language are skipped even when /voices is missing", () => {
  const engines = {
    stt: { active: "phonon", configured: "phonon", engines: [engine("phonon")] },
    tts: { active: "phonon", configured: "phonon", engines: [engine("phonon")] },
    settings: [
      {
        key: "phononVoiceFr",
        component: "tts",
        engine: "phonon",
        startupOnly: false,
        language: "fr",
        choices: [],
        label: { en: "French voice" },
        hint: {},
      },
      {
        key: "phononModel",
        component: "tts",
        engine: "phonon",
        startupOnly: false,
        language: null,
        choices: [{ value: "dedicated", label: { en: "Dedicated" } }],
        label: { en: "Speech model" },
        hint: {},
      },
    ],
  };
  const rows = engineSettingRows({ phononVoiceFr: "noemie", phononModel: "dedicated" }, engines, null);
  assert.deepEqual(rows.map((row) => row.key), ["phononModel"]);
  assert.deepEqual(engineSettingRows({ phononVoiceFr: "noemie" }, engines, {}).map((row) => row.key), ["phononModel"]);
});

test("engine selector rows show only when two or more engines of that type are installed", () => {
  const engines = {
    stt: { active: "phonon", engines: [engine("phonon"), engine("whisper")] },
    tts: { active: "phonon", engines: [engine("phonon"), engine("acme", false)] },
    settings: [],
  };
  const rows = engineSelectorRows(engines);
  assert.deepEqual(rows.map((row) => row.component), ["stt"]);
  assert.deepEqual(rows[0].options.map((option) => option.value), ["phonon", "whisper"]);
  assert.equal(rows[0].value, "phonon");
  const both = engineSelectorRows({
    stt: { active: "phonon", engines: [engine("phonon"), engine("whisper")] },
    tts: { active: "phonon", engines: [engine("phonon"), engine("acme")] },
    settings: [],
  });
  assert.deepEqual(both.map((row) => row.component), ["stt", "tts"]);
});

test("the engine selector shows configured, flags a restart and reloads engines after startup save", async () => {
  const pending = [];
  const previousTask = globalThis.task;
  globalThis.task = {
    spawn: (work) => {
      pending.push(work());
    },
    defer: (work) => {
      pending.push(work());
    },
  };
  try {
    const enginesFor = (configured) => ({
      stt: {
        active: "phonon",
        configured,
        engines: [engine("phonon"), engine("whisper")],
      },
      tts: { active: "phonon", configured: "phonon", engines: [engine("phonon")] },
      settings: [],
    });
    const rows = engineSelectorRows(enginesFor("whisper"));
    assert.equal(rows[0].active, "phonon");
    assert.equal(rows[0].configured, "whisper");
    assert.equal(rows[0].value, "whisper");
    assert.equal(rows[0].restartRequired, true);
    assert.match(rows[0].description, /restart/i);
    assert.equal(engineSelectorRows(enginesFor("phonon"))[0].restartRequired, false);

    let startupEngine = "phonon";
    const h = createPageHarness({
      config: { languages: ["fr", "en"], sttEngine: "phonon" },
      engines: enginesFor("phonon"),
      readEngines: async () => enginesFor(startupEngine),
      currentConfig: async () => ({ languages: ["fr", "en"], sttEngine: "phonon" }),
      saveStartupConfig: async (patch) => {
        startupEngine = String(patch.sttEngine || startupEngine);
        return { languages: ["fr", "en"], sttEngine: "phonon" };
      },
    });
    const initialRow = findRow(h.render(), "voice-stt-engine");
    assert.ok(initialRow);
    const initialSelect = findNodes(initialRow, (node) => node.type === "select")[0];
    assert.equal(initialSelect.props.value, "phonon");
    initialSelect.props.onChange({ value: "whisper" });
    await Promise.all(pending.splice(0));
    assert.deepEqual(h.calls.startupSaves, [{ sttEngine: "whisper" }]);
    assert.ok(h.calls.readEngines >= 1);
    const afterSave = findRow(h.render(), "voice-stt-engine");
    const selectAfterSave = findNodes(afterSave, (node) => node.type === "select")[0];
    assert.equal(selectAfterSave.props.value, "whisper");
    assert.match(afterSave.props.description, /restart/i);
    selectAfterSave.props.onChange({ value: "phonon" });
    await Promise.all(pending.splice(0));
    assert.deepEqual(h.calls.startupSaves, [{ sttEngine: "whisper" }, { sttEngine: "phonon" }]);
    const back = findRow(h.render(), "voice-stt-engine");
    const selectBack = findNodes(back, (node) => node.type === "select")[0];
    assert.equal(selectBack.props.value, "phonon");
    assert.doesNotMatch(back.props.description, /restart is needed/i);
  } finally {
    globalThis.task = previousTask;
  }
});

test("an engine change saves through startup config and reads the config back", async () => {
  const calls = [];
  const client = {
    async saveStartupConfig(patch) {
      calls.push(["startup", patch]);
      return { sttEngine: "whisper" };
    },
    async readConfig() {
      calls.push(["read"]);
      return { sttEngine: "whisper" };
    },
  };
  const result = await persistStartupSetting(client, "sttEngine", "whisper");
  assert.equal(result.sttEngine, "whisper");
  assert.deepEqual(calls, [["startup", { sttEngine: "whisper" }], ["read"]]);
});

test("a failed settings readback keeps the confirmed save response", async () => {
  const client = {
    async saveConfig() {
      return { autoSend: false };
    },
    async readConfig() {
      throw new Error("offline");
    },
  };
  assert.deepEqual(await persistSetting(client, "autoSend", false), { autoSend: false });
});
