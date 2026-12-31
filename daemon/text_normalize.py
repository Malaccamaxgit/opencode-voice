"""Phrase normalization shared by every spoken-text rule."""

from __future__ import annotations

import re
import unicodedata

WHITESPACE_RE = re.compile(r"\s+")


def language_code(value: object) -> str:
    """Return the primary language subtag: 'fr-CA' and 'en_US' become 'fr' and 'en'."""
    return str(value or "").strip().lower().replace("_", "-").split("-")[0]


def normalize_phrase(text: str) -> str:
    lowered = text.lower().replace("’", "'")
    # French elided negation: "n'autorise" must keep its negator.
    lowered = re.sub(r"\bn'", "ne ", lowered).replace("'", "")
    lowered = lowered.replace("œ", "oe").replace("æ", "ae")
    decomposed = unicodedata.normalize("NFKD", lowered)
    without_marks = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    cleaned = re.sub(r"[^a-z0-9\s]", " ", without_marks)
    return WHITESPACE_RE.sub(" ", cleaned).strip()
