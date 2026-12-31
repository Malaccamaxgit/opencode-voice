from daemon.navigation import match_exact


def test_exact_match_returns_the_option_for_a_polite_reply():
    options = [
        {"label": "Retour", "value": "back", "aliases": ["retour", "reviens en arrière"]},
        {"label": "Annuler", "value": "cancel", "aliases": ["annule", "annuler"]},
    ]
    assert match_exact("Retour, s'il vous plaît.", options) == options[0]
    assert match_exact("Ok, retour.", options) == options[0]
    assert match_exact("merci annuler thanks", options) == options[1]


def test_exact_match_does_not_guess_or_use_negative_intent():
    options = [{"label": "Annuler", "value": "cancel", "aliases": []}]
    assert match_exact("non", options) is None
    assert match_exact("annuler maintenant", options) is None


def test_exact_match_returns_none_when_several_options_match():
    options = [
        {"label": "Retour", "value": "back", "aliases": []},
        {"label": "Revenir", "value": "again", "aliases": ["retour"]},
    ]
    assert match_exact("retour", options) is None
    assert match_exact("", options) is None
