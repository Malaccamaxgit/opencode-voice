"""Architecture rules for the catalogue, engine adapters and UI modules."""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

from daemon import catalog

ROOT = Path(__file__).resolve().parents[1]


def _python_sources(base: Path) -> dict[str, str]:
    return {path.relative_to(ROOT).as_posix(): path.read_text(encoding="utf-8") for path in sorted(base.rglob("*.py"))}


def _catalog_sources() -> dict[str, str]:
    return _python_sources(ROOT / "daemon" / "catalog")


def _daemon_sources() -> dict[str, str]:
    return _python_sources(ROOT / "daemon")


def _daemon_sources_outside_engine_packages() -> dict[str, str]:
    return {
        name: source
        for name, source in _daemon_sources().items()
        if not name.startswith(("daemon/catalog/", "daemon/stt/", "daemon/tts/"))
    }


def _ui_sources() -> dict[str, str]:
    paths = (
        sorted((ROOT / "gui").glob("*.ts"))
        + sorted((ROOT / "gui").glob("*.tsx"))
        + sorted((ROOT / "types").glob("*.d.ts"))
    )
    for name in ("tui.tsx", "tui_pickers.ts", "tui_support.ts"):
        candidate = ROOT / name
        if candidate.is_file():
            paths.append(candidate)
    return {path.relative_to(ROOT).as_posix(): path.read_text(encoding="utf-8") for path in paths}


def engine_ids() -> tuple[str, ...]:
    ids = {info.id for info in (*catalog.STT_ENGINES.values(), *catalog.TTS_ENGINES.values())}
    return tuple(sorted(ids))


def catalog_import_violations(sources: dict[str, str]) -> list[str]:
    violations: list[str] = []
    for filename, source in sorted(sources.items()):
        tree = ast.parse(source, filename=filename)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    if root not in sys.stdlib_module_names:
                        violations.append(f"{filename}:{node.lineno} imports {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    if node.level > 1:
                        violations.append(f"{filename}:{node.lineno} imports outside catalog")
                    continue
                root = (node.module or "").split(".")[0]
                if root not in sys.stdlib_module_names:
                    violations.append(f"{filename}:{node.lineno} imports {node.module}")
    return violations


def _import_roots(source: str) -> list[tuple[int, str]]:
    tree = ast.parse(source)
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.append((node.lineno, alias.name.split(".")[0]))
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.append((node.lineno, node.module.split(".")[0]))
    return found


def third_party_import_violations(sources: dict[str, str]) -> list[str]:
    allowed_files = {
        "ptts": {"daemon/tts/phonon.py"},
        "faster_whisper": {"daemon/stt/whisper.py"},
    }
    violations: list[str] = []
    for filename, source in sorted(sources.items()):
        for lineno, root in _import_roots(source):
            if root in allowed_files and filename not in allowed_files[root]:
                violations.append(f"{filename}:{lineno} imports {root}")
            if root == "fermion" and not filename.startswith("daemon/stt/"):
                violations.append(f"{filename}:{lineno} imports {root}")
    return violations


def _docstring_nodes(tree: ast.AST) -> set[int]:
    docstrings: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        body = getattr(node, "body", [])
        if (
            body
            and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)
        ):
            docstrings.add(id(body[0].value))
    return docstrings


def engine_literal_violations(sources: dict[str, str], ids: tuple[str, ...]) -> list[str]:
    violations: list[str] = []
    for filename, source in sorted(sources.items()):
        tree = ast.parse(source, filename=filename)
        docstrings = _docstring_nodes(tree)
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
                continue
            if id(node) in docstrings:
                continue
            lowered = node.value.lower()
            for engine_id in ids:
                if engine_id.lower() in lowered:
                    violations.append(f"{filename}:{node.lineno} contains engine id {engine_id}")
                    break
    return violations


