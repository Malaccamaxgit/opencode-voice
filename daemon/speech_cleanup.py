"""Markdown answer to speakable prose, and speech language choice."""

from __future__ import annotations

import re
from typing import Iterable

from .catalog import SUPPORTED_LANGUAGES
from .text_normalize import WHITESPACE_RE, language_code, normalize_phrase

IMAGE_RE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
LINK_RE = re.compile(r"\[([^\]]+)\]\([^()]*(?:\([^()]*\)[^()]*)*\)")
URL_RE = re.compile(r"(?<!`)\b(?:https?|ftp)://[^\s<>()`]+", re.IGNORECASE)
BARE_URL_RE = re.compile(
    r"\b(?:www\.[^\s<>()]+|(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}/[^\s<>()]*)",
    re.IGNORECASE,
)
EMAIL_RE = re.compile(
    r"(?<![\w.!#$%&'*+/=?^`{|}~-])[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@"
    r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+"
)
HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+", re.MULTILINE)
BLOCKQUOTE_RE = re.compile(r"^\s{0,3}>\s?", re.MULTILINE)
BULLET_RE = re.compile(r"^[ \t]*[-*+]\s+", re.MULTILINE)
ORDERED_RE = re.compile(r"^[ \t]*\d+[.)]\s+", re.MULTILINE)
RULE_RE = re.compile(r"^\s{0,3}(?:[-*_]\s*){3,}$", re.MULTILINE)
BOLD_RE = re.compile(r"(\*\*|__)(.+?)\1", re.DOTALL)
STRIKE_RE = re.compile(r"~~(.+?)~~", re.DOTALL)
INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")
SPEAKABLE_CODE_MAX = 40
# Inline code that names a file or a path is read out, even when it is long, has spaces, or starts
# with a Windows drive. Short inline code snippets are spoken with their symbols named. Long code
# snippets and code blocks stay a cue.
FILENAME_CHARS_RE = re.compile(r"[\w@./\\+\-()\[\]#&%,'~ ]+")
FILENAME_DRIVE_RE = re.compile(r"^[A-Za-z]:[\\/]")
FILENAME_EXT_RE = re.compile(r"\.[A-Za-z0-9]{1,12}$")
SPEAKABLE_FILENAME_MAX = 200
LIST_ITEM_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
# Comments are removed by _strip_html_comments first. A regex comment alternative is quadratic when
# many "<!--" markers have no closing "-->".
HTML_TAG_RE = re.compile(r"</?[A-Za-z][^<>]*>")
TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$")
SPACE_BEFORE_PUNCT_RE = re.compile(r"\s+([,.!?;:])(?=\s|$)")
PAREN_PAIR_RE = re.compile(r"\(([^()]*)\)")
CODE_SYMBOL_WORDS = {
    "fr": {
        "(": "parenthèse ouvrante",
        ")": "parenthèse fermante",
        "[": "crochet ouvrant",
        "]": "crochet fermant",
        "{": "accolade ouvrante",
        "}": "accolade fermée",
        "=": "égal",
        "+": "plus",
        "-": "trait d'union",
        "*": "étoile",
        "/": "barre oblique",
        "\\": "barre oblique inversée",
        "|": "pipe",
        "&": "et commercial",
        "%": "pour cent",
        "!": "point d'exclamation",
        "?": "point d'interrogation",
        ":": "deux-points",
        ";": "point-virgule",
        ",": "virgule",
        ".": "point",
        '"': "guillemet",
        "'": "apostrophe",
        "#": "dièse",
        "@": "arobase",
        "$": "dollar",
        "^": "accent circonflexe",
        "~": "tilde",
        "<": "inférieur à",
        ">": "supérieur à",
        "_": " ",
    },
    "en": {
        "(": "open parenthesis",
        ")": "close parenthesis",
        "[": "open bracket",
        "]": "close bracket",
        "{": "open brace",
        "}": "close brace",
        "=": "equals",
        "+": "plus",
        "-": "dash",
        "*": "star",
        "/": "slash",
        "\\": "backslash",
        "|": "pipe",
        "&": "ampersand",
        "%": "percent",
        "!": "exclamation",
        "?": "question mark",
        ":": "colon",
        ";": "semicolon",
        ",": "comma",
        ".": "dot",
        '"': "quote",
        "'": "apostrophe",
        "#": "hash",
        "@": "at sign",
        "$": "dollar",
        "^": "caret",
        "~": "tilde",
        "<": "less than",
        ">": "greater than",
        "_": " ",
    },
}
SHORT_CODE_PHRASE = {"fr": "un court extrait de code", "en": "a short code snippet"}
EMPTY_LIST_PHRASE = {"fr": "une liste vide", "en": "an empty list"}
CODE_CALL_RE = re.compile(r"^([A-Za-z_][\w.]*)\(([^()]*)\)$")
CODE_STRING_RE = re.compile(r"""^(?:"([^"\\]*)"|'([^'\\]*)')$""")
CODE_LITERAL_RE = re.compile(r"""(?:"[^"\\]*"|'[^'\\]*'|-?\d+(?:\.\d+)?|[A-Za-z_][\w.]*)""")
CODE_HEAVY_RE = re.compile(r"[{};]|=>|->")
CODE_OPERATOR_WORDS = {
    "fr": {
        "||": "ou",
        "&&": "et",
        "=>": "flèche",
        "->": "flèche",
        "==": "égal égal",
        "!=": "différent de",
        "<=": "inférieur ou égal",
        ">=": "supérieur ou égal",
        "::": "deux-points deux-points",
    },
    "en": {
        "||": "or",
        "&&": "and",
        "=>": "arrow",
        "->": "arrow",
        "==": "equals equals",
        "!=": "not equals",
        "<=": "less than or equal",
        ">=": "greater than or equal",
        "::": "double colon",
    },
}
CODE_TOKEN = "\ue000CODE\ue001"
TABLE_TOKEN = "\ue000TABLE\ue001"
LINK_TOKEN = "\ue000LINK\ue001"
TOKEN_RE = re.compile(r"\ue000(?:CODE|TABLE|LINK)\ue001")
FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
INDENTED_CODE_RE = re.compile(r"^(?: {4}|\t)\S")
SPEECH_CUES = {
    "fr": {
        "code": "Code à l'écran.",
        "table": "Tableau à l'écran.",
        "link": "Lien à l'écran.",
        "rest": "Le reste est à l'écran.",
        "screen": "La réponse est à l'écran.",
    },
    "en": {
        "code": "Code on screen.",
        "table": "Table on screen.",
        "link": "Link on screen.",
        "rest": "The rest is on screen.",
        "screen": "The answer is on screen.",
    },
}

