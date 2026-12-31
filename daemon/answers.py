"""Spoken replies to permission and form questions. Fails closed."""

from __future__ import annotations

from typing import Any, Iterable

from .text_normalize import normalize_phrase

_NUMBER_WORDS = {
    "1": 0,
    "one": 0,
    "first": 0,
    "un": 0,
    "premier": 0,
    "premiere": 0,
    "2": 1,
    "two": 1,
    "second": 1,
    "deux": 1,
    "deuxieme": 1,
    "seconde": 1,
    "3": 2,
    "three": 2,
    "third": 2,
    "trois": 2,
    "troisieme": 2,
    "4": 3,
    "four": 3,
    "fourth": 3,
    "quatre": 3,
    "quatrieme": 3,
    "5": 4,
    "five": 4,
    "fifth": 4,
    "cinq": 4,
    "cinquieme": 4,
    "6": 5,
    "six": 5,
    "sixth": 5,
    "last": -1,
    "final": -1,
    "dernier": -1,
    "derniere": -1,
}

_STOPWORDS = {
    "a",
    "an",
    "the",
    "to",
    "of",
    "for",
    "and",
    "or",
    "is",
    "it",
    "this",
    "that",
    "option",
    "choose",
    "select",
    "please",
    "i",
    "want",
    "me",
    "with",
    "on",
    "in",
}

YES_WORDS = {
    "yes",
    "yeah",
    "yep",
    "yup",
    "correct",
    "confirm",
    "confirmed",
    "right",
    "ok",
    "okay",
    "sure",
    "do it",
    "go ahead",
    "proceed",
    "affirmative",
    "allow",
    "allowed",
    "approve",
    "approved",
    "accept",
    "accepted",
    "oui",
    "ouais",
    "daccord",
    "accord",
    "confirme",
    "confirmer",
    "autorise",
    "autoriser",
    "approuve",
    "approuver",
    "accepte",
    "accepter",
    "vas y",
    "procede",
    "exact",
    "exacte",
    "bien sur",
    "cest bon",
}
NO_WORDS = {
    "no",
    "nope",
    "nah",
    "cancel",
    "wrong",
    "stop",
    "negative",
    "deny",
    "reject",
    "decline",
    "do not",
    "don't",
    "abort",
    "never",
    "non",
    "annule",
    "annuler",
    "refuse",
    "refuser",
    "rejette",
    "rejeter",
    "arrete",
    "arreter",
    "jamais",
    "ne pas",
    "pas question",
    "aucun",
    "aucune",
}
# Grammatical negators that flip a nearby positive word. Negative words such as
# "no" and "non" stay explicit negative intents, so "non, autoriser" is mixed.
NEGATION_TOKENS = {
    "not",
    "dont",
    "never",
    "cannot",
    "cant",
    "wont",
    "didnt",
    "doesnt",
    "isnt",
    "arent",
    "wasnt",
    "werent",
    "shouldnt",
    "wouldnt",
    "couldnt",
    "ne",
    "n",
    "pas",
    "jamais",
    "aucun",
    "aucune",
    "sans",
    "without",
    "ni",
}


ALWAYS_WORDS = (
    "always",
    "every time",
    "all the time",
    "from now on",
    "toujours",
    "chaque fois",
    "a chaque fois",
    "systematiquement",
    "toutes les fois",
)
AFFIRMATIVE_WORDS = (
    "allow",
    "allowed",
    "approve",
    "approved",
    "accept",
    "accepted",
    "yes",
    "sure",
    "proceed",
    "go ahead",
    "confirm",
    "ok",
    "okay",
    "oui",
    "ouais",
    "autorise",
    "autoriser",
    "approuve",
    "approuver",
    "accepte",
    "accepter",
    "confirme",
    "confirmer",
    "daccord",
    "accord",
    "vas y",
    "procede",
    "exact",
    "exacte",
    "bien sur",
    "do it",
    "once",
    "this time",
    "une fois",
    "cette fois",
)
NEGATIVE_WORDS = (
    "deny",
    "reject",
    "cancel",
    "decline",
    "block",
    "disallow",
    "no",
    "non",
    "refuse",
    "refuser",
    "rejette",
    "rejeter",
    "annule",
    "annuler",
    "bloque",
    "bloquer",
    "interdit",
    "interdire",
    "aucun",
    "aucune",
    "jamais",
    "do not",
    "dont",
    "never",
    "abort",
    "nope",
    "nah",
    "wrong",
    "stop",
    "negative",
    "arrete",
    "arreter",
    "ne pas",
    "pas question",
)
_ORDINAL_PREFIXES = {
    "the",
    "a",
    "an",
    "option",
    "options",
    "number",
    "numero",
    "choice",
    "choix",
    "choose",
    "select",
    "please",
    "i",
    "want",
    "take",
    "pick",
    "je",
    "veux",
    "prends",
    "choisis",
    "le",
    "la",
    "les",
    "ce",
    "cette",
    "s il",
    "vous",
    "plait",
}
_ORDINAL_FILLER = _ORDINAL_PREFIXES | {
    "it",
    "that",
    "this",
    "one",
    "des",
    "de",
    "du",
    "si",
    "te",
    "plait",
    "svp",
}


