import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import ts from "typescript";

const ROOT = fileURLToPath(new URL("../../", import.meta.url));

function anyLines(name, source) {
  const file = ts.createSourceFile(name, source, ts.ScriptTarget.ES2022, true);
  const found = [];
  (function visit(node) {
    if (node.kind === ts.SyntaxKind.AnyKeyword) {
      found.push(`${name}:${file.getLineAndCharacterOfPosition(node.getStart()).line + 1}`);
    }
    ts.forEachChild(node, visit);
  })(file);
  return found;
}

test("no source file uses the any type", () => {
  assert.deepEqual(anyLines("control.ts", "const a = 1;\nlet b: any;"), ["control.ts:2"]);
  const names = ["", "gui/", "types/"].flatMap((folder) =>
    readdirSync(ROOT + folder)
      .filter((name) => /\.tsx?$/.test(name))
      .map((name) => folder + name),
  );
  assert.ok(names.includes("tui.tsx") && names.includes("gui/voice_core.ts") && names.includes("types/voice.d.ts"));
  assert.deepEqual(names.flatMap((name) => anyLines(name, readFileSync(ROOT + name, "utf8"))), []);
});
