import test from "node:test";
import assert from "node:assert/strict";
import { needsSpeechRewrite, oneLine, speechRewritePrompt } from "../../gui/voice_text.ts";

test("diagnostic text is flattened to one bounded line", () => {
  const value = oneLine("first line\nSECRET BODY\r\nthird line", 18);
  assert.equal(value.includes("\n"), false);
  assert.equal(value.includes("\r"), false);
  assert.equal(value.length <= 18, true);
  assert.equal(value, "first line SECRET ");
});

test("only answers with code or a path need the speech rewrite", () => {
  for (const text of [
    "Run `print()` now.",
    "Look at this:\n```\nprint('hello')\n```",
    "~~~\ncode\n~~~",
    "Open D:\\Downloads\\Document.txt.",
    "Open C:/Users/me/file.txt.",
    "Open \\\\server\\share\\file.txt.",
    "Open ./src/app.ts.",
    "Open ~/notes.txt.",
  ]) {
    assert.equal(needsSpeechRewrite(text), true, text);
  }
  for (const text of [
    "",
    "Yes.",
    "The tests passed.",
    "Visit https://example.com/docs for the guide.",
    "The ratio is 16:9 today.",
    "Use a and/or b.",
  ]) {
    assert.equal(needsSpeechRewrite(text), false, text);
  }
});

test("the speech rewrite prompt asks for a faithful spoken rewrite", () => {
  const prompt = speechRewritePrompt("See D:\\Downloads\\Document.txt.");
  assert.match(prompt, /Rewrite the text below for a text-to-speech voice/);
  assert.match(prompt, /Keep the same language as the original text/);
  assert.match(prompt, /Keep every fact, name, number, warning and conclusion/);
  assert.match(prompt, /D:\\Downloads\\Document\.txt/);
  assert.match(prompt, /le fichier Document\.txt/);
  assert.match(prompt, /Explain what a short code snippet does/);
  assert.match(prompt, /Remove Markdown/);
  assert.match(prompt, /Return only the rewritten text to speak/);
  assert.ok(prompt.endsWith("TEXT:\nSee D:\\Downloads\\Document.txt."));
});
