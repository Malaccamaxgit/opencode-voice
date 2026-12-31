import test from "node:test";
import assert from "node:assert/strict";
import { permissionRequest } from "../../gui/voice_prompts.ts";

test("only Latin text that the voice speaks plainly can be approved", () => {
  for (const resources of [["rm \u0443\u0434\u0430\u043b\u0438\u0442\u044c"], ["bash \u5220\u9664"], ["bash \u2460"], ["bash \u00b2"]]) {
    const request = permissionRequest({ action: "bash", resources }, "en");
    assert.equal(request.whole, false, resources[0]);
  }
  for (const resources of [["rm notes.txt"], ["d\u00e9placer \u00e9t\u00e9.txt"], ["echo hello"], ["C:/Users/alex" + "/notes.txt"]]) {
    const request = permissionRequest({ action: "bash", resources }, "en");
    assert.equal(request.whole, true, resources[0]);
  }
  assert.equal(permissionRequest({ action: "bash", message: "Run rm notes.txt", resources: [] }, "fr").whole, true);
});

test("permission metadata is spoken when it is short, and unread details allow deny only", () => {
  const read = permissionRequest({ action: "read", resources: ["src/a.ts"], metadata: { root: "src" } }, "en");
  assert.equal(read.whole, true);
  assert.match(read.speech, /Details: root colon src\./);

  const edit = permissionRequest(
    {
      action: "edit",
      resources: ["src/a.ts"],
      metadata: { filepath: "src/a.ts", diff: "@@ -1 +1 @@\n-old\n+new", files: [{ file: "src/a.ts", patch: "@@ -1 +1 @@" }] },
    },
    "en",
  );
  assert.equal(edit.whole, false);
  assert.ok(edit.speech.includes("More details on screen."));
  assert.equal(edit.speech.includes("old"), false);

  const long = permissionRequest({ action: "read", resources: ["a.ts"], metadata: { note: "x".repeat(201) } }, "en");
  assert.equal(long.whole, false);
  assert.ok(long.speech.includes("More details on screen."));

  const nested = permissionRequest({ action: "read", resources: ["a.ts"], metadata: { files: ["a.ts"] } }, "en");
  assert.equal(nested.whole, false);
  assert.ok(nested.speech.includes("More details on screen."));

  const french = permissionRequest({ action: "edit", resources: ["a.ts"], metadata: { files: ["a.ts"] } }, "fr");
  assert.equal(french.whole, false);
  assert.ok(french.speech.includes("Plus de d\u00e9tails \u00e0 l'\u00e9cran."));

  const unsafe = permissionRequest({ action: "edit", resources: ["a.ts"], metadata: { note: "\u0443\u0434\u0430\u043b\u0438\u0442\u044c" } }, "en");
  assert.equal(unsafe.whole, false);

  const duplicate = permissionRequest(
    { action: "webfetch", resources: ["https://example.test"], metadata: { url: "https://example.test" } },
    "en",
  );
  assert.equal(duplicate.whole, true);
  assert.equal(duplicate.speech.includes("Details"), false);

  const empty = permissionRequest({ action: "read", resources: ["a.ts"], metadata: {} }, "en");
  assert.equal(empty.whole, true);
  assert.equal(empty.speech.includes("Details"), false);
});
