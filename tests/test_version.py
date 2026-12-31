import hashlib
import json
import tomllib
from pathlib import Path

from daemon import __version__

ROOT = Path(__file__).resolve().parents[1]


def test_all_version_numbers_match():
    assert __version__ == "0.9.0"
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    package = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
    plugin = tomllib.loads((ROOT / "gui" / "plugin.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["version"] == __version__
    assert package["version"] == __version__
    assert plugin["version"] == __version__
    lock = json.loads((ROOT / "package-lock.json").read_text(encoding="utf-8"))
    assert lock["version"] == __version__
    assert lock["packages"][""]["version"] == __version__
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert f"## [{__version__}]" in changelog


def test_security_policy_names_the_current_minor_release():
    major, minor, _patch = __version__.split(".")
    security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert f"Security fixes apply to the {major}.{minor}.x release line." in security


def test_node_engine_matches_the_locked_dependency_minimum():
    package = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
    assert package["engines"]["node"] == ">=22.19.0"


def test_bundled_silero_vad_model_matches_its_pin():
    path = ROOT / "daemon" / "assets" / "silero_vad_v6.onnx"
    assert path.is_file()
    assert path.stat().st_size == 1245151
    assert (
        hashlib.sha256(path.read_bytes()).hexdigest()
        == "4cbf549b8326f60f80f2536d9eefeb450a9abe83365a098031c89719f1be17d2"
    )


def test_required_third_party_license_texts_exist():
    required = {
        "licenses/fermion-research-0.3.46/LICENSE": "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30",
        "licenses/fermion-research-0.3.46/LICENSE-LLVM-OPENMP.txt": "8d85c1057d742e597985c7d4e6320b015a9139385cff4cbae06ffc0ebe89afee",
        "licenses/fermion-research-0.3.46/LICENSE-NEUTRINO-2.md": "4262eb40b8a9ffd4d1fd6eb8eb60d029e65e7e130e3f2b60986e942373932537",
        "licenses/fermion-research-0.3.46/LICENSE-PHONON-NANO.md": "5e1ddd98505fbb22129ad4282450658a37d409d7fc633aa462d84c53d3bf89d9",
        "licenses/fermion-research-0.3.46/NOTICE": "8cdce1e9cd851daae99e5dd3e1ed5c72db12c90e42620da384fe678a0ca2ad93",
        "licenses/fermion-research-0.3.46/NOTICE-NEUTRINO-2": "d22bfee11cb6a945aec719c6ef8949c63fb5830d69576d76a960c309527f902a",
        "licenses/tinyasr-c2e03f26/LICENSE": "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30",
        "licenses/tinyasr-c2e03f26/THIRD_PARTY_NOTICES.md": "8dd74232fa2dc7c353577bef57015c50dd8faf0f2d974c3c1dc99a54b860b924",
        "licenses/silero-vad-LICENSE.txt": "2e63e9a38b6e8fc0c7bc37ce174caca1862870856c6daf5697cfb785e925520b",
    }
    for relative, expected in required.items():
        path = ROOT / relative
        assert path.is_file() and path.stat().st_size > 100, relative
        assert hashlib.sha256(path.read_bytes()).hexdigest() == expected, relative
