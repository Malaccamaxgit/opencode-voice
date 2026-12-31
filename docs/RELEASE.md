# Release runbook

1. Start from a clean checkout of the proposed release commit. Never build a release from a dirty tree.
2. Update the version in `daemon/__init__.py`, `pyproject.toml`, `package.json`, `gui/plugin.toml`, and the root package entry in `package-lock.json`.
3. Run `uv lock` and `npm install --package-lock-only` after dependency or version changes.
4. Move the changelog entries under the release version and date. Check `tests/test_version.py`.
5. Confirm every required file is tracked: `daemon/stt/`, `daemon/bin/tinyasr.dll`, both STT installers, STT tests, benchmark and validation scripts, diagrams, and `licenses/`.
6. Confirm native hashes and the third-party notices match the files that will ship.
7. Run `.\scripts\check.ps1`.
8. With explicit owner approval, run the model gates in `CONTRIBUTING.md`, including the Whisper gate when installed. Record any skipped gate.
9. Ask the owner to run the physical-device manual gates in `docs/ARCHITECTURE.md`.
10. Clone the proposed commit into a fresh temporary directory. Run `scripts\install.ps1 -SkipModels`, `npm ci --engine-strict`, and `.\scripts\check.ps1` there. Verify no required file is missing.
11. Create the signed tag and push only after the owner approves. The owner controls commits, tags, GitHub settings, and publication.
12. Recheck the tag, changelog, and package versions. Confirm CI passes on the release commit.