def _normalized_terms(terms: Iterable[str]) -> list[tuple[str, ...]]:
    result: list[tuple[str, ...]] = []
    seen: set[tuple[str, ...]] = set()
    for raw in terms:
        norm = normalize_phrase(raw)
        if not norm:
            continue
        phrase = tuple(norm.split())
        if phrase not in seen:
            seen.add(phrase)
            result.append(phrase)
    return result


def _occurrences(tokens: list[str], phrase: tuple[str, ...]) -> list[int]:
    width = len(phrase)
    if width == 0 or width > len(tokens):
        return []
    return [index for index in range(len(tokens) - width + 1) if tuple(tokens[index : index + width]) == phrase]


def _classify_intent(
    text: str,
    positive_terms: Iterable[str],
    negative_terms: Iterable[str],
) -> tuple[str, list[tuple[str, ...]], list[tuple[tuple[str, ...], bool]]]:
    """Return the intent, its unnegated phrases, and every positive occurrence.

    A grammatical negator before a positive term turns it negative. An explicit
    negative word plus an unnegated positive word is contradictory and fails
    closed. Callers that approve an action also reject a negated positive mixed
    with an unnegated one, except for an explicit safer correction.
    """
    tokens = normalize_phrase(text).split()
    if not tokens:
        return "none", [], []
    positive_phrases = _normalized_terms(positive_terms)
    occurrences: list[tuple[tuple[str, ...], int]] = []
    positive_positions: set[int] = set()
    for phrase in positive_phrases:
        for start in _occurrences(tokens, phrase):
            occurrences.append((phrase, start))
            positive_positions.update(range(start, start + len(phrase)))
    positive_non_negated: list[tuple[str, ...]] = []
    positive_negated = 0
    classified: list[tuple[tuple[str, ...], bool]] = []
    for phrase, start in occurrences:
        negated = False
        for position in range(start - 1, max(-1, start - 5), -1):
            if position in positive_positions:
                break
            if tokens[position] in NEGATION_TOKENS:
                negated = True
                break
        classified.append((phrase, negated))
        if negated:
            positive_negated += 1
        else:
            positive_non_negated.append(phrase)
    explicit_negative = 0
    for phrase in _normalized_terms(negative_terms):
        explicit_negative += len(_occurrences(tokens, phrase))
    if explicit_negative and positive_non_negated:
        return "mixed", [], classified
    # Spoken French drops "ne": "autorise pas", "confirme pas". A negator that
    # follows a positive term makes the reply unclear, so it fails closed.
    first_positive = min((start for _phrase, start in occurrences), default=None)
    if first_positive is not None and any(token in NEGATION_TOKENS for token in tokens[first_positive + 1 :]):
        return "mixed", [], classified
    if explicit_negative:
        return "negative", [], classified
    if positive_non_negated:
        return "positive", positive_non_negated, classified
    if positive_negated:
        return "negative", [], classified
    return "none", [], classified


# Words that may surround a clear answer without changing its meaning.
_ANSWER_FILLER = {
    "that",
    "is",
    "it",
    "this",
    "i",
    "please",
    "thanks",
    "thank",
    "you",
    "the",
    "of",
    "course",
    "once",
    "one",
    "time",
    "option",
    "je",
    "le",
    "la",
    "ca",
    "cest",
    "sil",
    "te",
    "vous",
    "plait",
    "svp",
    "merci",
    "tres",
    "bien",
    "une",
    "fois",
    "cette",
    "moi",
}
_QUESTION_OPENERS = {
    "is",
    "are",
    "am",
    "was",
    "does",
    "did",
    "can",
    "could",
    "should",
    "would",
    "will",
    "what",
    "why",
    "how",
    "which",
    "who",
    "when",
    "where",
    "est",
    "quoi",
    "que",
    "quest",
    "pourquoi",
    "comment",
    "quel",
    "quelle",
    "quand",
    "qui",
}