# Heuristic markers for speech synthesis language choice. French is preferred on tie.
FRENCH_CHARS = set("àâäçéèêëîïôöùûüÿœæ")
FRENCH_MARKERS = {
    "le",
    "la",
    "les",
    "des",
    "une",
    "un",
    "est",
    "sont",
    "pour",
    "avec",
    "dans",
    "pas",
    "vous",
    "nous",
    "je",
    "tu",
    "il",
    "elle",
    "on",
    "ce",
    "cette",
    "ces",
    "sur",
    "au",
    "aux",
    "du",
    "et",
    "ou",
    "mais",
    "donc",
    "qui",
    "que",
    "quoi",
    "dont",
    "quand",
    "comment",
    "pourquoi",
    "plus",
    "moins",
    "tres",
    "bien",
    "fait",
    "faire",
    "peut",
    "pouvez",
    "veux",
    "voulez",
    "faut",
    "voici",
    "voila",
    "merci",
    "oui",
    "non",
    "reponse",
    "question",
    "erreur",
    "fichier",
    "dossier",
    "chemin",
    "voix",
    "francais",
    "anglais",
    "bonjour",
    "salut",
    "daccord",
    "accord",
    "alors",
    "aussi",
    "encore",
    "deja",
    "maintenant",
    "ensuite",
    "apres",
    "avant",
    "sans",
    "sous",
    "entre",
    "vers",
    "chez",
    "tout",
    "tous",
    "toute",
    "toutes",
    "autre",
    "autres",
    "meme",
    "sera",
    "seront",
    "etre",
    "avoir",
    "ai",
    "as",
    "avons",
    "avez",
    "ont",
    "suis",
    "es",
    "sommes",
    "etes",
    "ete",
    "vais",
    "allez",
    "doit",
    "devez",
    "dois",
    "puis",
    "ca",
    "cela",
    "ceci",
    "celui",
    "celle",
    "ceux",
    "celles",
    "leur",
    "leurs",
    "mon",
    "ma",
    "mes",
    "ton",
    "ta",
    "tes",
    "son",
    "sa",
    "ses",
    "notre",
    "nos",
    "votre",
    "vos",
}
ENGLISH_MARKERS = {
    "the",
    "and",
    "is",
    "are",
    "you",
    "to",
    "of",
    "in",
    "that",
    "it",
    "for",
    "with",
    "this",
    "on",
    "be",
    "have",
    "do",
    "not",
    "i",
    "we",
    "they",
    "here",
    "yes",
    "no",
    "will",
    "can",
    "should",
    "would",
    "what",
    "how",
    "why",
    "when",
    "where",
    "from",
    "by",
    "at",
    "as",
    "an",
    "or",
    "but",
    "so",
    "if",
    "then",
    "there",
    "their",
    "your",
    "my",
    "our",
    "please",
    "thanks",
    "thank",
    "answer",
    "done",
    "failed",
    "error",
    "errors",
    "summary",
    "result",
    "results",
    "quick",
    "brown",
    "fox",
    "jumps",
    "over",
    "lazy",
    "dog",
    "ready",
    "online",
    "listen",
    "listening",
    "thinking",
    "speaking",
    "permission",
    "requested",
    "options",
    "option",
    "allow",
    "always",
    "deny",
    "selected",
    "say",
    "confirm",
    "cancel",
    "screen",
    "message",
    "sentence",
    "passed",
}


def detect_text_language(
    text: str,
    languages: Iterable[str] | None = None,
    hint: str | None = None,
) -> tuple[str, float]:
    """Pick French or English for speech. French wins ties and unknown text.

    Returns (language, confidence). Confidence is the score margin over the
    total marker score, in 0..1.
    """
    langs: list[str] = []
    for item in languages or SUPPORTED_LANGUAGES:
        code = language_code(item)
        if code and code not in langs:
            langs.append(code)
    if not langs:
        langs = list(SUPPORTED_LANGUAGES)
    hint_code = language_code(hint)
    if hint_code not in langs:
        hint_code = ""
    if len(langs) == 1:
        return langs[0], 1.0
    low = (text or "").lower()
    accent_count = sum(1 for ch in low if ch in FRENCH_CHARS)
    words = re.findall(r"[a-zàâäçéèêëîïôöùûüÿœæ']+", low)
    fr_score = float(accent_count) * 3.0
    en_score = 0.0
    for word in words:
        norm = normalize_phrase(word)
        if norm in FRENCH_MARKERS:
            fr_score += 1.0
        if norm in ENGLISH_MARKERS:
            en_score += 1.0
    total = fr_score + en_score
    if total <= 0:
        return (hint_code or langs[0]), 0.0
    confidence = abs(fr_score - en_score) / total
    if confidence < 0.15 and hint_code:
        return hint_code, confidence
    if fr_score > en_score:
        return ("fr" if "fr" in langs else (hint_code or langs[0])), confidence
    if en_score > fr_score:
        return ("en" if "en" in langs else (hint_code or langs[0])), confidence
    return (hint_code or langs[0]), confidence


def choose_speech_language(
    text: str,
    languages: Iterable[str] | None = None,
    hint: str | None = None,
) -> str:
    return detect_text_language(text, languages, hint)[0]


def _table_row(line: str) -> bool:
    stripped = line.strip()
    if TABLE_SEP_RE.match(stripped):
        return True
    return len(stripped) > 1 and stripped.startswith("|") and stripped.endswith("|")


def _strip_tables(text: str) -> str:
    out: list[str] = []
    in_table = False
    for line in text.splitlines():
        if _table_row(line):
            if not in_table:
                out.append(TABLE_TOKEN)
                in_table = True
            continue
        in_table = False
        out.append(line)
    return "\n".join(out)