def _strip_ts_comments(source: str) -> str:
    out: list[str] = []
    index = 0
    length = len(source)
    state = "code"
    quote = ""
    while index < length:
        char = source[index]
        nxt = source[index + 1] if index + 1 < length else ""
        if state == "code":
            if char == "/" and nxt == "/":
                state = "line"
                index += 2
                continue
            if char == "/" and nxt == "*":
                state = "block"
                index += 2
                continue
            if char in ("'", '"', "`"):
                state = "string"
                quote = char
                out.append(char)
                index += 1
                continue
            out.append(char)
            index += 1
            continue
        if state == "line":
            if char == "\n":
                state = "code"
                out.append(char)
            index += 1
            continue
        if state == "block":
            if char == "*" and nxt == "/":
                state = "code"
                index += 2
                continue
            if char == "\n":
                out.append(char)
            index += 1
            continue
        out.append(char)
        index += 1
        if char == "\\" and index < length:
            out.append(source[index])
            index += 1
            continue
        if char == quote:
            state = "code"
            quote = ""
    return "".join(out)


def typescript_engine_violations(sources: dict[str, str], ids: tuple[str, ...]) -> list[str]:
    violations: list[str] = []
    for filename, source in sorted(sources.items()):
        stripped = _strip_ts_comments(source)
        for engine_id in ids:
            if re.search(rf"(?<![a-z0-9_]){re.escape(engine_id)}(?![a-z0-9_])", stripped, re.IGNORECASE):
                violations.append(f"{filename} contains engine id {engine_id}")
    return violations


def setting_keys() -> tuple[str, ...]:
    return tuple(
        sorted(
            {
                spec.key
                for info in (*catalog.STT_ENGINES.values(), *catalog.TTS_ENGINES.values())
                for spec in info.settings
            }
        )
    )


def setting_key_violations(sources: dict[str, str], keys: tuple[str, ...]) -> list[str]:
    violations: list[str] = []
    for filename, source in sorted(sources.items()):
        if filename.endswith(".py"):
            tree = ast.parse(source, filename=filename)
            docstrings = _docstring_nodes(tree)
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    if id(node) in docstrings:
                        continue
                    for key in keys:
                        if node.value == key:
                            violations.append(f"{filename}:{node.lineno} contains setting key {key}")
                elif isinstance(node, ast.Name) and node.id in keys:
                    violations.append(f"{filename}:{node.lineno} uses setting key {node.id}")
                elif isinstance(node, ast.Attribute) and node.attr in keys:
                    violations.append(f"{filename}:{node.lineno} uses setting key {node.attr}")
                elif isinstance(node, ast.arg) and node.arg in keys:
                    violations.append(f"{filename}:{node.lineno} uses setting key {node.arg}")
                elif isinstance(node, ast.keyword) and node.arg in keys:
                    violations.append(f"{filename}:{node.lineno} uses setting key {node.arg}")
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name in keys:
                    violations.append(f"{filename}:{node.lineno} uses setting key {node.name}")
        else:
            stripped = _strip_ts_comments(source)
            for key in keys:
                if re.search(rf"(?<![a-zA-Z0-9_]){re.escape(key)}(?![a-zA-Z0-9_])", stripped):
                    violations.append(f"{filename} contains setting key {key}")
    return sorted(set(violations))


def _module_parts(filename: str) -> list[str]:
    path = filename.replace("\\", "/")
    rel = path[len("daemon/") :]
    if rel.endswith(".py"):
        rel = rel[:-3]
    parts = [part for part in rel.split("/") if part and part != "__init__"]
    return ["daemon", *parts]


def _imported_daemon_modules(filename: str, node: ast.AST) -> list[tuple[int, str]]:
    if isinstance(node, ast.Import):
        found = []
        for alias in node.names:
            if alias.name == "daemon" or alias.name.startswith("daemon."):
                found.append((node.lineno, alias.name))
        return found
    if not isinstance(node, ast.ImportFrom):
        return []
    if node.level == 0:
        if not node.module or not (node.module == "daemon" or node.module.startswith("daemon.")):
            return []
        found = [(node.lineno, node.module)]
        for alias in node.names:
            if alias.name != "*":
                found.append((node.lineno, f"{node.module}.{alias.name}"))
        return found
    package = _module_parts(filename)
    if not filename.endswith("__init__.py"):
        package = package[:-1]
    base = package[: len(package) - (node.level - 1)] if node.level > 1 else package[:]
    if node.module:
        return [(node.lineno, ".".join([*base, *node.module.split(".")]))]
    found = []
    for alias in node.names:
        target = base if alias.name == "*" else [*base, alias.name]
        found.append((node.lineno, ".".join(target)))
    return found