_QUESTION_STARTS = {"you", "tu", "vous"}
_DO_AUXILIARIES = {"i", "you", "we", "they"}


def _is_question(text: str) -> bool:
    tokens = normalize_phrase(text).split()
    if "?" in text or not tokens:
        return "?" in text
    if tokens[0] in _QUESTION_OPENERS or tokens[0] in _QUESTION_STARTS:
        return True
    # Speech recognition often leaves the question mark off "Do you allow it".
    return tokens[0] == "do" and len(tokens) > 1 and tokens[1] in _DO_AUXILIARIES


def _is_clear_answer(text: str, *vocabularies: Iterable[str]) -> bool:
    """True when every word is a known answer word or filler and nothing is asked."""
    if _is_question(text):
        return False
    known = set(_ANSWER_FILLER) | NEGATION_TOKENS
    for vocabulary in vocabularies:
        for phrase in _normalized_terms(vocabulary):
            known.update(phrase)
    return all(token in known for token in normalize_phrase(text).split())


def match_confirmation(text: str) -> str | None:
    if not isinstance(text, str):
        return None
    result, _positive, occurrences = _classify_intent(text, YES_WORDS, NO_WORDS)
    if result == "positive":
        if any(negated for _phrase, negated in occurrences):
            return None
        return "yes" if _is_clear_answer(text, YES_WORDS) else None
    if result == "negative":
        return "no"
    return None


