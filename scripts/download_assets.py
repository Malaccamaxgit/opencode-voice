"""Download local model files and the Windows CUDA 12 runtime DLLs.

Usage:
    .venv/Scripts/python.exe scripts/download_assets.py --all
    ... --cuda | --phonon | --whisper | --phonon-stt

Every archive and model asset is checked against a pinned SHA-256 before use,
and every Hugging Face download is pinned to one revision.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import shutil
import sys
import time
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from daemon.catalog import STT_ENGINES, TTS_ENGINES, AssetFile  # noqa: E402
from daemon.config import models_dir  # noqa: E402
from daemon.cuda import cuda_bin_dir  # noqa: E402

TEMP_DOWNLOADS = Path(os.environ.get("TEMP", r"C:\Windows\Temp")) / "opencode" / "voice-downloads"

# name: (url, sha256 from NVIDIA's redistrib JSON, DLLs to extract, or None for every DLL under bin/)
# libcublas 12.6.4.1 and cudart 12.6.77: redistrib_12.6.3.json. cudnn: redistrib_9.10.2.json.
CUDA_FILES = {
    "cublas": (
        "https://developer.download.nvidia.com/compute/cuda/redist/libcublas/windows-x86_64/"
        "libcublas-windows-x86_64-12.6.4.1-archive.zip",
        "1a87ec80f8c0e5a39badc87010d479930c5b63abd788b3a05bd688a5980a3d07",
        ("cublas64_12.dll", "cublasLt64_12.dll"),
    ),
    "cudart": (
        "https://developer.download.nvidia.com/compute/cuda/redist/cuda_cudart/windows-x86_64/"
        "cuda_cudart-windows-x86_64-12.6.77-archive.zip",
        "7a313bc0c93b1a50bb03aa9783a199ae70c3b66e2d8084da65e8254a8577b925",
        ("cudart64_12.dll",),
    ),
    "cudnn": (
        "https://developer.download.nvidia.com/compute/cudnn/redist/cudnn/windows-x86_64/"
        "cudnn-windows-x86_64-9.10.2.21_cuda12-archive.zip",
        "c1a4567d822ebda7373fa1f19255dff4942302de741f830160b6c7d1fb31af23",
        None,  # every *.dll under bin/ (or anywhere) is extracted
    ),
}

# Phonon-2.5 CPU STT companion assets. The model files are pinned to a tinyasr commit.
TINYASR_REVISION = "c2e03f26442ab2e4b9e14c3919a85eede2f86d84"
PHONON_STT_ASSET_DIR = "phonon-stt"
REPO_ROOT = Path(__file__).resolve().parents[1]
BUNDLED_TINYASR_DLL = REPO_ROOT / "daemon" / "bin" / "tinyasr.dll"
TINYASR_DLL_SIZE = 1180672
TINYASR_DLL_SHA256 = "cafa85c70431b02bb9eb4e4da84f329e725b3f8a3581ea56d5e2a8e1efa6341b"
# name: (remote .gz filename, gz size, gz sha256, unpacked size, unpacked sha256)
PHONON_STT_FILES = {
    "tinylid.bin": (
        "tinylid.bin.gz",
        3878012,
        "3c5a84e8ef21c8245f07a9fe1f3ea2c0bf1366b2a2db7ecc26668d491ecf8e79",
        4443098,
        "fd4535843d26625a3267b5ca269e145007c62188da718672930bb409653e64bc",
    ),
    "silero_vad.onnx": (
        "silero_vad.onnx.gz",
        1936861,
        "4f4fd094f7d05a852d037c5c190c91fd2c0b87047f4f788da63ad7322e7fbc13",
        2204103,
        "f6f4407b41e05e277e7f5cfd9b9ae957b1dfe763c6076a934734c0b448e09b31",
    ),
}


def log(stage: str, message: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {stage}: {message}", flush=True)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _verify(path: Path, expected_size: int | None, expected_sha256: str | None, label: str) -> None:
    size = path.stat().st_size
    if expected_size is not None and size != expected_size:
        raise RuntimeError(f"{label} has wrong size {size}, expected {expected_size}")
    if expected_sha256 and _sha256(path) != expected_sha256:
        raise RuntimeError(f"{label} failed SHA-256 verification. Delete it and rerun the installer.")


def download(
    url: str,
    dest: Path,
    stage: str,
    expected_size: int | None = None,
    expected_sha256: str | None = None,
) -> None:
    if dest.exists() and dest.stat().st_size > 0:
        _verify(dest, expected_size, expected_sha256, dest.name)
        log(stage, f"cached {dest.name} ({dest.stat().st_size} bytes)")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    log(stage, f"GET {url}")
    started = time.time()
    last_report = 0.0
    with urllib.request.urlopen(url, timeout=120) as resp, open(tmp, "wb") as handle:
        header = resp.headers.get("Content-Length")
        total = int(header) if header else 0
        done = 0
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            handle.write(chunk)
            done += len(chunk)
            now = time.time()
            if now - last_report >= 10 or (total and done == total):
                last_report = now
                pct = f"{done * 100 / total:.1f}%" if total else "?"
                log(stage, f"{dest.name}: {done // (1024 * 1024)} MiB / {total // (1024 * 1024)} MiB ({pct})")
    size = tmp.stat().st_size
    if total and size != total:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"{dest.name} download is incomplete: {size} of {total} bytes")
    if expected_size is not None and size != expected_size:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"{dest.name} downloaded with wrong size {size}, expected {expected_size}")
    if expected_sha256 and _sha256(tmp) != expected_sha256:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"{dest.name} failed SHA-256 verification")
    os.replace(tmp, dest)
    log(stage, f"downloaded {dest.name} in {time.time() - started:.1f}s")


CUDA_MANIFEST_NAME = ".cuda-extracted.json"


def _load_cuda_manifest(target: Path) -> dict[str, dict[str, dict[str, Any]]]:
    """DLL sizes and SHA-256 values extracted per archive SHA-256. Legacy size-only entries are ignored."""
    try:
        data = json.loads((target / CUDA_MANIFEST_NAME).read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}
    manifest: dict[str, dict[str, dict[str, Any]]] = {}
    for sha256, entry in data.items():
        if not isinstance(sha256, str) or not isinstance(entry, dict):
            continue
        verified: dict[str, dict[str, Any]] = {}
        for dll, record in entry.items():
            if not isinstance(dll, str) or not isinstance(record, dict):
                continue
            size = record.get("size")
            digest = record.get("sha256")
            if (
                isinstance(size, int)
                and not isinstance(size, bool)
                and size >= 0
                and isinstance(digest, str)
                and len(digest) == 64
            ):
                verified[dll] = {"size": size, "sha256": digest}
        if verified:
            manifest[sha256] = verified
    return manifest


def _save_cuda_manifest(target: Path, manifest: dict[str, dict[str, dict[str, Any]]]) -> None:
    path = target / CUDA_MANIFEST_NAME
    part = path.with_name(path.name + ".tmp")
    try:
        part.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(part, path)
    except BaseException:
        part.unlink(missing_ok=True)
        raise


def install_cuda() -> None:
    target = cuda_bin_dir()
    target.mkdir(parents=True, exist_ok=True)
    manifest = _load_cuda_manifest(target)
    log("cuda", f"extracting Windows CUDA 12 DLLs into {target}")
    for name, (url, sha256, wanted) in CUDA_FILES.items():
        recorded = manifest.get(sha256, {})
        expected = list(wanted) if wanted else list(recorded)
        if (
            recorded
            and expected
            and all(
                isinstance(recorded.get(dll), dict)
                and (target / dll).is_file()
                and (target / dll).stat().st_size == recorded[dll].get("size")
                and _sha256(target / dll) == recorded[dll].get("sha256")
                for dll in expected
            )
        ):
            log("cuda", f"{name} already extracted")
            continue
        archive = TEMP_DOWNLOADS / url.rsplit("/", 1)[-1]
        download(url, archive, "cuda", expected_sha256=sha256)
        count = 0
        extracted: dict[str, int] = {}
        with zipfile.ZipFile(archive) as zf:
            for member in zf.infolist():
                base = os.path.basename(member.filename)
                if not base.lower().endswith(".dll"):
                    continue
                if wanted is not None and base not in wanted:
                    continue
                if "/lib/" in member.filename.replace("\\", "/") and wanted is None:
                    continue
                if wanted is None and "/bin/" not in member.filename.replace("\\", "/"):
                    continue
                out = target / base
                # Extract under a temporary name so an interrupted run never leaves a partial DLL
                # that the next run would accept because it exists.
                part = out.with_name(out.name + ".part")
                try:
                    with zf.open(member) as src, open(part, "wb") as dst:
                        while True:
                            chunk = src.read(1024 * 1024)
                            if not chunk:
                                break
                            dst.write(chunk)
                    if part.stat().st_size != member.file_size:
                        raise RuntimeError(f"{base} was extracted with the wrong size")
                    os.replace(part, out)
                except BaseException:
                    part.unlink(missing_ok=True)
                    raise
                extracted[base] = {"size": member.file_size, "sha256": _sha256(out)}
                count += 1
        if not extracted:
            raise RuntimeError(f"{name}: {archive.name} held no matching DLLs")
        manifest[sha256] = extracted
        _save_cuda_manifest(target, manifest)
        # Remove only the archive file this run downloaded and verified.
        try:
            archive.unlink(missing_ok=True)
        except OSError as exc:
            log("cuda", f"WARN could not remove {archive}: {exc}")
        log("cuda", f"{name}: extracted {count} DLL(s)")
    missing = [f for name, (_, _, wanted) in CUDA_FILES.items() if wanted for f in wanted if not (target / f).exists()]
    if missing:
        raise RuntimeError(f"CUDA extraction incomplete, missing: {missing}")
    log("cuda", f"ready at {target}")


def _cached_file_ok(out: Path, expected_size: int, expected_sha256: str, label: str, stage: str) -> bool:
    if not out.exists():
        return False
    try:
        _verify(out, expected_size, expected_sha256, label)
    except RuntimeError as exc:
        log(stage, f"WARN {exc} Downloading it again.")
        out.unlink(missing_ok=True)
        return False
    log(stage, f"cached {label} ({expected_size} bytes)")
    return True


def _download_hf_file(
    repo_id: str,
    filename: str,
    revision: str,
    dest: Path,
    expected_size: int,
    expected_sha256: str,
    stage: str,
    label: str,
) -> None:
    from huggingface_hub import hf_hub_download

    started = time.time()
    try:
        path = Path(
            hf_hub_download(
                repo_id=repo_id,
                filename=filename,
                revision=revision,
                local_dir=str(dest),
            )
        )
    except Exception as exc:
        raise RuntimeError(
            f"cannot download {repo_id}/{filename}: {exc}. "
            f"Accept the terms for {repo_id} on Hugging Face and run `hf auth login`."
        ) from exc
    try:
        _verify(path, expected_size, expected_sha256, label)
    except RuntimeError:
        path.unlink(missing_ok=True)
        raise
    log(stage, f"downloaded {label} ({expected_size} bytes) in {time.time() - started:.1f}s")


def _asset_local_dir(asset: AssetFile) -> Path:
    if not asset.remote or not asset.local.endswith(asset.remote):
        raise ValueError(f"asset local path {asset.local!r} must end with remote {asset.remote!r}")
    local_dir = asset.local[: -len(asset.remote)].rstrip("/")
    return models_dir() / local_dir


def _install_assets(assets: tuple[AssetFile, ...] | list[AssetFile], stage: str) -> None:
    for asset in assets:
        out = models_dir() / asset.local
        if _cached_file_ok(out, asset.size, asset.sha256, asset.local, stage):
            continue
        dest = _asset_local_dir(asset)
        dest.mkdir(parents=True, exist_ok=True)
        _download_hf_file(
            asset.repo,
            asset.remote,
            asset.revision,
            dest,
            asset.size,
            asset.sha256,
            stage,
            asset.local,
        )


def install_phonon(languages: str = "both", phonon_model: str = "both") -> None:
    """Install Phonon models and voices for the chosen languages and model set.

    languages: both (default), fr or en. phonon_model: both (default, per-language models plus
    multilingual), dedicated (per-language models only) or multilingual (multilingual model only).
    Voices are installed only for the chosen languages, which must match the config languages.
    """
    if languages not in ("both", "fr", "en"):
        raise ValueError(f"unknown languages choice: {languages}")
    if phonon_model not in ("both", "dedicated", "multilingual"):
        raise ValueError(f"unknown phonon model choice: {phonon_model}")
    language_list = ["fr", "en"] if languages == "both" else [languages]
    if phonon_model == "dedicated":
        model_keys = list(language_list)
    elif phonon_model == "multilingual":
        model_keys = ["multilingual"]
    else:
        model_keys = list(language_list) + ["multilingual"]
    stage = "phonon"
    info = TTS_ENGINES["phonon"]
    log(
        stage,
        f"downloading gated Phonon 40m models from Hugging Face (requires accepted terms and hf auth login) "
        f"languages={','.join(language_list)} models={','.join(model_keys)}",
    )
    for model in model_keys:
        assets = info.assets.get(model)
        if not assets:
            raise RuntimeError(f"missing pinned assets for Phonon model {model}")
        _install_assets(assets, stage)
        log(stage, f"model phonon-{model} ready in {models_dir() / f'phonon-{model}'}")
    voices: list[AssetFile] = []
    for language in language_list:
        for voice in info.voices.get(language, ()):
            asset = voice.asset
            if asset is None:
                raise RuntimeError(f"missing pinned asset for Phonon voice {voice.id} ({language})")
            voices.append(asset)
    _install_assets(voices, stage)
    log(stage, f"requested Phonon models and voices ready in {models_dir()}")


def install_whisper() -> None:
    stage = "whisper"
    assets = STT_ENGINES["whisper"].assets.get("large-v3-turbo")
    if not assets:
        raise RuntimeError("missing pinned assets for Whisper large-v3-turbo")
    started = time.time()
    revision = assets[0].revision
    dest = models_dir() / "whisper-large-v3-turbo"
    log(stage, f"downloading faster-whisper large-v3-turbo revision {revision[:12]} from Hugging Face")
    _install_assets(assets, stage)
    log(stage, f"ready at {dest} in {time.time() - started:.1f}s")


def install_phonon_model() -> None:
    """Fetch the pinned Phonon-2.5 profile into Fermion's cache through its pinned package."""
    stage = "phonon-stt-model"
    try:
        import fermion
    except ImportError as exc:
        raise RuntimeError(
            "fermion-research is not installed. Run `uv sync --locked --extra dev --extra phonon` and retry."
        ) from exc
    try:
        fermion.load_speech("phonon-2.5", quiet=True)
    except Exception as exc:
        raise RuntimeError(
            f"Phonon-2.5 model fetch failed: {exc}. Check network access and retry "
            "`.venv\\Scripts\\python.exe scripts\\download_assets.py --phonon-stt`."
        ) from exc
    log(stage, "Phonon-2.5 model is available in the local cache")


