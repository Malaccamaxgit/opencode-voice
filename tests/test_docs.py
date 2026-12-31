"""Checks for documentation code examples."""

from __future__ import annotations

import ast
import json
import re
import tomllib
from pathlib import Path

from daemon.config import DEFAULT_CONFIG

ROOT = Path(__file__).resolve().parents[1]


def python_examples(text: str) -> list[tuple[int, str]]:
    examples: list[tuple[int, str]] = []
    for match in re.finditer(r"```python\r?\n(.*?)```", text, re.DOTALL):
        line = text.count("\n", 0, match.start()) + 1
        examples.append((line, match.group(1)))
    return examples


CONTRACTS = {
    "SpeechSynthesizer": "daemon/tts/types.py",
    "SpeechRecognizer": "daemon/stt/types.py",
    "LanguageIdentifier": "daemon/stt/types.py",
    "SpeechDetector": "daemon/vad.py",
}


def class_members(source: str) -> dict[str, set[str]]:
    """Method and annotated attribute names of each class in a Python source."""
    classes: dict[str, set[str]] = {}
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.ClassDef):
            continue
        members: set[str] = set()
        for item in node.body:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                members.add(item.name)
            elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                members.add(item.target.id)
        classes[node.name] = members
    return classes


def test_contract_listings_in_adding_an_engine_match_the_protocols():
    guide = (ROOT / "docs" / "ADDING_AN_ENGINE.md").read_text(encoding="utf-8")
    listed: dict[str, set[str]] = {}
    for _line, source in python_examples(guide):
        for name, members in class_members(source).items():
            if name in CONTRACTS:
                listed[name] = members
    for name, path in CONTRACTS.items():
        real = class_members((ROOT / path).read_text(encoding="utf-8"))[name]
        assert name in listed, f"docs/ADDING_AN_ENGINE.md has no contract listing for {name}"
        assert listed[name] == real, (
            f"{name} listing differs from {path}. "
            f"Missing in the guide: {sorted(real - listed[name])}. Not in the code: {sorted(listed[name] - real)}."
        )


def test_config_example_has_the_default_config_keys():
    example = json.loads((ROOT / "config.example.json").read_text(encoding="utf-8"))
    assert set(example) == set(DEFAULT_CONFIG)


def test_third_party_notices_name_each_runtime_dependency():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    table = notices.split("## Python runtime dependencies", 1)[1].split("\n## ", 1)[0]
    rows = {line.split("|")[1].strip() for line in table.splitlines() if line.startswith("|")}
    names = [re.match(r"[A-Za-z0-9._-]+", item).group(0) for item in project["dependencies"]]
    assert [name for name in names if name not in rows] == []


def documented_routes(text: str) -> set[tuple[str, str]]:
    lines = text.splitlines()
    try:
        start = lines.index("| Method and route | Body | Result |") + 1
    except ValueError:
        return set()
    routes: set[tuple[str, str]] = set()
    for line in lines[start:]:
        if not line.startswith("|"):
            break
        if line.startswith("|---"):
            continue
        cell = line.split("|")[1]
        match = re.search(r"`(GET|POST|PUT|PATCH|DELETE) (/[^`]*)`", cell)
        if match:
            routes.add((match.group(1), match.group(2)))
    return routes


def implemented_routes(source: str) -> set[tuple[str, str]]:
    routes: set[tuple[str, str]] = set()
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.ClassDef) or node.name != "VoiceHandler":
            continue
        for item in node.body:
            if not isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) or not item.name.startswith("do_"):
                continue
            method = item.name[3:]
            for child in ast.walk(item):
                if not isinstance(child, ast.Compare) or len(child.ops) != 1:
                    continue
                if not isinstance(child.ops[0], ast.Eq):
                    continue
                sides = (child.left, child.comparators[0])
                constant = next((side for side in sides if isinstance(side, ast.Constant)), None)
                name = next((side for side in sides if not isinstance(side, ast.Constant)), None)
                if not isinstance(constant, ast.Constant) or not isinstance(constant.value, str):
                    continue
                is_path = (isinstance(name, ast.Name) and name.id == "path") or (
                    isinstance(name, ast.Attribute)
                    and name.attr == "path"
                    and isinstance(name.value, ast.Name)
                    and name.value.id == "self"
                )
                if is_path:
                    routes.add((method, constant.value))
    return routes


def test_route_table_in_architecture_matches_http_api():
    documented = documented_routes((ROOT / "docs" / "ARCHITECTURE.md").read_text(encoding="utf-8"))
    implemented = implemented_routes((ROOT / "daemon" / "http_api.py").read_text(encoding="utf-8"))
    assert documented == implemented, (
        f"Documented only: {sorted(documented - implemented)}. Implemented only: {sorted(implemented - documented)}."
    )
    assert ("POST", "/listen") in implemented


def test_route_readers_read_samples():
    table = (
        "| Method and route | Body | Result |\n"
        "|---|---|---|\n"
        "| `GET /health` | | `{ok}` |\n"
        "| `POST /listen` | owner | `{text}` |\n"
    )
    assert documented_routes(table) == {("GET", "/health"), ("POST", "/listen")}
    source = (
        "class VoiceHandler:\n"
        "    def do_GET(self):\n"
        "        if self.path == '/hello':\n"
        "            pass\n"
        "        if path == '/health':\n"
        "            pass\n"
    )
    assert implemented_routes(source) == {("GET", "/hello"), ("GET", "/health")}
    variable = "class VoiceHandler:\n    def do_GET(self):\n        if self.path == other:\n            pass\n"
    assert implemented_routes(variable) == set()


def test_every_python_example_in_adding_an_engine_parses():
    guide = (ROOT / "docs" / "ADDING_AN_ENGINE.md").read_text(encoding="utf-8")
    examples = python_examples(guide)
    assert examples, "docs/ADDING_AN_ENGINE.md must contain Python examples"
    for line, source in examples:
        try:
            ast.parse(source)
        except SyntaxError as exc:
            raise AssertionError(
                f"docs/ADDING_AN_ENGINE.md python example at line {line} does not parse: {exc}"
            ) from exc
