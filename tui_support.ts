// TUI-only file access: the bounded trace log and the shared client token.
import { randomBytes } from "node:crypto";
import {
  appendFileSync,
  existsSync,
  mkdirSync,
  readFileSync,
  renameSync,
  statSync,
  unlinkSync,
  writeFileSync,
} from "node:fs";
import { homedir, tmpdir } from "node:os";
import { dirname, join } from "node:path";

// The user's own temporary folder, beside the daemon log. Never one shared by all accounts.
const DEFAULT_TRACE = join(tmpdir(), "opencode", "voice-plugin-trace.log");
const DEFAULT_TOGGLE_KEY = "f9";
const TOGGLE_MODIFIERS = new Set(["ctrl", "alt", "shift", "mod", "meta"]);
const TOGGLE_NAMED_KEYS = new Set([
  "space",
  "enter",
  "tab",
  "escape",
  "backspace",
  "delete",
  "insert",
  "home",
  "end",
  "pageup",
  "pagedown",
  "up",
  "down",
  "left",
  "right",
]);

function normalizeToggleKey(value: unknown): string {
  if (value === undefined || value === null) return DEFAULT_TOGGLE_KEY;
  if (typeof value !== "string") {
    throw new Error('voice toggleKey must be a string such as "f9" or "ctrl+alt+v".');
  }
  const trimmed = value.trim();
  if (!trimmed) {
    throw new Error('voice toggleKey is empty. Use a key such as "f9" or omit it.');
  }
  const parts = trimmed.toLowerCase().split("+");
  if (parts.length > 6 || parts.some((part) => !part)) {
    throw new Error(`voice toggleKey "${oneLine(value)}" is not a valid shortcut.`);
  }
  const key = parts[parts.length - 1];
  const modifiers = parts.slice(0, -1);
  if (new Set(modifiers).size !== modifiers.length) {
    throw new Error(`voice toggleKey "${oneLine(value)}" repeats a modifier.`);
  }
  for (const modifier of modifiers) {
    if (!TOGGLE_MODIFIERS.has(modifier)) {
      throw new Error(`voice toggleKey "${oneLine(value)}" has an unknown modifier "${modifier}".`);
    }
  }
  const isFunctionKey = /^f(?:[1-9]|1[0-9]|2[0-4])$/.test(key);
  const isSingleKey = /^[a-z0-9]$/.test(key);
  if (!isFunctionKey && !isSingleKey && !TOGGLE_NAMED_KEYS.has(key)) {
    throw new Error(`voice toggleKey "${oneLine(value)}" has an unknown key "${key}".`);
  }
  return [...modifiers, key].join("+");
}

function oneLine(value: unknown): string {
  return String(value === undefined || value === null ? "" : value)
    .replace(/[\r\n\t]+/g, " ")
    .slice(0, 600);
}

function errorMessage(error: unknown): string {
  if (!error) return "unknown";
  if (typeof error === "string") return oneLine(error);
  const message = (error as Error).message ? (error as Error).message : String(error);
  return oneLine(message);
}

// ---- trace -----------------------------------------------------------------

let TRACE_PATH = DEFAULT_TRACE;
const TRACE_MAX_BYTES = 1_000_000;
const TRACE_BACKUPS = 2;

function rotateTrace(): void {
  if (!TRACE_PATH || !existsSync(TRACE_PATH)) return;
  if (statSync(TRACE_PATH).size < TRACE_MAX_BYTES) return;
  const oldest = `${TRACE_PATH}.${TRACE_BACKUPS}`;
  try {
    unlinkSync(oldest);
  } catch {
    // no oldest backup yet
  }
  for (let index = TRACE_BACKUPS - 1; index >= 1; index -= 1) {
    const source = `${TRACE_PATH}.${index}`;
    const target = `${TRACE_PATH}.${index + 1}`;
    try {
      renameSync(source, target);
    } catch {
      // backup slot absent
    }
  }
  try {
    renameSync(TRACE_PATH, `${TRACE_PATH}.1`);
  } catch {
    // another event may already have rotated it
  }
}

function trace(event: string, detail: unknown): void {
  if (!TRACE_PATH) return;
  const line = `${new Date().toISOString()}\t${event}\t${oneLine(detail || "")}\n`;
  try {
    mkdirSync(dirname(TRACE_PATH), { recursive: true });
    rotateTrace();
    appendFileSync(TRACE_PATH, line);
  } catch {
    // Tracing must never break a command.
  }
}

function setTracePath(value: unknown): void {
  TRACE_PATH = typeof value === "string" && value ? value : DEFAULT_TRACE;
}

function traceInfo(): { path: string; bytes: number } {
  let bytes = 0;
  try {
    bytes = TRACE_PATH && existsSync(TRACE_PATH) ? statSync(TRACE_PATH).size : 0;
  } catch {
    bytes = 0;
  }
  return { path: TRACE_PATH, bytes };
}

// ---- client token ------------------------------------------------------------

let cachedVoiceToken = "";

function configFilePath(): string {
  const env = process.env.OPENCODE_VOICE_CONFIG_DIR;
  const dir = env ? env : join(homedir(), ".config", "opencode", "voice");
  return join(dir, "config.json");
}

function voiceToken(refresh: boolean = false): string {
  if (refresh) cachedVoiceToken = "";
  if (cachedVoiceToken) return cachedVoiceToken;
  const path = join(dirname(configFilePath()), "client-token");
  try {
    const existing = readFileSync(path, "ascii").trim();
    if (existing.length >= 32 && !/\s/.test(existing)) {
      cachedVoiceToken = existing;
      return existing;
    }
    throw new Error(`client token ${path} is empty or invalid. Delete it and restart the daemon.`);
  } catch (error) {
    if (error && (error as VoiceError)!.code !== "ENOENT") throw error;
  }
  mkdirSync(dirname(path), { recursive: true });
  const fresh = randomBytes(32).toString("base64url");
  try {
    writeFileSync(path, `${fresh}\n`, { encoding: "ascii", mode: 0o600, flag: "wx" });
    cachedVoiceToken = fresh;
    return fresh;
  } catch (error) {
    if (!error || (error as VoiceError)!.code !== "EEXIST") throw error;
    const existing = readFileSync(path, "ascii").trim();
    if (existing.length < 32 || /\s/.test(existing)) {
      throw new Error(`client token ${path} is empty or invalid. Delete it and restart the daemon.`);
    }
    cachedVoiceToken = existing;
    return existing;
  }
}

export { DEFAULT_TOGGLE_KEY, errorMessage, normalizeToggleKey, oneLine, setTracePath, trace, traceInfo, voiceToken };
