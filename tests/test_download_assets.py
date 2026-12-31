import hashlib
import importlib.util
import os
import sys
import types
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "download_assets.py"
_spec = importlib.util.spec_from_file_location("download_assets", SCRIPT)
assets = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(assets)


def catalogue_voice_ids(language: str) -> list[str]:
    from daemon.catalog import TTS_ENGINES

    return [Path(voice.asset.local).stem for voice in TTS_ENGINES["phonon"].voices[language] if voice.asset is not None]


class FakeResponse:
    def __init__(self, body: bytes, content_length: int):
        self.body = body
        self.position = 0
        self.headers = {"Content-Length": str(content_length)}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, size: int) -> bytes:
        chunk = self.body[self.position : self.position + size]
        self.position += len(chunk)
        return chunk


def test_short_download_is_rejected_and_not_cached(monkeypatch, tmp_path):
    body = b"x" * 100
    monkeypatch.setattr(assets.urllib.request, "urlopen", lambda url, timeout=0: FakeResponse(body, 200))
    dest = tmp_path / "archive.zip"
    with pytest.raises(RuntimeError, match="incomplete"):
        assets.download("https://example.test/archive.zip", dest, "test")
    assert not dest.exists()
    assert not (tmp_path / "archive.zip.part").exists()


def test_wrong_sha256_is_rejected(monkeypatch, tmp_path):
    body = b"payload"
    monkeypatch.setattr(assets.urllib.request, "urlopen", lambda url, timeout=0: FakeResponse(body, len(body)))
    dest = tmp_path / "archive.zip"
    with pytest.raises(RuntimeError, match="SHA-256"):
        assets.download(
            "https://example.test/archive.zip",
            dest,
            "test",
            expected_size=len(body),
            expected_sha256="0" * 64,
        )
    assert not dest.exists()

    digest = hashlib.sha256(body).hexdigest()
    assets.download(
        "https://example.test/archive.zip",
        dest,
        "test",
        expected_size=len(body),
        expected_sha256=digest,
    )
    assert dest.read_bytes() == body


def test_a_valid_cache_entry_is_checked_again(monkeypatch, tmp_path):
    dest = tmp_path / "archive.zip"
    dest.write_bytes(b"tampered")
    called = []
    monkeypatch.setattr(assets.urllib.request, "urlopen", lambda *a, **k: called.append(1))
    with pytest.raises(RuntimeError, match="SHA-256"):
        assets.download(
            "https://example.test/archive.zip",
            dest,
            "test",
            expected_size=len(b"tampered"),
            expected_sha256="0" * 64,
        )
    assert called == []


def test_all_reports_a_failed_phonon_and_exits_nonzero(monkeypatch, capsys):
    calls = []

    def broken_phonon(*_args, **_kwargs):
        calls.append("phonon")
        raise RuntimeError("gated model: login required")

    monkeypatch.setattr(assets.shutil, "which", lambda name: "nvidia-smi" if name == "nvidia-smi" else None)
    monkeypatch.setattr(assets, "install_cuda", lambda: calls.append("cuda"))
    monkeypatch.setattr(assets, "install_phonon", broken_phonon)
    monkeypatch.setattr(assets, "install_whisper", lambda: calls.append("whisper"))
    monkeypatch.setattr(assets, "install_phonon_stt", lambda **_kwargs: calls.append("phonon-stt"))
    assert assets.main(["--all"]) == 1
    assert calls == ["cuda", "phonon", "whisper", "phonon-stt"]
    last = capsys.readouterr().out.strip().splitlines()[-1]
    assert "missing" in last and "phonon" in last and "--phonon" in last