def match_option(transcript: str, options: Iterable[Any]) -> dict[str, Any] | None:
    """Match a spoken reply to one unique offered option, or fail closed."""
    if not isinstance(transcript, str):
        return None
    opts = [o for o in options if isinstance(o, dict) and o.get("label")]
    if not opts:
        return None
    norm = normalize_phrase(transcript)
    if not norm:
        return None
    tokens = norm.split()
    is_permission = bool({"once", "always"} & {str(opt.get("value")) for opt in opts})
    if is_permission and _is_question(transcript):
        return None

    def norm_label(opt: dict[str, Any]) -> str:
        return normalize_phrase(str(opt.get("label", "")))

    def aliases(opt: dict[str, Any]) -> list[str]:
        vals: list[str] = []
        if opt.get("value") is not None:
            vals.append(normalize_phrase(str(opt["value"])))
        for alias in opt.get("aliases") or []:
            vals.append(normalize_phrase(str(alias)))
        return [v for v in vals if v]

    # 1. Exact label or alias match. A label outranks a value alias.
    # Duplicate names at the winning level are ambiguous.
    exact_labels = [(index, opt) for index, opt in enumerate(opts) if norm == norm_label(opt)]
    if exact_labels:
        return exact_labels[0][1] if len({index for index, _ in exact_labels}) == 1 else None
    exact_aliases = [(index, opt) for index, opt in enumerate(opts) if norm in aliases(opt)]
    if exact_aliases:
        return exact_aliases[0][1] if len({index for index, _ in exact_aliases}) == 1 else None

    # 2. Ordinal or number, only for short selection phrases.
    if len(tokens) <= 5:
        ordinal_indices: list[int] = []
        for index, token in enumerate(tokens):
            if token not in _NUMBER_WORDS:
                continue
            if token == "one" and index > 0 and tokens[index - 1] in _NUMBER_WORDS:
                continue
            nearby_before = tokens[max(0, index - 2) : index]
            nearby_after = tokens[index + 1 : index + 2]
            marked = (
                index == 0
                or any(item in _ORDINAL_PREFIXES for item in nearby_before)
                or any(item in _ORDINAL_PREFIXES for item in nearby_after)
            )
            if not marked:
                continue
            target = _NUMBER_WORDS[token]
            if target == -1:
                target = len(opts) - 1
            if 0 <= target < len(opts):
                ordinal_indices.append(target)
        if ordinal_indices:
            if len(set(ordinal_indices)) != 1:
                return None
            if all(token in _NUMBER_WORDS or token in _ORDINAL_FILLER for token in tokens):
                return opts[ordinal_indices[0]]
            return None

    def find_unique(*needles: str) -> dict[str, Any] | None:
        wanted = _normalized_terms(needles)
        matches: list[tuple[int, dict[str, Any]]] = []
        for index, opt in enumerate(opts):
            label_tokens = norm_label(opt).split()
            if any(_occurrences(label_tokens, needle) for needle in wanted):
                matches.append((index, opt))
        return matches[0][1] if len(matches) == 1 else None

    allow_prefixes = _normalized_terms(
        (
            "allow",
            "approve",
            "accept",
            "autorise",
            "autoriser",
            "approuve",
            "approuver",
            "accepte",
            "accepter",
        )
    )

    def find_allow_intent() -> dict[str, Any] | None:
        matches: list[tuple[int, dict[str, Any]]] = []
        for index, opt in enumerate(opts):
            names = [norm_label(opt)] + aliases(opt)
            hit = False
            for name in names:
                name_tokens = name.split()
                for phrase in allow_prefixes:
                    if tuple(name_tokens[: len(phrase)]) == phrase:
                        hit = True
                        break
                if hit:
                    break
            if hit:
                matches.append((index, opt))
        return matches[0][1] if len(matches) == 1 else None

    once_words = {("once",), ("this", "time"), ("une", "fois"), ("cette", "fois")}
    allow_intents = {
        ("allow",),
        ("allowed",),
        ("approve",),
        ("approved",),
        ("accept",),
        ("accepted",),
        ("autorise",),
        ("autoriser",),
        ("approuve",),
        ("approuver",),
        ("accepte",),
        ("accepter",),
    }

    # 3. Negation-aware intent for permission and yes/no choices.
    result, positives, occurrences = _classify_intent(
        norm,
        ALWAYS_WORDS + AFFIRMATIVE_WORDS,
        NEGATIVE_WORDS,
    )
    if result == "mixed":
        return None
    if result == "negative":
        return find_unique(
            "deny",
            "reject",
            "cancel",
            "decline",
            "block",
            "disallow",
            "refuse",
            "refuser",
            "rejette",
            "rejeter",
            "annule",
            "annuler",
            "bloque",
            "bloquer",
            "interdit",
            "interdire",
            "non",
            "no",
        )
    if result == "positive":
        labels = [str(opt.get("label", "")) for opt in opts]
        if not _is_clear_answer(transcript, ALWAYS_WORDS, AFFIRMATIVE_WORDS, labels):
            return None
        always_phrases = _normalized_terms(ALWAYS_WORDS)
        always_present = any(phrase in always_phrases for phrase in positives)
        once_present = any(phrase in once_words for phrase in positives)
        # A single utterance cannot choose both one-time and persistent approval.
        if always_present and once_present:
            return None

        def intent_scope(phrases: Iterable[tuple[str, ...]]) -> str | None:
            scopes = {"always" if phrase in always_phrases else "once" for phrase in phrases}
            return next(iter(scopes)) if len(scopes) == 1 else None

        negated = [phrase for phrase, is_negated in occurrences if is_negated]
        if negated:
            # Only a correction from one explicit scope to the other can approve.
            negated_scope = intent_scope(negated)
            positive_scope = intent_scope(positives)
            if negated_scope is None or positive_scope is None or negated_scope == positive_scope:
                return None
        if always_present:
            return find_unique("always", "every", "toujours", "chaque fois", "toutes les fois")
        if once_present:
            return find_unique("once", "this time", "une fois", "cette fois")
        if any(phrase in allow_intents for phrase in positives):
            return find_allow_intent()
        once = find_unique("once", "this time", "une fois", "cette fois")
        if once:
            return once
        return find_unique(
            "allow",
            "approve",
            "accept",
            "yes",
            "autoriser",
            "approuver",
            "accepter",
            "oui",
        )

    # 4. Keyword overlap, unique best only. Negated text never reaches here.
    # A permission is never granted by a shared word such as "une" in "une minute".
    if is_permission or any(token in NEGATION_TOKENS for token in tokens):
        return None
    scored: list[tuple[int, dict[str, Any]]] = []
    for opt in opts:
        label = norm_label(opt)
        words = [w for w in label.split() if w not in _STOPWORDS and len(w) > 1]
        score = sum(1 for w in words if w in set(tokens))
        scored.append((score, opt))
    scored.sort(key=lambda item: item[0], reverse=True)
    if scored and scored[0][0] >= 1:
        if len(scored) == 1 or scored[1][0] < scored[0][0]:
            return scored[0][1]
    return None