def _strip_code_blocks(text: str) -> str:
    """Replace fenced, unclosed-fence, and indented code blocks with one token each."""
    out: list[str] = []
    fence: tuple[str, int] | None = None
    in_indented = False
    in_list = False
    previous_blank = True
    for line in text.splitlines():
        stripped = line.strip()
        if fence is not None:
            char, width = fence
            closing = re.match(rf"^ {{0,3}}{re.escape(char)}{{{width},}}[ \t]*$", line)
            if closing:
                fence = None
            continue
        match = FENCE_RE.match(line)
        if match:
            marker = match.group(1)
            fence = (marker[0], len(marker))
            in_indented = False
            out.append(CODE_TOKEN)
            continue
        if LIST_ITEM_RE.match(line):
            in_list = True
        elif stripped and not line[0].isspace():
            in_list = False
        # Indented text is code only after a blank line and outside a list.
        if INDENTED_CODE_RE.match(line) and not in_list and (in_indented or previous_blank):
            if not in_indented:
                out.append(CODE_TOKEN)
                in_indented = True
            continue
        if in_indented and stripped:
            in_indented = False
        if not stripped and in_indented:
            continue
        previous_blank = not stripped
        out.append(line)
    return "\n".join(out)


def _is_speakable_filename(code: str) -> bool:
    """True for a file name or a directory path without code syntax."""
    if len(code) > SPEAKABLE_FILENAME_MAX or not any(character.isalnum() for character in code):
        return False
    drive = bool(FILENAME_DRIVE_RE.match(code))
    body = FILENAME_DRIVE_RE.sub("", code, count=1)
    if not FILENAME_CHARS_RE.fullmatch(body):
        return False
    return drive or "/" in body or "\\" in body or bool(FILENAME_EXT_RE.search(body))


def _speak_code_snippet(code: str, language: str) -> str:
    """Name the symbols of a short inline code snippet."""
    words = CODE_SYMBOL_WORDS.get(language, CODE_SYMBOL_WORDS["en"])
    operators = CODE_OPERATOR_WORDS.get(language, CODE_OPERATOR_WORDS["en"])
    operator_keys = sorted(operators, key=len, reverse=True)
    out: list[str] = []
    index = 0
    while index < len(code):
        operator = next((item for item in operator_keys if code.startswith(item, index)), None)
        if operator:
            out.append(f" {operators[operator]} ")
            index += len(operator)
            continue
        char = code[index]
        if char in words:
            out.append(f" {words[char]} ")
        elif char.isalnum() or char.isspace():
            out.append(char)
        else:
            out.append(" ")
        index += 1
    return re.sub(r"\s+", " ", "".join(out)).strip()


def _join_spoken_items(items: list[str], language: str) -> str:
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    conjunction = "et" if language == "fr" else "and"
    if len(items) == 2:
        return f"{items[0]} {conjunction} {items[1]}"
    return f"{', '.join(items[:-1])} {conjunction} {items[-1]}"