def test_every_download_is_pinned():
    from daemon.catalog import STT_ENGINES, TTS_ENGINES

    for url, sha256, _wanted in assets.CUDA_FILES.values():
        assert url.startswith("https://developer.download.nvidia.com/")
        assert len(sha256) == 64 and all(character in "0123456789abcdef" for character in sha256)
    for model, model_assets in TTS_ENGINES["phonon"].assets.items():
        assert model_assets
        for asset in model_assets:
            assert asset.repo.startswith("gradium/phonon-40m-")
            assert len(asset.revision) == 40 and all(character in "0123456789abcdef" for character in asset.revision)
            assert asset.remote.endswith((".json", ".jinja", ".model", ".gguf", ".safetensors"))
            assert asset.local == f"phonon-{model}/{asset.remote}"
            assert asset.size > 0
            assert len(asset.sha256) == 64 and all(character in "0123456789abcdef" for character in asset.sha256)
    voice_assets = [voice.asset for voices in TTS_ENGINES["phonon"].voices.values() for voice in voices]
    assert len(voice_assets) >= sum(len(catalogue_voice_ids(language)) for language in ("fr", "en"))
    for asset in voice_assets:
        assert asset is not None
        assert len(asset.revision) == 40
        assert all(character in "0123456789abcdef" for character in asset.revision)
        assert asset.size == 256136
        assert len(asset.sha256) == 64 and all(character in "0123456789abcdef" for character in asset.sha256)
    whisper_assets = STT_ENGINES["whisper"].assets["large-v3-turbo"]
    assert len(whisper_assets) >= 5
    for asset in whisper_assets:
        assert asset.repo == "mobiuslabsgmbh/faster-whisper-large-v3-turbo"
        assert len(asset.revision) == 40
        assert all(character in "0123456789abcdef" for character in asset.revision)
        assert asset.local == f"whisper-large-v3-turbo/{asset.remote}"
        assert asset.size > 0
        assert len(asset.sha256) == 64 and all(character in "0123456789abcdef" for character in asset.sha256)


def test_asset_local_dir_requires_local_to_end_with_remote():
    from daemon.catalog import AssetFile

    good = AssetFile(
        repo="repo/model",
        revision="0" * 40,
        remote="voices/voice.safetensors",
        local="phonon-voices/voices/voice.safetensors",
        size=1,
        sha256="0" * 64,
    )
    bad = AssetFile(
        repo="repo/model",
        revision="0" * 40,
        remote="voices/voice.safetensors",
        local="phonon-voices/other.safetensors",
        size=1,
        sha256="0" * 64,
    )
    assert assets._asset_local_dir(good).name == "phonon-voices"
    with pytest.raises(ValueError, match="must end with remote"):
        assets._asset_local_dir(bad)


def test_bundled_tinyasr_dll_matches_its_pin():
    data = assets.BUNDLED_TINYASR_DLL.read_bytes()
    assert len(data) == assets.TINYASR_DLL_SIZE
    assert hashlib.sha256(data).hexdigest() == assets.TINYASR_DLL_SHA256


