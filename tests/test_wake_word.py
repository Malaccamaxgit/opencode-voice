import pytest

from daemon.wake_word import configured_wake_word, matches_wake_word, split_wake_word


def test_wake_word_auto_follows_primary_voice():
    cfg = {"languages": ["fr", "en"], "phononVoiceFr": "noemie", "phononVoiceEn": "easton", "wakeWord": "auto"}
    assert configured_wake_word(cfg) == "Noémie"
    assert configured_wake_word({**cfg, "phononVoiceFr": "coralie"}) == "Coralie"
    assert configured_wake_word({**cfg, "languages": ["en", "fr"], "phononVoiceEn": "zoey"}) == "Zoey"


def test_wake_word_follows_the_voice_of_the_active_engine(monkeypatch):
    from daemon.catalog import TTS_ENGINES, EngineInfo, SettingSpec, Voice

    fake = EngineInfo(
        id="acme",
        label="Acme",
        licence="MIT",
        settings=(SettingSpec(key="acmeVoiceFr", default="ava"),),
        voices={"fr": (Voice(id="ava", name="Ava", label="Ava", gender="female"),)},
        voice_keys={"fr": "acmeVoiceFr"},
        default_voices={"fr": "ava"},
    )
    monkeypatch.setitem(TTS_ENGINES, "acme", fake)
    cfg = {
        "languages": ["fr"],
        "wakeWord": "auto",
        "ttsEngine": "acme",
        "acmeVoiceFr": "ava",
        "phononVoiceFr": "noemie",
    }
    assert configured_wake_word(cfg) == "Ava"
    assert configured_wake_word({**cfg, "ttsEngine": "phonon"}) == "Noémie"


def test_custom_wake_word_overrides_the_voice_name():
    cfg = {"wakeWord": "  Open   Code  ", "phononVoiceFr": "noemie", "languages": ["fr"]}
    assert configured_wake_word(cfg) == "Open Code"
    assert matches_wake_word("Open code.", "Open Code")
    assert not matches_wake_word("Please open code now.", "Open Code")


def test_wake_word_ignores_case_accents_and_punctuation():
    assert matches_wake_word("Noémie !", "Noemie")
    assert matches_wake_word("NOEMI", "Noémie")
    assert matches_wake_word("Noemie", "Noemi")
    assert matches_wake_word("noemie", "Noémie")
    assert not matches_wake_word("Noémie écoute", "Noémie")
    assert not matches_wake_word("", "Noémie")


def test_phrase_and_command_in_one_utterance_keep_the_whole_command():
    assert split_wake_word("Noémie, lance les tests.", "Noémie") == (True, "lance les tests.")
    assert split_wake_word("Open code, what is the weather?", "Open Code") == (True, "what is the weather?")
    assert split_wake_word("Noémie", "Noémie") == (True, "")
    assert split_wake_word("Bonjour Noémie", "Noémie") == (False, "")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Noémie, ouvre main.py ?", (True, "ouvre main.py ?")),
        ("Noémie !", (True, "")),
        ("Noemi. Lance les tests.", (True, "Lance les tests.")),
        ("Bonjour Noémie", (False, "")),
        ("Noémie: what's 2.5 + 3?", (True, "what's 2.5 + 3?")),
    ],
)
def test_wake_word_keeps_the_command_text_as_spoken(text, expected):
    assert split_wake_word(text, "Noémie") == expected
