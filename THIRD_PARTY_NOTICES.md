# Third-Party Notices

opencode-voice is released under the [MIT License](LICENSE). It uses the dependencies and downloads the
model assets listed below. Each keeps its own license. This file lists direct dependencies only. The full
transitive dependency sets are pinned in `uv.lock` and `package-lock.json`.

## Python runtime dependencies

| Package | Version | License |
|---|---|---|
| faster-whisper | 1.2.1 | MIT |
| sounddevice | 0.5.6 | MIT |
| numpy | 1.26 or newer | BSD-3-Clause, with bundled components under 0BSD, MIT, Zlib and CC0-1.0 |
| ptts | 0.10.2 | MIT OR Apache-2.0 |
| onnxruntime | 1.32.0 | MIT |

Phonon-2.5 CPU STT dependency (default engine, installed by the `phonon` extra): `fermion-research` 0.3.46 (Apache-2.0 AND LicenseRef-Fermion-Community-1.1, with its own transitive PyTorch and transformers dependencies).

Whisper is optional: `faster-whisper` 1.2.1 (MIT) is installed by the `whisper` extra only. The default install and the daemon's VAD do not need it.

Development only: pytest (MIT), ruff 0.17.8 (MIT), pytest-cov 7.1.0 (MIT), coverage 7.18.1 (Apache-2.0).

## Engine licences

The catalogue in `daemon/catalog/` is the source of truth for each engine's `licence` field. This table
matches it.

| Engine | Type | Licence |
|---|---|---|
| `phonon` | STT | Apache-2.0 AND LicenseRef-Fermion-Community-1.1; weights CC-BY-4.0 |
| `whisper` | STT | MIT |
| `phonon` | TTS | CC BY-NC 4.0 for the model weights; voices Apache-2.0; ptts runtime MIT OR Apache-2.0 |

## Node.js development dependencies

| Package | Version | License |
|---|---|---|
| @opencode/plugin | 2.6.7 | MIT |
| typescript | 5.9.3 | Apache-2.0 |
| @types/node | 24.10.1 | MIT |

opencode itself is a separate project with its own license. This repository only targets its plugin API.

## Attribution

