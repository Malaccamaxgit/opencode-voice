# Documentation diagrams

The figures in `docs/ARCHITECTURE.md`, `docs/USAGE.md` and `CONTRIBUTING.md` are exported SVG files in this
folder. Their editable sources are in `src/` as self-contained HTML diagrams made with the `diagram-design`
skill and the `blueprint` skin.

| Figure | Document | Source | Export |
|---|---|---|---|
| How opencode-voice fits together | `docs/ARCHITECTURE.md` | `src/architecture-overview.html` | `architecture-overview.svg` |
| STT engine architecture | `docs/ARCHITECTURE.md` | `src/stt-architecture.html` | `stt-architecture.svg` |
| One voice turn | `docs/ARCHITECTURE.md` | `src/voice-turn.html` | `voice-turn.svg` |
| One signed daemon call | `docs/ARCHITECTURE.md` | `src/http-proof.html` | `http-proof.svg` |
| Core states of voice mode | `docs/ARCHITECTURE.md` | `src/core-states.html` | `core-states.svg` |
| The voice loop, from speech to answer | `docs/USAGE.md` | `src/voice-loop.html` | `voice-loop.svg` |
| When does Voice Setup save? | `docs/USAGE.md` | `src/setup-save.html` | `setup-save.svg` |
| Can this request be approved by voice? | `docs/USAGE.md` | `src/permission-approval.html` | `permission-approval.svg` |
| Which check should I run? | `CONTRIBUTING.md` | `src/check-gate.html` | `check-gate.svg` |

To change a figure, edit its source HTML and export it again with the skill's helper:

```powershell
python "$HOME\.config\opencode\skills\diagram-design\scripts\export_svg.py" docs\diagrams\src\<name>.html docs\diagrams\<name>.svg --system-fonts
```

Before exporting, run the skill's `self_check.py` and `verify_geometry.py` on the source. The exported SVGs use
system fonts, so they make no network request when embedded in Markdown. Do not use em dashes or en dashes in
labels.

## Interactive Archify pages

`archify/` holds six interactive pages exported by Archify 3.4.0 from the candidate JSON sources in
`archify/src/`. Each page was finalized with verified source citations and `meta.feedback_links: false`, so
the Archify feedback footer is hidden. The candidate sources pin revision `7d786f6`, the pre-squash commit at
which the citations were verified. The pages are self-contained and are served by the `docs/` site.

| Page | Type | Topic | Source |
|---|---|---|---|
| `archify/architecture.html` | architecture | whole system | `archify/src/architecture.json` |
| `archify/turn.html` | sequence | one voice turn | `archify/src/turn.json` |
| `archify/approval.html` | workflow | voice approval of a permission | `archify/src/approval.json` |
| `archify/states.html` | lifecycle | voice mode states | `archify/src/states.json` |
| `archify/audio-flow.html` | dataflow | audio in, spoken answer out | `archify/src/audio-flow.json` |
| `archify/contracts.html` | class | engine and detector contracts | `archify/src/contracts.json` |
| `archify/voice-turn-narrated.webm` | story video | 100 s narrated tour, 1080p30, with `voice-turn-poster.png` | `archify/src/narrated-choreography.json` |

To change a page, edit its candidate JSON, validate it with `archify validate <type> <candidate.json> --json
--quality showcase --repo-root <clone>`, and finalize it in the Archify helper container with `--repo-root
/src --quality showcase`. The video is rendered with `story video` from the timed choreography and muxed with
`narration.wav` by `ffmpeg`. The helper container and the narration script live in the local archify-lab helper
repository, whose README has the commands. The pages stay `link_mode: local-only` until the repository is public.
When it is, set `meta.repository.url` to the GitHub URL, `meta.repository.revision` to a public commit and
`link_mode` to `web`, then finalize again.