def _unquote_code_literal(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def _speak_dotted_name(name: str, language: str) -> str:
    dot = " point " if language == "fr" else " dot "
    return re.sub(r"\s+", " ", name.replace("_", " ").replace(".", dot)).strip()


def _summarize_code(code: str, language: str) -> str | None:
    """Return a spoken summary for common short inline code patterns."""
    string = CODE_STRING_RE.match(code)
    if string:
        return string.group(1) if string.group(1) is not None else string.group(2)
    if code.startswith("[") and code.endswith("]"):
        inner = code[1:-1].strip()
        if not inner:
            return EMPTY_LIST_PHRASE.get(language, EMPTY_LIST_PHRASE["en"])
        items = [item.strip() for item in inner.split(",")]
        if 1 <= len(items) <= 5 and all(item and CODE_LITERAL_RE.fullmatch(item) for item in items):
            return _join_spoken_items([_unquote_code_literal(item) for item in items], language)
        return None
    call = CODE_CALL_RE.match(code)
    if call:
        base = _speak_dotted_name(call.group(1), language)
        inner = call.group(2).strip()
        if not inner:
            return base
        args = [item.strip() for item in inner.split(",")]
        if len(args) <= 4 and all(item and CODE_LITERAL_RE.fullmatch(item) for item in args):
            spoken_args = _join_spoken_items([_unquote_code_literal(item) for item in args], language)
            with_word = "avec" if language == "fr" else "with"
            return f"{base} {with_word} {spoken_args}"
        return None
    if CODE_HEAVY_RE.search(code):
        return SHORT_CODE_PHRASE.get(language, SHORT_CODE_PHRASE["en"])
    return _speak_code_snippet(code, language) or SHORT_CODE_PHRASE.get(language, SHORT_CODE_PHRASE["en"])


def _speak_inline_code(match: re.Match[str], language: str) -> str:
    """Speak a file name, path or short code summary. Long snippets become a cue."""
    code = match.group(1).strip()
    if not code:
        return CODE_TOKEN
    if _is_speakable_filename(code):
        return code.replace("_", " ")
    if len(code) <= SPEAKABLE_CODE_MAX and (any(character.isalnum() for character in code) or code == "[]"):
        summary = _summarize_code(code, language)
        if summary:
            return summary
    return CODE_TOKEN


def _drop_emphasis(text: str, marker: str, can_open, can_close) -> str:
    """Remove paired italic markers in one pass, using opener and closer rules like the old regexes.

    This replaces back-tracking regexes that took quadratic time on text with many unmatched markers.
    """
    length = len(text)
    # closer_ahead[i] is true when a marker at or after i can close. Without one, no later
    # opener can pair either, so the whole rest of the text is copied once. This keeps the
    # pass linear even on text full of markers that never close.
    closer_ahead = [False] * (length + 1)
    for position in range(length - 1, -1, -1):
        closer_ahead[position] = (text[position] == marker and can_close(text, position)) or closer_ahead[position + 1]
    out: list[str] = []
    index = 0
    while index < length:
        char = text[index]
        # A closer directly after the opener holds no content, so it cannot pair with it.
        if char != marker or not can_open(text, index) or index + 2 > length or not closer_ahead[index + 2]:
            out.append(char)
            index += 1
            continue
        close = index + 2
        while not (text[close] == marker and can_close(text, close)):
            close += 1
        out.append(text[index + 1 : close])
        index = close + 1
    return "".join(out)


def _char_at(text: str, index: int) -> str:
    return text[index] if 0 <= index < len(text) else ""


def _space_at(text: str, index: int) -> bool:
    """Regex \\s only matches a real character, so the start and end of text are not space."""
    return 0 <= index < len(text) and text[index].isspace()


def _word_at(text: str, index: int) -> bool:
    char = _char_at(text, index)
    return char.isalnum() or char == "_"


def _star_can_open(text: str, index: int) -> bool:
    return _char_at(text, index - 1) != "*" and not _space_at(text, index + 1)


def _star_can_close(text: str, index: int) -> bool:
    return not _space_at(text, index - 1) and _char_at(text, index + 1) != "*"


def _underscore_can_open(text: str, index: int) -> bool:
    # Like the old regex, `__init__` opens at its second underscore: only a word character before blocks it.
    return not _word_at(text, index - 1) and not _space_at(text, index + 1)


def _underscore_can_close(text: str, index: int) -> bool:
    return not _space_at(text, index - 1) and not _word_at(text, index + 1)


def _drop_italics(text: str) -> str:
    """Remove `*italic*` and `_italic_` markers, pairing them the way the old regexes did."""
    text = _drop_emphasis(text, "*", _star_can_open, _star_can_close)
    return _drop_emphasis(text, "_", _underscore_can_open, _underscore_can_close)


def _end_line(line: str) -> str:
    """Close a heading or list line so items do not run together."""
    return line if line[-1] in ".!?:;,\ue001" else f"{line}."


# The speech engine can read an English HH:MM time as a 12-hour clock: 22:44 becomes ten
# forty-four PM. English speech therefore spells clock times out in 24-hour words. French
# voices already read 22:44 as vingt-deux heures quarante-quatre.
TWELVE_HOUR_RE = re.compile(r"(?<![\w:])(0?[1-9]|1[0-2]):([0-5]\d)\s*([ap])\.?\s*m\.?(?!\w)", re.IGNORECASE)
CLOCK_RE = re.compile(r"(?<![\w:])([01]?\d|2[0-3]):([0-5]\d)(?!\d)")
HOUR_H_RE = re.compile(r"(?<![\w:])([01]?\d|2[0-3])\s*h\s*([0-5]\d)(?!\d)", re.IGNORECASE)
BARE_HOUR_RE = re.compile(r"(?<![\w:.])(0?[1-9]|1[0-2])\s*([ap])\.?\s?m\b\.?(?!\w)", re.IGNORECASE)
EXAMPLE_RE = re.compile(r"(?<![\w.])e\.g\.(?!\w)", re.IGNORECASE)
THAT_IS_RE = re.compile(r"(?<![\w.])i\.e\.(?!\w)", re.IGNORECASE)
INITIALS_RE = re.compile(r"(?<![\w.])(?:[A-Za-z]\.){2,}(?!\w)")
SPACE_BEFORE_MARK_RE = re.compile(r"\s+(\.{3,}|\.(?=\s|$)|[,!?;:])")
EMPTY_CALL_RE = re.compile(r"(?<=\w)\(\)")


def _clock_words(hour: int, minute: str) -> str:
    return f"{hour} hours" if minute == "00" else f"{hour} hours {minute}"


def speak_clock_times(text: str) -> str:
    """Spell English clock times as 24-hour words so the voice never adds AM or PM."""

    def twelve(match: re.Match[str]) -> str:
        hour = int(match.group(1)) % 12 + (12 if match.group(3).lower() == "p" else 0)
        return _clock_words(hour, match.group(2))

    def bare(match: re.Match[str]) -> str:
        hour = int(match.group(1)) % 12 + (12 if match.group(2).lower() == "p" else 0)
        return _clock_words(hour, "00")

    text = TWELVE_HOUR_RE.sub(twelve, text)
    text = BARE_HOUR_RE.sub(bare, text)
    text = CLOCK_RE.sub(lambda match: _clock_words(int(match.group(1)), match.group(2)), text)
    return HOUR_H_RE.sub(lambda match: _clock_words(int(match.group(1)), match.group(2)), text)


_UNIT_SPACE = r"[ \u00a0\u202f]"
_UNIT_NUMBER = r"\d+(?:[.,]\d+)?"
_UNIT_WORDS = {
    "fr": {
        "celsius": ("degré Celsius", "degrés Celsius"),
        "fahrenheit": ("degré Fahrenheit", "degrés Fahrenheit"),
        "degree": ("degré", "degrés"),
        "kmh": ("kilomètre par heure", "kilomètres par heure"),
        "m2": ("mètre carré", "mètres carrés"),
        "km2": ("kilomètre carré", "kilomètres carrés"),
        "cm2": ("centimètre carré", "centimètres carrés"),
        "mm2": ("millimètre carré", "millimètres carrés"),
        "m3": ("mètre cube", "mètres cubes"),
        "second": ("seconde", "secondes"),
    },
    "en": {
        "celsius": ("degree Celsius", "degrees Celsius"),
        "fahrenheit": ("degree Fahrenheit", "degrees Fahrenheit"),
        "degree": ("degree", "degrees"),
        "kmh": ("kilometer per hour", "kilometers per hour"),
        "m2": ("square meter", "square meters"),
        "km2": ("square kilometer", "square kilometers"),
        "cm2": ("square centimeter", "square centimeters"),
        "mm2": ("square millimeter", "square millimeters"),
        "m3": ("cubic meter", "cubic meters"),
        "second": ("second", "seconds"),
    },
}
_UNIT_TEMPERATURES = {"°C": "celsius", "°F": "fahrenheit", "℃": "celsius", "℉": "fahrenheit", "°": "degree"}
_UNIT_AREAS = {"m²": "m2", "km²": "km2", "cm²": "cm2", "mm²": "mm2", "m³": "m3"}
_UNIT_TEMP_RE = re.compile(
    rf"(?<![\w.,])(?P<number>{_UNIT_NUMBER}){_UNIT_SPACE}?(?P<unit>°C|°F|℃|℉|°)(?![\w])",
    re.IGNORECASE,
)
_UNIT_KMH_RE = re.compile(
    rf"(?<![\w.,])(?P<number>{_UNIT_NUMBER}){_UNIT_SPACE}?(?P<unit>km/h)(?![\w/])",
    re.IGNORECASE,
)
_UNIT_KMH_ALONE_RE = re.compile(r"(?<![\w/])km/h(?![\w/])", re.IGNORECASE)
_UNIT_AREA_RE = re.compile(
    rf"(?<![\w.,])(?P<number>{_UNIT_NUMBER}){_UNIT_SPACE}?(?P<unit>km²|cm²|mm²|m²|m³)(?![\w])",
    re.IGNORECASE,
)
_UNIT_SECOND_RE = re.compile(rf"(?<![\w.,])(?P<number>{_UNIT_NUMBER})(?P<space>{_UNIT_SPACE}?)s(?![\w])")
_MINUTES_BEFORE_RE = re.compile(rf"\bmin(?:ute)?s?{_UNIT_SPACE}+$", re.IGNORECASE)
_ABOUT_BEFORE = {"environ", "about", "approximately"}
_APPROXIMATE_RE = re.compile(r"≈(?=\s*(?:[−-]\s*)?\d)")
_PLUS_MINUS_RE = re.compile(r"±(?=\s*(?:[−-]\s*)?\d)")
_UNICODE_MINUS_RE = re.compile(r"−(?=\s*\d)")
_ASCII_TEMPERATURE_RE = re.compile(
    rf"{_UNIT_NUMBER}{_UNIT_SPACE}*(?:°C|°F|℃|℉|°)(?![\w])",
    re.IGNORECASE,
)
_IDENTIFIER_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:[.-][A-Za-z0-9_]+)+")
_UNICODE_FRACTIONS = {
    "½": (1, 2),
    "⅓": (1, 3),
    "⅔": (2, 3),
    "¼": (1, 4),
    "¾": (3, 4),
    "⅛": (1, 8),
    "⅜": (3, 8),
    "⅝": (5, 8),
    "⅞": (7, 8),
}
_FRACTION_NUMBER_WORDS = {
    "fr": {0: "zéro", 1: "un", 2: "deux", 3: "trois", 4: "quatre", 5: "cinq", 6: "six", 7: "sept", 8: "huit"},
    "en": {0: "zero", 1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight"},
}
_FRACTION_DENOMINATORS = {
    "fr": {
        2: ("demi", "demis"),
        3: ("tiers", "tiers"),
        4: ("quart", "quarts"),
        5: ("cinquième", "cinquièmes"),
        6: ("sixième", "sixièmes"),
        7: ("septième", "septièmes"),
        8: ("huitième", "huitièmes"),
        9: ("neuvième", "neuvièmes"),
    },
    "en": {
        2: ("half", "halves"),
        3: ("third", "thirds"),
        4: ("quarter", "quarters"),
        5: ("fifth", "fifths"),
        6: ("sixth", "sixths"),
        7: ("seventh", "sevenths"),
        8: ("eighth", "eighths"),
        9: ("ninth", "ninths"),
    },
}
_FRACTION_CONTEXT_WORDS = {"étape", "etape", "page", "partie", "step", "part"}
_MIXED_FRACTION_RE = re.compile(rf"(?<![\w/])(?P<whole>\d+){_UNIT_SPACE}+(?P<num>\d+)/(?P<den>\d+)(?![\w/])")
_MIXED_UNICODE_FRACTION_RE = re.compile(rf"(?<![\w/])(?P<whole>\d+){_UNIT_SPACE}*(?P<frac>[½⅓⅔¼¾⅛⅜⅝⅞])")
_FRACTION_RE = re.compile(r"(?<![\w/])(?P<num>\d+)/(?P<den>\d+)(?![\w/])")
_UNICODE_FRACTION_RE = re.compile(r"(?<![\w])(?P<frac>[½⅓⅔¼¾⅛⅜⅝⅞])(?![\w])")


def _unit_language(language: str) -> str:
    return "fr" if language_code(language) == "fr" else "en"


def _unit_singular(raw_number: str, language: str) -> bool:
    value = abs(float(raw_number.replace(",", ".")))
    return value < 2 if language == "fr" else value == 1


def _unit_word(language: str, key: str, raw_number: str) -> str:
    singular, plural = _UNIT_WORDS[language][key]
    return singular if _unit_singular(raw_number, language) else plural


def _protected_token(token: str) -> bool:
    core = token.strip("()[]{}<>.,;:!?\"'")
    if not core:
        return False
    lower = core.lower()
    if lower.startswith(("http://", "https://", "ftp://", "www.")) or "://" in core or "@" in core:
        return True
    if re.fullmatch(r"\d+/\d+", core):
        return False
    if "/" in core or "\\" in core:
        if core == "km/h" or re.fullmatch(r"\d+(?:[.,]\d+)?km/h", core, re.IGNORECASE):
            return False
        return True
    return bool(_IDENTIFIER_RE.fullmatch(core))


def _mask_protected(text: str) -> tuple[str, dict[str, str]]:
    pieces: list[str] = []
    saved: dict[str, str] = {}
    last = 0
    for match in re.finditer(r"\S+", text):
        token = match.group(0)
        if not _protected_token(token):
            continue
        key = chr(0xE200 + len(saved))
        saved[key] = token
        pieces.append(text[last : match.start()])
        pieces.append(key)
        last = match.end()
    pieces.append(text[last:])
    return "".join(pieces), saved


def _comma_prefix(text: str, start: int) -> str:
    index = start - 1
    while index >= 0 and text[index] in " \u00a0\u202f":
        index -= 1
    return ", " if index >= 0 and text[index] == ")" else " "


def _word_before(text: str, position: int) -> str:
    index = position - 1
    while index >= 0 and text[index] in " \u00a0\u202f":
        index -= 1
    end = index + 1
    while index >= 0 and text[index].isalpha():
        index -= 1
    return text[index + 1 : end].lower()


def _capitalize_at_sentence_start(text: str, position: int, phrase: str) -> str:
    if not phrase:
        return phrase
    before = text[:position]
    if before.strip(" \u00a0\u202f") == "" or re.search(r"[.!?][ \u00a0\u202f]+$", before):
        return phrase[0].upper() + phrase[1:]
    return phrase


def _fraction_in_words(language: str, numerator: int, denominator: int, *, mixed: bool = False) -> str | None:
    if not (0 <= numerator < denominator and 2 <= denominator <= 9):
        return None
    if mixed:
        if numerator == 1 and denominator == 2:
            return "demi" if language == "fr" else "a half"
    if numerator == 1 and denominator == 2 and language == "fr":
        return "un demi"
    number_word = _FRACTION_NUMBER_WORDS[language].get(numerator, str(numerator))
    singular, plural = _FRACTION_DENOMINATORS[language][denominator]
    denominator_word = singular if numerator == 1 else plural
    return f"{number_word} {denominator_word}"


def _speak_fractions(text: str, language: str) -> str:
    lang = _unit_language(language)
    conjunction = " et " if lang == "fr" else " and "

    def replace_mixed(match: re.Match[str]) -> str:
        numerator = int(match.group("num"))
        denominator = int(match.group("den"))
        phrase = _fraction_in_words(lang, numerator, denominator, mixed=True)
        if phrase is None:
            return match.group(0)
        replacement = f"{match.group('whole')}{conjunction}{phrase}"
        return _capitalize_at_sentence_start(match.string, match.start(), replacement)

    def replace_mixed_unicode(match: re.Match[str]) -> str:
        numerator, denominator = _UNICODE_FRACTIONS[match.group("frac")]
        phrase = _fraction_in_words(lang, numerator, denominator, mixed=True) or match.group("frac")
        replacement = f"{match.group('whole')}{conjunction}{phrase}"
        return _capitalize_at_sentence_start(match.string, match.start(), replacement)

    def replace_fraction(match: re.Match[str]) -> str:
        numerator_text = match.group("num")
        denominator_text = match.group("den")
        numerator = int(numerator_text)
        denominator = int(denominator_text)
        original = match.group(0)
        if numerator == 24 and denominator == 7:
            return original
        context = _word_before(match.string, match.start())
        if context in _FRACTION_CONTEXT_WORDS:
            phrase = (
                f"{numerator_text} sur {denominator_text}"
                if lang == "fr"
                else f"{numerator_text} of {denominator_text}"
            )
        elif 0 <= numerator < denominator and 2 <= denominator <= 9:
            phrase = _fraction_in_words(lang, numerator, denominator) or original
        elif 0 <= numerator <= denominator and 10 <= denominator <= 100:
            phrase = (
                f"{numerator_text} sur {denominator_text}"
                if lang == "fr"
                else f"{numerator_text} out of {denominator_text}"
            )
        else:
            return original
        return _capitalize_at_sentence_start(match.string, match.start(), phrase)

    def replace_unicode_fraction(match: re.Match[str]) -> str:
        char = match.group("frac")
        numerator, denominator = _UNICODE_FRACTIONS[char]
        context = _word_before(match.string, match.start())
        if context in _FRACTION_CONTEXT_WORDS:
            phrase = f"{numerator} sur {denominator}" if lang == "fr" else f"{numerator} of {denominator}"
        else:
            phrase = _fraction_in_words(lang, numerator, denominator) or char
        return _capitalize_at_sentence_start(match.string, match.start(), phrase)

    text = _MIXED_FRACTION_RE.sub(replace_mixed, text)
    text = _MIXED_UNICODE_FRACTION_RE.sub(replace_mixed_unicode, text)
    text = _FRACTION_RE.sub(replace_fraction, text)
    return _UNICODE_FRACTION_RE.sub(replace_unicode_fraction, text)


def speak_units(text: str, language: str) -> str:
    """Speak common units and math symbols. Leaves paths, URLs and identifiers untouched."""
    lang = _unit_language(language)
    words = _UNIT_WORDS[lang]
    text, saved = _mask_protected(str(text or ""))
    has_math_ops = bool(re.search(r"[÷×=]", text))
    about_word = "environ" if lang == "fr" else "about"
    pm_word = "plus ou moins" if lang == "fr" else "plus or minus"
    div_word = "divisé par" if lang == "fr" else "divided by"
    times_word = "fois" if lang == "fr" else "times"
    minus_word = "moins" if lang == "fr" else "minus"

    def replace_about(match: re.Match[str]) -> str:
        if _word_before(match.string, match.start()) in _ABOUT_BEFORE:
            return " "
        word = _capitalize_at_sentence_start(match.string, match.start(), about_word)
        return f" {word} "

    def replace_pm(match: re.Match[str]) -> str:
        word = _capitalize_at_sentence_start(match.string, match.start(), pm_word)
        return f" {word} "

    def replace_div(match: re.Match[str]) -> str:
        word = _capitalize_at_sentence_start(match.string, match.start(), div_word)
        return f"{_comma_prefix(match.string, match.start())}{word} "

    def replace_times(match: re.Match[str]) -> str:
        source = match.string
        left_index = match.start() - 1
        while left_index >= 0 and source[left_index] in " \u00a0\u202f":
            left_index -= 1
        left = source[left_index] if left_index >= 0 else ""
        right_index = match.end()
        while right_index < len(source) and source[right_index] in " \u00a0\u202f":
            right_index += 1
        right = source[right_index : right_index + 2]
        left_ok = left.isdigit() or left == ")"
        right_ok = bool(right) and (
            right[0].isdigit() or right[0] == "(" or (right[0] in "−-" and len(right) > 1 and right[1].isdigit())
        )
        if not (left_ok and right_ok):
            return match.group(0)
        word = _capitalize_at_sentence_start(source, match.start(), times_word)
        return f"{_comma_prefix(source, match.start())}{word} "

    def replace_unicode_minus(match: re.Match[str]) -> str:
        word = _capitalize_at_sentence_start(match.string, match.start(), minus_word)
        return f"{_comma_prefix(match.string, match.start())}{word} "

    def replace_ascii_minus(match: re.Match[str]) -> str:
        source = match.string
        start, end = match.start(), match.end()
        previous = source[start - 1] if start > 0 else ""
        direct_temperature = False
        if not (previous.isalnum() or previous == "_"):
            direct_temperature = bool(_ASCII_TEMPERATURE_RE.match(source[end:]))
        spaced_math = (
            has_math_ops
            and start > 0
            and source[start - 1] in " \u00a0\u202f"
            and end < len(source)
            and source[end] in " \u00a0\u202f"
        )
        if not (direct_temperature or spaced_math):
            return match.group(0)
        word = _capitalize_at_sentence_start(source, start, minus_word)
        return f"{_comma_prefix(source, start)}{word} "

    def replace_kmh_alone(match: re.Match[str]) -> str:
        return _capitalize_at_sentence_start(match.string, match.start(), words["kmh"][1])

    def replace_temp(match: re.Match[str]) -> str:
        number = match.group("number")
        key = _UNIT_TEMPERATURES[match.group("unit").upper()]
        return f"{number} {_unit_word(lang, key, number)}"

    def replace_kmh(match: re.Match[str]) -> str:
        number = match.group("number")
        return f"{number} {_unit_word(lang, 'kmh', number)}"

    def replace_area(match: re.Match[str]) -> str:
        number = match.group("number")
        key = _UNIT_AREAS[match.group("unit").lower()]
        return f"{number} {_unit_word(lang, key, number)}"

    def replace_second(match: re.Match[str]) -> str:
        number = match.group("number")
        if not match.group("space") and not _MINUTES_BEFORE_RE.search(match.string[: match.start()]):
            return match.group(0)
        return f"{number} {_unit_word(lang, 'second', number)}"

    text = _APPROXIMATE_RE.sub(replace_about, text)
    text = _PLUS_MINUS_RE.sub(replace_pm, text)
    text = re.sub("÷", replace_div, text)
    text = re.sub("×", replace_times, text)
    text = _UNICODE_MINUS_RE.sub(replace_unicode_minus, text)
    text = re.sub("-", replace_ascii_minus, text)
    text = _speak_fractions(text, lang)
    text = _UNIT_TEMP_RE.sub(replace_temp, text)
    text = _UNIT_KMH_RE.sub(replace_kmh, text)
    text = _UNIT_AREA_RE.sub(replace_area, text)
    text = _UNIT_SECOND_RE.sub(replace_second, text)
    text = _UNIT_KMH_ALONE_RE.sub(replace_kmh_alone, text)
    text = re.sub(f"{_UNIT_SPACE}+", " ", text)
    text = re.sub(r" +([,!?;:])", r"\1", text)
    text = re.sub(r" +\.(?=\s|$)", ".", text)
    text = text.strip(" \u00a0\u202f")
    for key, token in saved.items():
        text = text.replace(key, token)
    return text


def _normalize_code(language: str | None) -> str:
    code = language_code(language)
    return code if code in SPEECH_CUES else "en"


def speak_parentheses(text: str, language: str) -> str:
    """Speak a parenthetical as "entre parenthèses, ..." or "in parentheses, ..."."""
    text = EMPTY_CALL_RE.sub("", text)
    prefix = "entre parenthèses" if language == "fr" else "in parentheses"
    number_word = "le chiffre" if language == "fr" else "the number"

    def replace(match: re.Match[str]) -> str:
        content = re.sub(r"\s+", " ", match.group(1)).strip()
        opening = _capitalize_at_sentence_start(match.string, match.start(), prefix)
        if not content:
            return f" {opening} "
        if content.isdigit():
            return f" {opening}, {number_word} {content} "
        return f" {opening}, {content} "

    for _ in range(10):
        updated = PAREN_PAIR_RE.sub(replace, text)
        if updated == text:
            break
        text = updated
    text = re.sub(r"\s+([,!?;:])", r"\1", text)
    text = re.sub(r"\s+\.(?=\s|$)", ".", text)
    return re.sub(r"\s+", " ", text).strip()


def spell_bare_urls(text: str, language: str) -> str:
    """Name the symbols of a bare URL. Sentence punctuation after the URL stays punctuation."""

    def replace(match: re.Match[str]) -> str:
        url = match.group(0).rstrip(".,;:!?")
        return _speak_code_snippet(url, language) + match.group(0)[len(url) :]

    return BARE_URL_RE.sub(replace, text)


def expand_abbreviations(text: str, language: str) -> str:
    """Say e.g. and i.e. in words, and dotted initials such as U.S. as plain letters."""
    if language == "en":
        text = EXAMPLE_RE.sub("for example", text)
        text = THAT_IS_RE.sub("that is", text)
    return INITIALS_RE.sub(lambda match: " ".join(match.group(0).replace(".", "")), text)


def spell_email_addresses(text: str, language: str) -> str:
    """Name dots and the at sign in an email address so they are not read as pauses."""
    at_word = "arobase" if language == "fr" else "at sign"
    dot_word = "point" if language == "fr" else "dot"

    def replace(match: re.Match[str]) -> str:
        value = match.group(0)
        return value.replace("@", f" {at_word} ").replace(".", f" {dot_word} ")

    return EMAIL_RE.sub(replace, text)


_CLOSING_PUNCTUATION = "\"')]}»”’"


def spell_embedded_dots(text: str, language: str) -> str:
    """Speak a dot that has no space after it, except in an ellipsis or before closing punctuation."""
    text = expand_abbreviations(text, language)
    word = "point" if language == "fr" else "dot"
    out: list[str] = []
    index = 0
    length = len(text)
    while index < length:
        if text[index] != ".":
            out.append(text[index])
            index += 1
            continue
        end = index
        while end < length and text[end] == ".":
            end += 1
        if end - index > 1:
            out.append(text[index:end])
            index = end
            continue
        after = index + 1
        while after < length and text[after] in _CLOSING_PUNCTUATION:
            after += 1
        closed = after > index + 1
        if after == length or text[after].isspace() or (closed and text[after] in ",;:!?"):
            out.append(".")
        else:
            out.append(f" {word} ")
        index += 1
    result = SPACE_BEFORE_MARK_RE.sub(r"\1", "".join(out))
    return re.sub(r"\s+", " ", result).strip()


def _strip_html_comments(text: str) -> str:
    """Remove closed HTML comments in linear time. An unclosed marker stays as text."""
    out: list[str] = []
    pos = 0
    while True:
        start = text.find("<!--", pos)
        if start < 0:
            out.append(text[pos:])
            break
        end = text.find("-->", start + 4)
        if end < 0:
            out.append(text[pos:])
            break
        out.append(text[pos:start])
        out.append(" ")
        pos = end + 3
    return "".join(out)


def prepare_speech(
    markdown: str,
    max_chars: int = 1200,
    *,
    language: str | None = None,
    languages: Iterable[str] | None = None,
    hint: str | None = None,
) -> tuple[str, bool, str]:
    """Clean Markdown, choose one speech language, and localize cues."""
    max_chars = max(1, int(max_chars))
    text = str(markdown or "").replace("\r\n", "\n").replace("\r", "\n")

    # Remove code and tables before language detection so code keywords cannot
    # decide which voice reads a French answer.
    text = _strip_code_blocks(text)
    text = _strip_tables(text)
    text = IMAGE_RE.sub("image", text)
    text = LINK_RE.sub(r"\1", text)
    text = URL_RE.sub(LINK_TOKEN, text)
    prose = TOKEN_RE.sub(" ", INLINE_CODE_RE.sub(" ", text))
    forced = language_code(language)
    if forced in SPEECH_CUES:
        chosen = forced
    else:
        chosen = detect_text_language(prose, languages=languages, hint=hint)[0]
        if chosen not in SPEECH_CUES:
            chosen = "en"
    text = INLINE_CODE_RE.sub(lambda match: _speak_inline_code(match, chosen), text)
    cues = SPEECH_CUES[chosen]

    text = "\n".join(
        _end_line(line.rstrip()) if line.strip() and (HEADING_RE.match(line) or LIST_ITEM_RE.match(line)) else line
        for line in text.splitlines()
    )
    text = HEADING_RE.sub("", text)
    text = BLOCKQUOTE_RE.sub("", text)
    text = BULLET_RE.sub("", text)
    text = ORDERED_RE.sub("", text)
    text = RULE_RE.sub("\n", text)
    text = STRIKE_RE.sub(r"\1", text)
    for _ in range(2):
        text = BOLD_RE.sub(r"\2", text)
        text = _drop_italics(text)
    text = HTML_TAG_RE.sub(" ", _strip_html_comments(text))
    text = text.replace("`", "")

    lines = [line.strip() for line in text.splitlines()]
    joined = " ".join(line for line in lines if line)
    joined = joined.replace("*", "")
    joined = WHITESPACE_RE.sub(" ", joined).strip()
    joined = SPACE_BEFORE_PUNCT_RE.sub(r"\1", joined)
    joined = re.sub(rf"(?:{re.escape(CODE_TOKEN)}\s*){{2,}}", CODE_TOKEN, joined)
    joined = re.sub(rf"(?:{re.escape(TABLE_TOKEN)}\s*){{2,}}", TABLE_TOKEN, joined)
    joined = re.sub(rf"(?:{re.escape(LINK_TOKEN)}\s*){{2,}}", LINK_TOKEN, joined)
    joined = (
        joined.replace(CODE_TOKEN, cues["code"]).replace(TABLE_TOKEN, cues["table"]).replace(LINK_TOKEN, cues["link"])
    )
    for cue in (cues["code"], cues["table"], cues["link"]):
        joined = re.sub(rf"(?:{re.escape(cue)}\s*){{2,}}", f"{cue} ", joined)
    joined = re.sub(r"\s+\.(?=\s|$)", ".", joined)
    joined = re.sub(r"(?<!\.)\.\s*([,;:]|\.(?!\.))(?=\s|$)", r"\1", joined)
    joined = WHITESPACE_RE.sub(" ", joined).strip()
    joined = spell_bare_urls(joined, chosen)
    joined = spell_email_addresses(joined, chosen)
    joined = speak_units(joined, chosen)
    joined = speak_parentheses(joined, chosen)
    if chosen == "en":
        joined = speak_clock_times(joined)
    joined = spell_embedded_dots(joined, chosen)

    if not joined or not any(character.isalnum() for character in joined):
        return (cues["screen"], False, chosen)
    if not re.search(r"[.!?]$", joined):
        joined += "."

    if len(joined) <= max_chars:
        return (joined, False, chosen)

    suffix = f" {cues['rest']}"
    budget = max(1, max_chars - len(suffix))
    window = joined[:budget]
    cut = max(window.rfind(". "), window.rfind("! "), window.rfind("? "))
    if cut < int(budget * 0.45):
        cut = window.rfind(" ")
    if cut <= 0:
        cut = budget
    piece = joined[: cut + (1 if joined[cut : cut + 1] in ".!?" else 0)].strip()
    if not piece:
        piece = window.strip()
    if not piece.endswith((".", "!", "?")):
        piece += "."
    result = f"{piece}{suffix}"
    if len(result) > max_chars:
        result = result[:max_chars]
    return (result, True, chosen)


def is_verbatim(raw: str, spoken: str, language: str) -> bool:
    """True when cleanup removed or replaced nothing. Spacing, a final period and clock words may differ.

    A listener may approve a request by voice only after hearing all of it.
    """

    def squeeze(text: str) -> str:
        return WHITESPACE_RE.sub("", text).removesuffix(".")

    source = str(raw or "")
    source = speak_units(source, language)
    if language == "en":
        source = speak_clock_times(source)
    return squeeze(source) == squeeze(spoken)


def clean_for_speech(
    markdown: str,
    max_chars: int = 1200,
    *,
    language: str | None = None,
    languages: Iterable[str] | None = None,
    hint: str | None = None,
) -> tuple[str, bool]:
    """Turn a Markdown answer into speakable prose. Returns (text, truncated)."""
    text, truncated, _language = prepare_speech(
        markdown,
        max_chars,
        language=language,
        languages=languages,
        hint=hint,
    )
    return (text, truncated)