@pytest.mark.skipif(os.name != "nt", reason="bundled tinyasr DLL is Windows x64")
def test_phonon_stt_installs_the_bundled_tinyasr_dll(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENCODE_VOICE_MODELS_DIR", str(tmp_path))
    monkeypatch.setattr(assets, "_cached_file_ok", lambda *args, **kwargs: True)
    assets.install_phonon_stt()
    dll = tmp_path / "phonon-stt" / "tinyasr.dll"
    assert dll.read_bytes() == assets.BUNDLED_TINYASR_DLL.read_bytes()


def test_phonon_gated_error_names_repo_and_login(monkeypatch, tmp_path):
    def refuse(**kwargs):
        raise RuntimeError("403 Forbidden")

    import huggingface_hub

    monkeypatch.setattr(huggingface_hub, "hf_hub_download", refuse)
    with pytest.raises(RuntimeError, match="Accept the terms for gradium/phonon-40m-fr") as excinfo:
        assets._download_hf_file(
            "gradium/phonon-40m-fr",
            "config.json",
            "dfb11c3a9bf695b4276d3fa6a79c99030e96813e",
            tmp_path,
            4241,
            "5915619c48c42faac1c5cb3d1526d1d90a18d21422addfd10db1c811a1466bb5",
            "phonon",
            "fr/config.json",
        )
    assert "hf auth login" in str(excinfo.value)


def test_no_md5_or_duplicate_cuda_path_remains():
    source = SCRIPT.read_text(encoding="utf-8")
    assert "md5" not in source.lower()
    assert "def cuda_bin_dir" not in source
    assert "from daemon.cuda import cuda_bin_dir" in source


def test_cuda_is_skipped_without_nvidia_smi(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(assets, "install_cuda", lambda: calls.append("cuda"))
    monkeypatch.setattr(assets, "install_phonon", lambda *args, **kwargs: calls.append("phonon"))
    monkeypatch.setattr(assets, "install_whisper", lambda: calls.append("whisper"))
    monkeypatch.setattr(assets, "install_phonon_stt", lambda **_kwargs: calls.append("phonon-stt"))
    monkeypatch.setattr(assets.shutil, "which", lambda name: None)
    assert assets.main(["--all"]) == 0
    assert calls == ["phonon", "whisper", "phonon-stt"]
    output = capsys.readouterr().out
    assert "skipping CUDA" in output and "nvidia-smi" in output


def test_cuda_runs_when_nvidia_smi_is_found(monkeypatch):
    calls = []
    monkeypatch.setattr(assets, "install_cuda", lambda: calls.append("cuda"))
    monkeypatch.setattr(assets, "install_phonon", lambda *args, **kwargs: calls.append("phonon"))
    monkeypatch.setattr(assets, "install_whisper", lambda: calls.append("whisper"))
    monkeypatch.setattr(assets, "install_phonon_stt", lambda **_kwargs: calls.append("phonon-stt"))
    monkeypatch.setattr(assets.shutil, "which", lambda name: "nvidia-smi" if name == "nvidia-smi" else None)
    assert assets.main(["--all"]) == 0
    assert calls == ["cuda", "phonon", "whisper", "phonon-stt"]


def test_skip_cuda_flag_skips_even_with_nvidia_smi(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(assets, "install_cuda", lambda: calls.append("cuda"))
    monkeypatch.setattr(assets, "install_phonon", lambda *args, **kwargs: calls.append("phonon"))
    monkeypatch.setattr(assets, "install_whisper", lambda: calls.append("whisper"))
    monkeypatch.setattr(assets, "install_phonon_stt", lambda **_kwargs: calls.append("phonon-stt"))
    monkeypatch.setattr(assets.shutil, "which", lambda name: "nvidia-smi")
    assert assets.main(["--all", "--skip-cuda"]) == 0
    assert calls == ["phonon", "whisper", "phonon-stt"]
    assert "skipping CUDA" in capsys.readouterr().out


def _record_phonon_downloads(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENCODE_VOICE_MODELS_DIR", str(tmp_path))
    calls = []
    monkeypatch.setattr(assets, "_cached_file_ok", lambda *args, **kwargs: False)

    def fake_download(repo_id, filename, revision, dest, expected_size, expected_sha256, stage, label):
        calls.append((Path(dest).name, filename))

    monkeypatch.setattr(assets, "_download_hf_file", fake_download)
    return calls


def test_phonon_install_defaults_to_every_language_and_model(monkeypatch, tmp_path):
    calls = _record_phonon_downloads(monkeypatch, tmp_path)
    assets.install_phonon()
    models = {dest for dest, _name in calls if dest.startswith("phonon-") and dest != "phonon-voices"}
    assert models == {"phonon-fr", "phonon-en", "phonon-multilingual"}
    voices = [name for dest, name in calls if dest == "phonon-voices"]
    assert len(voices) == len(catalogue_voice_ids("fr")) + len(catalogue_voice_ids("en"))


def test_english_only_install_takes_only_english_models_and_voices(monkeypatch, tmp_path):
    calls = _record_phonon_downloads(monkeypatch, tmp_path)
    assets.install_phonon("en", "dedicated")
    assert {dest for dest, _name in calls if dest.startswith("phonon-") and dest != "phonon-voices"} == {"phonon-en"}
    voices = [name for dest, name in calls if dest == "phonon-voices"]
    expected = [f"voices/{voice_id}.safetensors" for voice_id in catalogue_voice_ids("en")]
    assert sorted(voices) == sorted(expected)


def test_english_only_install_can_take_the_multilingual_model(monkeypatch, tmp_path):
    calls = _record_phonon_downloads(monkeypatch, tmp_path)
    assets.install_phonon("en", "multilingual")
    assert {dest for dest, _name in calls if dest.startswith("phonon-") and dest != "phonon-voices"} == {
        "phonon-multilingual"
    }
    voices = [name for dest, name in calls if dest == "phonon-voices"]
    expected = [f"voices/{voice_id}.safetensors" for voice_id in catalogue_voice_ids("en")]
    assert sorted(voices) == sorted(expected)


def test_main_passes_language_and_phonon_model_choices(monkeypatch):
    seen = {}
    monkeypatch.setattr(assets, "install_cuda", lambda: None)
    monkeypatch.setattr(assets, "install_whisper", lambda: None)

    def fake_phonon(languages="both", phonon_model="both"):
        seen.update(languages=languages, phonon_model=phonon_model)

    monkeypatch.setattr(assets, "install_phonon", fake_phonon)
    assert assets.main(["--phonon", "--languages", "en", "--phonon-model", "multilingual"]) == 0
    assert seen == {"languages": "en", "phonon_model": "multilingual"}


def test_install_phonon_model_uses_the_pinned_fermion_loader(monkeypatch):
    calls = []
    fake = types.ModuleType("fermion")
    fake.load_speech = lambda model, quiet=True: calls.append((model, quiet))
    monkeypatch.setitem(sys.modules, "fermion", fake)
    assets.install_phonon_model()
    assert calls == [("phonon-2.5", True)]


def test_cuda_archive_is_removed_and_recorded_dlls_are_not_downloaded_again(monkeypatch, tmp_path):
    import io
    import zipfile

    monkeypatch.setattr(assets, "TEMP_DOWNLOADS", tmp_path / "downloads")
    target = tmp_path / "cuda"
    monkeypatch.setenv("OPENCODE_VOICE_CUDA_DIR", str(target))
    payload = b"DLLDATA" * 16
    url = "https://developer.download.nvidia.com/compute/cudnn/test/archive.zip"
    monkeypatch.setattr(assets, "CUDA_FILES", {"cudnn": (url, "b" * 64, None)})
    calls = []

    def fake_download(dest_url, archive, stage, **kwargs):
        calls.append(dest_url)
        archive.parent.mkdir(parents=True, exist_ok=True)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as zf:
            zf.writestr("cuda/bin/cudnn_ops.dll", payload)
            zf.writestr("cuda/lib/cudnn_ops_static.dll", b"static")
            zf.writestr("cuda/bin/readme.txt", b"text")
        archive.write_bytes(buffer.getvalue())

    monkeypatch.setattr(assets, "download", fake_download)
    archive = tmp_path / "downloads" / "archive.zip"
    assets.install_cuda()
    assert calls == [url]
    assert not archive.exists()
    assert (target / "cudnn_ops.dll").read_bytes() == payload
    assert not (target / "cudnn_ops_static.dll").exists()

    assets.install_cuda()
    assert calls == [url]
    assert not archive.exists()

    corrupt = bytearray(payload)
    corrupt[0] ^= 0xFF
    (target / "cudnn_ops.dll").write_bytes(corrupt)
    assets.install_cuda()
    assert calls == [url, url]
    assert (target / "cudnn_ops.dll").read_bytes() == payload

    (target / "cudnn_ops.dll").unlink()
    assets.install_cuda()
    assert calls == [url, url, url]
    assert (target / "cudnn_ops.dll").read_bytes() == payload
    assert not archive.exists()


def test_whisper_files_are_pinned_including_the_model_weights():
    from daemon.catalog import STT_ENGINES

    whisper_assets = STT_ENGINES["whisper"].assets["large-v3-turbo"]
    assert len(whisper_assets) >= 5
    by_remote = {asset.remote: asset for asset in whisper_assets}
    model = by_remote["model.bin"]
    assert (model.size, model.sha256) == (
        1617884929,
        "e76620f83d5f5b69efd3d87e3dc180c1bd21df9fbebacfd4335e5e1efcc018da",
    )
    for asset in whisper_assets:
        assert asset.remote.endswith((".json", ".bin"))
        assert asset.size > 0
        assert len(asset.sha256) == 64 and all(character in "0123456789abcdef" for character in asset.sha256)
    assert whisper_assets[0].repo == "mobiuslabsgmbh/faster-whisper-large-v3-turbo"


def test_hf_file_with_a_wrong_hash_is_refused(monkeypatch, tmp_path):
    import huggingface_hub

    def fake_hf(**kwargs):
        path = tmp_path / kwargs["filename"]
        path.write_bytes(b"payload")
        return str(path)

    monkeypatch.setattr(huggingface_hub, "hf_hub_download", fake_hf)
    with pytest.raises(RuntimeError, match="SHA-256"):
        assets._download_hf_file(
            "repo/whisper", "model.bin", "0" * 40, tmp_path, len(b"payload"), "0" * 64, "whisper", "model.bin"
        )
    assert not (tmp_path / "model.bin").exists()


def test_whisper_checks_every_cached_file_and_downloads_a_damaged_one(monkeypatch, tmp_path):
    import huggingface_hub

    from daemon.catalog import STT_ENGINES, AssetFile, EngineInfo

    body = b"good model"
    config = b"{}"
    base = STT_ENGINES["whisper"]
    repo = base.assets["large-v3-turbo"][0].repo
    revision = base.assets["large-v3-turbo"][0].revision
    fake = EngineInfo(
        id=base.id,
        label=base.label,
        licence=base.licence,
        settings=base.settings,
        assets={
            "large-v3-turbo": (
                AssetFile(
                    repo=repo,
                    revision=revision,
                    remote="model.bin",
                    local="whisper-large-v3-turbo/model.bin",
                    size=len(body),
                    sha256=hashlib.sha256(body).hexdigest(),
                ),
                AssetFile(
                    repo=repo,
                    revision=revision,
                    remote="config.json",
                    local="whisper-large-v3-turbo/config.json",
                    size=len(config),
                    sha256=hashlib.sha256(config).hexdigest(),
                ),
            )
        },
    )
    monkeypatch.setitem(STT_ENGINES, "whisper", fake)
    monkeypatch.setenv("OPENCODE_VOICE_MODELS_DIR", str(tmp_path / "models"))
    dest = tmp_path / "models" / "whisper-large-v3-turbo"
    dest.mkdir(parents=True)
    (dest / "model.bin").write_bytes(b"damaged")
    (dest / "config.json").write_bytes(config)
    calls = []

    def fake_hf(**kwargs):
        calls.append((kwargs["repo_id"], kwargs["filename"], kwargs["revision"]))
        path = Path(kwargs["local_dir"]) / kwargs["filename"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body if kwargs["filename"] == "model.bin" else config)
        return str(path)

    monkeypatch.setattr(huggingface_hub, "hf_hub_download", fake_hf)
    assets.install_whisper()
    assert calls == [(repo, "model.bin", revision)]
    assert (dest / "model.bin").read_bytes() == body
    assets.install_whisper()
    assert len(calls) == 1


def test_interrupted_cuda_extraction_leaves_no_final_dll(monkeypatch, tmp_path):
    import io
    import zipfile

    monkeypatch.setattr(assets, "TEMP_DOWNLOADS", tmp_path / "downloads")
    target = tmp_path / "cuda"
    monkeypatch.setenv("OPENCODE_VOICE_CUDA_DIR", str(target))
    payload = b"DLLDATA" * 32
    url = "https://developer.download.nvidia.com/compute/cuda/test/archive.zip"
    monkeypatch.setattr(assets, "CUDA_FILES", {"test": (url, "a" * 64, ("x64.dll",))})

    def fake_download(dest_url, archive, stage, **kwargs):
        assert dest_url == url
        archive.parent.mkdir(parents=True, exist_ok=True)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as zf:
            zf.writestr("cudart/bin/x64.dll", payload)
        archive.write_bytes(buffer.getvalue())

    monkeypatch.setattr(assets, "download", fake_download)
    real_replace = assets.os.replace

    def interrupted(src, dst):
        raise RuntimeError("interrupted extraction")

    monkeypatch.setattr(assets.os, "replace", interrupted)
    with pytest.raises(RuntimeError, match="interrupted"):
        assets.install_cuda()
    assert not (target / "x64.dll").exists()
    assert not (target / "x64.dll.part").exists()

    monkeypatch.setattr(assets.os, "replace", real_replace)
    assets.install_cuda()
    assert (target / "x64.dll").read_bytes() == payload
    assert not (target / "x64.dll.part").exists()