def install_phonon_stt(include_model: bool = False, keep_rebuilt: bool = False) -> None:
    """Install tinylid, Silero, and the bundled tinyasr DLL. Include the model for CLI installs."""
    stage = "phonon-stt"
    target = models_dir() / PHONON_STT_ASSET_DIR
    target.mkdir(parents=True, exist_ok=True)
    log(stage, f"downloading pinned tinylid assets from tinyasr {TINYASR_REVISION[:12]}")
    for name, (remote, gz_size, gz_sha, raw_size, raw_sha) in PHONON_STT_FILES.items():
        out = target / name
        if _cached_file_ok(out, raw_size, raw_sha, name, stage):
            continue
        archive = target / remote
        url = f"https://raw.githubusercontent.com/dkaraush/tinyasr/{TINYASR_REVISION}/models/{remote}"
        download(url, archive, stage, gz_size, gz_sha)
        data = gzip.decompress(archive.read_bytes())
        if len(data) != raw_size or hashlib.sha256(data).hexdigest() != raw_sha:
            archive.unlink(missing_ok=True)
            raise RuntimeError(f"{name} failed SHA-256 verification after unpacking")
        part = out.with_name(out.name + ".tmp")
        part.write_bytes(data)
        os.replace(part, out)
        archive.unlink(missing_ok=True)
        log(stage, f"ready {out}")
    dll = target / ("tinyasr.dll" if os.name == "nt" else "libtinyasr.so")
    if os.name == "nt" and BUNDLED_TINYASR_DLL.is_file() and not keep_rebuilt:
        data = BUNDLED_TINYASR_DLL.read_bytes()
        if len(data) != TINYASR_DLL_SIZE or hashlib.sha256(data).hexdigest() != TINYASR_DLL_SHA256:
            raise RuntimeError(f"bundled {BUNDLED_TINYASR_DLL.name} failed its pinned size or SHA-256 check")
        if not dll.is_file() or dll.stat().st_size != TINYASR_DLL_SIZE or _sha256(dll) != TINYASR_DLL_SHA256:
            part = dll.with_name(dll.name + ".tmp")
            part.write_bytes(data)
            os.replace(part, dll)
            log(stage, f"installed bundled tinyasr.dll built from revision {TINYASR_REVISION[:12]}")
        else:
            log(stage, "cached tinyasr.dll matches its pinned size and SHA-256")
    if not dll.is_file():
        log(
            stage,
            f"native DLL missing at {dll}. Build it explicitly with scripts/install-phonon-stt.ps1 -BuildTinyasr "
            f"(needs Rust and Visual Studio build tools; tinyasr revision {TINYASR_REVISION[:12]}).",
        )
        raise RuntimeError("tinyasr native library is missing")
    if include_model:
        install_phonon_model()