def _layer_violation(filename: str, target: str) -> str | None:
    if not (target == "daemon" or target.startswith("daemon.")):
        return None
    parts = target.split(".")
    second = parts[1] if len(parts) > 1 else ""
    if filename.startswith("daemon/catalog/") and second != "catalog":
        return "catalog may import only catalog"
    if filename in ("daemon/paths.py", "daemon/errors.py"):
        return "paths and errors may not import another daemon module"
    if filename.startswith(("daemon/stt/", "daemon/tts/")) or filename in ("daemon/vad.py", "daemon/audio_io.py"):
        if second in ("service", "http_api", "config", "config_store"):
            return "engine packages may not import service, http_api, config or config_store"
    if filename == "daemon/config.py" and second not in ("catalog", "paths", "errors", "text_normalize", "languages"):
        return "config may import only catalog, paths, errors, text_normalize and languages"
    if filename not in ("daemon/http_api.py", "daemon/__main__.py") and second == "service":
        return "only http_api and __main__ may import service"
    if filename != "daemon/__main__.py" and second == "http_api":
        return "only __main__ may import http_api"
    return None


def private_attribute_violations(sources: dict[str, str]) -> list[str]:
    violations: list[str] = []
    for filename, source in sorted(sources.items()):
        tree = ast.parse(source, filename=filename)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Attribute) or not node.attr.startswith("_"):
                continue
            if isinstance(node.value, ast.Name) and node.value.id == "self":
                continue
            violations.append(f"{filename}:{node.lineno} reads private attribute {node.attr}")
    return violations


METHOD_LINE_LIMIT = 65
# Pre-existing VoiceService methods over the limit. Split them in a later change.
LONG_METHOD_ALLOWLIST = {"health", "engines"}


def overlong_method_violations(
    source: str,
    limit: int = METHOD_LINE_LIMIT,
    allowlist: set[str] | frozenset[str] = frozenset(),
) -> list[str]:
    violations: list[str] = []
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef) or node.name != "VoiceService":
            continue
        for item in node.body:
            if not isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if item.name in allowlist:
                continue
            length = item.end_lineno - item.lineno + 1
            if length > limit:
                violations.append(f"daemon/service.py:{item.lineno} {item.name} has {length} lines (limit {limit})")
    return violations


def layer_violations(sources: dict[str, str]) -> list[str]:
    violations: list[str] = []
    for filename, source in sorted(sources.items()):
        tree = ast.parse(source, filename=filename)
        for node in ast.walk(tree):
            for lineno, target in _imported_daemon_modules(filename, node):
                problem = _layer_violation(filename, target)
                if problem:
                    violations.append(f"{filename}:{lineno} imports {target}: {problem}")
    return violations


def test_catalog_imports_only_the_standard_library_and_itself():
    assert catalog_import_violations(_catalog_sources()) == []


def test_third_party_imports_are_confined_to_their_adapter_modules():
    assert third_party_import_violations(_daemon_sources()) == []


def test_engine_names_do_not_appear_in_shared_daemon_literals():
    assert engine_literal_violations(_daemon_sources_outside_engine_packages(), engine_ids()) == []


def test_engine_names_do_not_appear_in_ui_modules_outside_comments():
    assert typescript_engine_violations(_ui_sources(), engine_ids()) == []


def test_daemon_module_layers_never_import_upwards():
    assert layer_violations(_daemon_sources()) == []


def test_config_store_reads_no_private_attribute_of_its_host():
    source = (ROOT / "daemon" / "config_store.py").read_text(encoding="utf-8")
    assert private_attribute_violations({"daemon/config_store.py": source}) == []
    assert private_attribute_violations({"daemon/config_store.py": "host._private\n"})
    assert private_attribute_violations({"daemon/config_store.py": "self._host\nhost.config\n"}) == []


