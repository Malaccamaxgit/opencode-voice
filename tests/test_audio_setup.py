import pytest

from daemon import audio_setup


@pytest.mark.parametrize(
    ("form_factor", "expected"),
    [
        (1, "speakers"),  # Speakers
        (2, "speakers"),  # LineLevel
        (3, "headphones"),  # Headphones
        (5, "headphones"),  # Headset
        (9, "speakers"),  # DigitalAudioDisplayDevice (HDMI or DisplayPort monitor)
        (0, "speakers"),  # RemoteNetworkDevice
        (8, "speakers"),  # SPDIF
        (10, "speakers"),  # UnknownFormFactor
        (None, "speakers"),  # detection failed
    ],
)
def test_form_factors_map_to_headphones_or_safe_speakers(form_factor, expected):
    assert audio_setup.setup_for_form_factor(form_factor) == expected


def test_unknown_form_factors_including_out_of_range_values_use_speakers():
    for value in (-1, 4, 6, 7, 11, 99):
        assert audio_setup.setup_for_form_factor(value) == "speakers", value


def test_explicit_setting_never_reads_the_device(monkeypatch):
    def fail_detection(output_device="default"):
        raise AssertionError("explicit audioSetup must not detect the output device")

    monkeypatch.setattr(audio_setup, "detect_output_setup", fail_detection)
    assert audio_setup.resolve_audio_setup("headphones", "default") == "headphones"
    assert audio_setup.resolve_audio_setup("speakers", "Speakers (Realtek)") == "speakers"


def test_auto_uses_the_configured_output_device(monkeypatch):
    seen = []

    def detect(output_device="default"):
        seen.append(output_device)
        return "headphones" if "Headset" in output_device else "speakers"

    monkeypatch.setattr(audio_setup, "detect_output_setup", detect)
    assert audio_setup.resolve_audio_setup("auto", "Headset Earphone (Poly BT700)") == "headphones"
    assert audio_setup.resolve_audio_setup("auto", "LG HDR WQHD+ (NVIDIA High Definition Audio)") == "speakers"
    assert seen == ["Headset Earphone (Poly BT700)", "LG HDR WQHD+ (NVIDIA High Definition Audio)"]


def test_auto_unknown_or_invalid_setting_detects_and_defaults_to_speakers(monkeypatch):
    monkeypatch.setattr(audio_setup, "detect_output_setup", lambda output_device="default": "speakers")
    assert audio_setup.resolve_audio_setup(None, "default") == "speakers"
    assert audio_setup.resolve_audio_setup("something-else", "default") == "speakers"


def test_detection_failure_or_other_platform_uses_speakers(monkeypatch):
    monkeypatch.setattr(audio_setup.sys, "platform", "linux")
    assert audio_setup.detect_output_setup("default") == "speakers"

    monkeypatch.setattr(audio_setup.sys, "platform", "win32")

    def broken(output_device="default"):
        raise OSError("Core Audio unavailable")

    monkeypatch.setattr(audio_setup, "_windows_render_form_factor", broken)
    assert audio_setup.detect_output_setup("default") == "speakers"
