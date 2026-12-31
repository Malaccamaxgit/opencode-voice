import test from "node:test";
import assert from "node:assert/strict";
import { existsSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const dir = mkdtempSync(join(tmpdir(), "opencode-voice-test-"));
// Set before any token read, so no test can reach the live configuration.
process.env.OPENCODE_VOICE_CONFIG_DIR = join(dir, "config");
const { DEFAULT_TOGGLE_KEY, normalizeToggleKey, setTracePath, trace, traceInfo, voiceToken } = await import("../../tui_support.ts");

test("the client token is created once, cached and read again on refresh", () => {
  const first = voiceToken();
  assert.ok(first.length >= 32);
  const path = join(dir, "config", "client-token");
  assert.equal(readFileSync(path, "ascii").trim(), first);
  const next = "n".repeat(43);
  writeFileSync(path, `${next}\n`, "ascii");
  assert.equal(voiceToken(), first);
  assert.equal(voiceToken(true), next);
  writeFileSync(path, "short", "ascii");
  assert.throws(() => voiceToken(true), /empty or invalid/);
});

test("the TUI toggle key defaults to F9 and accepts validated shortcuts", () => {
  assert.equal(DEFAULT_TOGGLE_KEY, "f9");
  assert.equal(normalizeToggleKey(undefined), "f9");
  assert.equal(normalizeToggleKey(null), "f9");
  assert.equal(normalizeToggleKey("f9"), "f9");
  assert.equal(normalizeToggleKey(" F9 "), "f9");
  assert.equal(normalizeToggleKey("F12"), "f12");
  assert.equal(normalizeToggleKey("a"), "a");
  assert.equal(normalizeToggleKey("Ctrl+Alt+V"), "ctrl+alt+v");
  assert.equal(normalizeToggleKey("mod+shift+space"), "mod+shift+space");
  assert.equal(normalizeToggleKey("ctrl+pageup"), "ctrl+pageup");
  assert.throws(() => normalizeToggleKey(""), /empty/);
  assert.throws(() => normalizeToggleKey("   "), /empty/);
  assert.throws(() => normalizeToggleKey(9), /must be a string/);
  assert.throws(() => normalizeToggleKey(true), /must be a string/);
  assert.throws(() => normalizeToggleKey("f25"), /unknown key/);
  assert.throws(() => normalizeToggleKey("ctrl+"), /not a valid shortcut/);
  assert.throws(() => normalizeToggleKey("ctrl++v"), /not a valid shortcut/);
  assert.throws(() => normalizeToggleKey("hyper+v"), /unknown modifier/);
  assert.throws(() => normalizeToggleKey("ctrl+ctrl+v"), /repeats a modifier/);
  assert.throws(() => normalizeToggleKey("v+ctrl"), /unknown modifier/);
  assert.throws(() => normalizeToggleKey("ctrl+alt+shift+mod+meta+x+y"), /not a valid shortcut/);
  assert.throws(() => normalizeToggleKey("ctrl+ab"), /unknown key/);
  assert.throws(() => normalizeToggleKey("ctrl+unknown"), /unknown key/);
});

test("the trace stays on one line per event and rotates at its limit", () => {
  assert.equal(traceInfo().path, join(tmpdir(), "opencode", "voice-plugin-trace.log"));
  const path = join(dir, "trace.log");
  setTracePath(path);
  trace("event", "two\nlines");
  assert.equal(readFileSync(path, "utf8").trim().split("\n").length, 1);
  assert.equal(traceInfo().path, path);
  writeFileSync(path, "x".repeat(1_000_000));
  trace("after", "rotation");
  assert.ok(existsSync(`${path}.1`));
  assert.ok(traceInfo().bytes < 1000);
});