def test_voice_service_methods_stay_within_the_65_line_limit():
    source = (ROOT / "daemon" / "service.py").read_text(encoding="utf-8")
    assert overlong_method_violations(source, allowlist=LONG_METHOD_ALLOWLIST) == []
    long_body = "\n".join(["        pass"] * 70)
    bad = f"class VoiceService:\n    def long(self):\n{long_body}\n"
    assert overlong_method_violations(bad)
    assert overlong_method_violations(bad, allowlist={"long"}) == []
    other = f"class Other:\n    def long(self):\n{long_body}\n"
    assert overlong_method_violations(other) == []
    ok = "class VoiceService:\n    def short(self):\n        pass\n"
    assert overlong_method_violations(ok) == []


def test_layer_rule_rejects_and_accepts_samples():
    assert layer_violations({"daemon/catalog/bad.py": "from ..config import x\n"})
    assert layer_violations({"daemon/catalog/good.py": "from .types import Voice\n"}) == []
    assert layer_violations({"daemon/paths.py": "from .config import config_path\n"})
    assert layer_violations({"daemon/paths.py": "from pathlib import Path\n"}) == []
    assert layer_violations({"daemon/tts/acme.py": "def f():\n    from ..config import models_dir\n"})
    assert layer_violations({"daemon/tts/acme.py": "from ..paths import models_dir\n"}) == []
    assert layer_violations({"daemon/config.py": "from .service import PROTOCOL_VERSION\n"})
    assert (
        layer_violations(
            {
                "daemon/config.py": (
                    "from .catalog import DEFAULT_STT\n"
                    "from .paths import config_path\n"
                    "from .errors import ConflictError\n"
                    "from .text_normalize import language_code\n"
                    "from .languages import normalize_languages\n"
                )
            }
        )
        == []
    )
    assert layer_violations({"daemon/worker.py": "from .service import VoiceService\n"})
    assert layer_violations({"daemon/http_api.py": "from .service import PROTOCOL_VERSION\n"}) == []
    assert layer_violations({"daemon/worker.py": "from .http_api import make_server\n"})
    assert layer_violations({"daemon/__main__.py": "from .http_api import make_server\n"}) == []


def test_engine_setting_keys_do_not_appear_in_shared_code():
    keys = setting_keys()
    assert setting_key_violations(_daemon_sources_outside_engine_packages(), keys) == []
    assert setting_key_violations(_ui_sources(), keys) == []


def test_setting_key_checks_reject_bad_sources_and_accept_clean_sources():
    keys = ("sttModel", "phononVoiceFr")
    assert setting_key_violations({"daemon/service.py": 'name = "sttModel"\n'}, keys)
    assert setting_key_violations({"daemon/service.py": "name = config.sttModel\n"}, keys)
    assert setting_key_violations({"daemon/service.py": "def sttModel():\n    pass\n"}, keys)
    assert setting_key_violations({"types/voice.d.ts": "interface V { phononVoiceFr?: string }\n"}, keys)
    assert setting_key_violations({"daemon/service.py": 'name = "generic"\n'}, keys) == []
    assert (
        setting_key_violations({"types/voice.d.ts": "// sttModel note\ninterface V { speed?: number }\n"}, keys) == []
    )


def test_architecture_checks_reject_bad_sources():
    assert catalog_import_violations({"catalog/bad.py": "import numpy\n"})
    assert (
        catalog_import_violations({"catalog/good.py": "from __future__ import annotations\nfrom .types import Voice\n"})
        == []
    )
    ids = ("phonon",)
    assert engine_literal_violations({"daemon/service.py": 'name = "phonon"\n'}, ids)
    assert engine_literal_violations({"daemon/service.py": 'name = "generic"\n'}, ids) == []
    assert engine_literal_violations({"daemon/service.py": '"""phonon docstring"""\n'}, ids) == []
    assert engine_literal_violations({"daemon/audio_io.py": '"""whisper"""\nname = "phonon"\n'}, ("phonon",))
    assert engine_literal_violations({"daemon/audio_io.py": '"""phonon"""\nname = "generic"\n'}, ids) == []
    assert third_party_import_violations({"daemon/service.py": "import ptts\n"})
    assert third_party_import_violations({"daemon/tts/phonon.py": "import ptts\n"}) == []
    assert typescript_engine_violations({"gui/voice_setup.ts": 'const name = "Phonon";\n'}, ids)
    assert (
        typescript_engine_violations(
            {"gui/voice_setup.ts": '// Phonon note\nconst value = "https://example.test";\n'}, ids
        )
        == []
    )
