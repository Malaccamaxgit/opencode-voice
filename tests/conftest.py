import pytest


def pytest_addoption(parser):
    parser.addoption(
        "--require-whisper",
        action="store_true",
        default=False,
        help="fail instead of skipping when the explicit Whisper gate lacks its local model",
    )


@pytest.fixture(autouse=True)
def isolated_voice_config(tmp_path, monkeypatch):
    """Keep every test away from the owner's live voice configuration and log."""
    monkeypatch.setenv("OPENCODE_VOICE_CONFIG_DIR", str(tmp_path / "voice-config"))
    monkeypatch.setenv("OPENCODE_VOICE_LOG", str(tmp_path / "voice.log"))


@pytest.fixture(autouse=True)
def no_real_windows_aec(monkeypatch):
    """Unit tests never start the Windows communications capture helper."""
    from daemon import windows_aec

    monkeypatch.setattr(windows_aec, "available", lambda: False)