The Phonon 40m speech models and voices are by [Gradium](https://gradium.ai/). The model pages are
[gradium/phonon-40m-fr](https://huggingface.co/gradium/phonon-40m-fr),
[gradium/phonon-40m-en](https://huggingface.co/gradium/phonon-40m-en) and
[gradium/phonon-40m-multilingual](https://huggingface.co/gradium/phonon-40m-multilingual). The voice files
come from [gradium/phonon-voices](https://huggingface.co/gradium/phonon-voices). The model weights are
licensed CC BY-NC 4.0, which requires attribution and does not allow commercial use.

The default Phonon-2.5 speech recognition model is by Fermion Research
(`FermionResearch/Phonon-2.5`, derived from NVIDIA Parakeet TDT 0.6B v3). Its weights are licensed
CC-BY-4.0 and the Fermion Research software is licensed Apache-2.0 and Fermion Community License 1.1.
Phonon-2.5 is a separate product from Gradium's Phonon 40m text-to-speech model used above.
The decoder boundary in `daemon/stt/phonon_worker.py` is adapted from the Apache-2.0 fermion-research package
and is pinned to version 0.3.46. The adapted file carries a modification notice.
The complete upstream license and notice set from the pinned 0.3.46 wheel is stored in
`licenses/fermion-research-0.3.46/`: Apache-2.0, the Fermion Community License 1.1 for Phonon Nano, the main
NOTICE, and the Neutrino-2 and LLVM OpenMP license and notice files carried by that artifact.

The `tinylid` language identifier and Silero VAD models come from
[dkaraush/tinyasr](https://github.com/dkaraush/tinyasr) at revision `c2e03f26442ab2e4b9e14c3919a85eede2f86d84`,
licensed Apache-2.0. Tinyasr uses Silero VAD (MIT). Exact texts are stored in
`licenses/tinyasr-c2e03f26/LICENSE` and `licenses/silero-vad-LICENSE.txt`.

`daemon/assets/silero_vad_v6.onnx` is the Silero v6 model bundled from faster-whisper 1.2.1, licensed
Apache-2.0 for the faster-whisper package and MIT for the Silero model. The Silero MIT text is stored in
`licenses/silero-vad-LICENSE.txt`.

SHA-256: 4cbf549b8326f60f80f2536d9eefeb450a9abe83365a098031c89719f1be17d2

## Bundled tinylid native library

`daemon/bin/tinyasr.dll` is built from tinyasr revision `c2e03f26442ab2e4b9e14c3919a85eede2f86d84` with the
`cdylib` crate type and `cargo build --release --features c-api`, licensed Apache-2.0. It is the Windows
x64 native library for the default tinylid language identifier. `scripts/install-phonon-stt.ps1` copies and
hash-checks it into the voice models directory for the default Phonon-2.5 STT engine. Rebuilding it explicitly with `-BuildTinyasr`
requires Rust and the MSVC build tools.

SHA-256: cafa85c70431b02bb9eb4e4da84f329e725b3f8a3581ea56d5e2a8e1efa6341b

## Bundled Windows echo-cancellation helper

`daemon/bin/windows-aec-helper.exe` is part of this repository and released under the MIT License. It is
built from `daemon/windows_aec_helper.cs` by `scripts/build_windows_aec_helper.ps1`.

SHA-256: 452109E545FF8FE76D26E06DBD71214FBD726F72A3EB996B8CAF8F26EF9B8A34

## Downloaded models and runtime libraries

These assets are not in this repository. `scripts/download_assets.py` downloads them after you accept
their terms:

| Asset | Source | License |
|---|---|---|
| Phonon 40m FR model (`gradium/phonon-40m-fr`: `model.q8.gguf`, tokenizer and config) | Hugging Face, gated, pinned in `daemon/catalog/tts_phonon.py` | CC BY-NC 4.0. Accept the terms before download. Attribution required. Non-commercial use only. |
| Phonon 40m EN model (`gradium/phonon-40m-en`: `model.q8.gguf`, tokenizer and config) | Hugging Face, gated, pinned in `daemon/catalog/tts_phonon.py` | CC BY-NC 4.0. Accept the terms before download. Attribution required. Non-commercial use only. |
| Phonon 40m multilingual model (`gradium/phonon-40m-multilingual`: `model.q8.gguf`, tokenizer and config) | Hugging Face, gated, pinned in `daemon/catalog/tts_phonon.py` | CC BY-NC 4.0. Accept the terms before download. Attribution required. Non-commercial use only. |
| Phonon voices (`gradium/phonon-voices`) | Hugging Face, pinned in `daemon/catalog/tts_phonon.py` | Apache-2.0 |
| Whisper large-v3-turbo model, converted for faster-whisper | Hugging Face `mobiuslabsgmbh/faster-whisper-large-v3-turbo` (served at `dropbox-dash/faster-whisper-large-v3-turbo`), revision pinned in `daemon/catalog/stt_whisper.py` | MIT |
| CUDA 12 runtime DLLs: cuBLAS, cuDNN, cudART | NVIDIA redistributables, checksums in `scripts/download_assets.py` | NVIDIA license terms that accompany the redistributables |
| Default Phonon-2.5 STT weights (fetched by the pinned `fermion-research` package) | `FermionResearch/Phonon-2.5` | CC-BY-4.0. Attribution required. |
| Default tinylid model and Silero VAD (`tinylid.bin`, `silero_vad.onnx`) | `dkaraush/tinyasr`, pinned in `scripts/download_assets.py` | Apache-2.0 (Silero VAD MIT) |
| Bundled `daemon/bin/tinyasr.dll` for the default tinylid sidecar | Built from `dkaraush/tinyasr` revision `c2e03f26442ab2e4b9e14c3919a85eede2f86d84`, hash in `THIRD_PARTY_NOTICES.md` and `scripts/download_assets.py` | Apache-2.0 |

**Commercial use of Phonon 40m is not allowed.** The Phonon 40m model weights and tokenizer are licensed
CC BY-NC 4.0. This does not allow commercial use and requires attribution. The MIT License of this
repository covers only the code in this repository and does not change those terms. Read the
[full license](https://creativecommons.org/licenses/by-nc/4.0/).

You are responsible for accepting the Phonon 40m terms and the NVIDIA terms before downloading those
assets. The project does not redistribute them.

## Embedded diagram pages

The interactive diagrams under `docs/diagrams/archify/` are exported pages from Archify 3.4.0 (Apache
License 2.0, https://github.com/tt-a1i/archify). Each page embeds the Archify viewer runtime and its license
notices, and fonts under the SIL Open Font License 1.1. The diagram content, its source citations and the
narrated tour were authored for this project.