def nvidia_smi_available() -> bool:
    return shutil.which("nvidia-smi") is not None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--cuda", action="store_true")
    parser.add_argument("--phonon", action="store_true")
    parser.add_argument("--whisper", action="store_true")
    parser.add_argument(
        "--phonon-stt", action="store_true", help="Phonon-2.5 CPU STT model, tinylid, and tinyasr assets"
    )
    parser.add_argument(
        "--keep-rebuilt-tinyasr",
        action="store_true",
        help="keep a native tinyasr DLL just built explicitly with install-phonon-stt.ps1 -BuildTinyasr",
    )
    parser.add_argument("--skip-cuda", action="store_true", help="skip the CUDA 12 runtime DLLs")
    parser.add_argument(
        "--languages",
        choices=("both", "fr", "en"),
        default="both",
        help="spoken languages to install: both (default), fr or en",
    )
    parser.add_argument(
        "--phonon-model",
        choices=("both", "dedicated", "multilingual"),
        default="both",
        help="Phonon model set: both (default), dedicated (per language) or multilingual",
    )
    args = parser.parse_args(argv)
    if not any([args.all, args.cuda, args.phonon, args.whisper, args.phonon_stt]):
        args.all = True
    log("start", f"models_dir={models_dir()} cuda_bin={cuda_bin_dir()}")
    cuda_wanted = args.all or args.cuda
    if cuda_wanted and args.skip_cuda:
        log("cuda", "skipping CUDA 12 runtime DLLs (-SkipCuda / --skip-cuda)")
        cuda_wanted = False
    elif cuda_wanted and not nvidia_smi_available():
        log("cuda", "skipping CUDA 12 runtime: nvidia-smi was not found, so speech recognition uses CPU")
        cuda_wanted = False
    failed: list[str] = []
    steps: list[tuple[str, str, bool, Any]] = [
        ("cuda", "--cuda", cuda_wanted, install_cuda),
        ("phonon", "--phonon", args.all or args.phonon, lambda: install_phonon(args.languages, args.phonon_model)),
        ("whisper", "--whisper", args.all or args.whisper, install_whisper),
        (
            "phonon-stt",
            "--phonon-stt",
            args.all or args.phonon_stt,
            lambda: install_phonon_stt(include_model=True, keep_rebuilt=args.keep_rebuilt_tinyasr),
        ),
    ]
    for name, flag, wanted, action in steps:
        if not wanted:
            continue
        try:
            action()
        except Exception as exc:
            failed.append(flag)
            log(name, f"FAILED: {exc}")
    if failed:
        # Continue the other downloads first, then report every gap in one line.
        log(
            "failed",
            f"missing assets: {', '.join(failed)}. Retry with: "
            f".venv\\Scripts\\python.exe scripts\\download_assets.py {' '.join(failed)}",
        )
        return 1
    log("done", "all requested assets are ready")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
