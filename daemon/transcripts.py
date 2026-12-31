"""Checks on a new transcript: hallucination guard and spoken stop command."""

from __future__ import annotations

import re

from .text_normalize import WHITESPACE_RE, normalize_phrase

STOCK_PHRASES = {
    "thank you",
    "thanks",
    "thank you very much",
    "thanks for watching",
    "thank you for watching",
    "please subscribe",
    "to be continued",
    "subtitles by",
    "amara org",
    "you",
    "bye",
    "bye bye",
}
# Whisper invents these subtitle credits on noise. Match as prefixes.
STOCK_PREFIXES = (
    "sous titres realises par",
    "sous titrage",
    "sous titres par",
    "sous titres faits par",
    "merci davoir regarde",
    "merci a tous davoir regarde",
    "abonnez vous",
    "subtitles by",
    "thanks for watching",
    "thank you for watching",
)


def guard_transcript(
    text: str,
    *,
    duration_ms: int,
    voiced_ms: int,
    peak: float,
    min_speech_ms: int = 160,
) -> tuple[str, str | None]:
    """Drop empty, weak, stock-phrase and impossible-rate transcripts."""
    cleaned = WHITESPACE_RE.sub(" ", (text or "").strip())
    if not cleaned or not any(character.isalnum() for character in cleaned):
        return ("", "empty")
    phrase = normalize_phrase(cleaned)
    if phrase in STOCK_PHRASES or phrase.startswith(STOCK_PREFIXES):
        return ("", "stock_phrase")
    if peak < 0.008 or voiced_ms < min_speech_ms:
        return ("", "weak_audio")
    words = re.findall(r"[\w'’]+", cleaned)
    if duration_ms > 0 and len(words) >= 3:
        rate = len(words) / (duration_ms / 1000.0)
        if rate > 8.0:
            return ("", "impossible_rate")
    return (cleaned, None)


# ---- the daemon's own voice -------------------------------------------------
ECHO_MIN_WORDS = 4
ECHO_MATCH_RATIO = 0.8
ECHO_WINDOW_SECONDS = 1.5


def is_echo(transcript: str, spoken: str | None, since_playback_s: float | None) -> bool:
    """True when a transcript mostly repeats the daemon's own last spoken text, in order.

    Used on speakers: the microphone can pick up the end of the answer it just played.
    Short replies (fewer than four words) are never treated as echo.
    """
    if not spoken or since_playback_s is None or since_playback_s >= ECHO_WINDOW_SECONDS:
        return False
    heard = normalize_phrase(transcript).split()
    if len(heard) < ECHO_MIN_WORDS:
        return False
    source = normalize_phrase(spoken).split()
    # Longest common subsequence: how many of the heard words occur in the spoken text in
    # order, so a misheard word in the middle does not hide the words after it.
    previous = [0] * (len(source) + 1)
    for word in heard:
        current = [0] * (len(source) + 1)
        for index, other in enumerate(source, 1):
            if word == other:
                current[index] = previous[index - 1] + 1
            else:
                current[index] = max(previous[index], current[index - 1])
        previous = current
    return previous[-1] / len(heard) >= ECHO_MATCH_RATIO


# ---- spoken stop command ----------------------------------------------------

_STOP_VERBS = {
    "stop",
    "exit",
    "quit",
    "leave",
    "end",
    "close",
    "disable",
    "turn off",
    "arrete",
    "arreter",
    "arretez",
    "quitte",
    "quitter",
    "quittez",
    "stoppe",
    "stopper",
    "stoppez",
    "ferme",
    "fermer",
    "fermez",
    "desactive",
    "desactiver",
    "desactivez",
    "termine",
    "terminer",
    "terminez",
    "coupe",
    "couper",
    "coupez",
    "sors du",
    "sortir du",
    "sortez du",
}
_STOP_OBJECTS = {
    "voice mode",
    "the voice mode",
    "voice",
    "mode vocal",
    "le mode vocal",
    "mode vocale",
    "le mode vocale",
    "mode voix",
    "le mode voix",
    "le vocal",
    "la voix",
    "the voice",
}
_STOP_EXPLICIT = {f"{verb} {target}" for verb in _STOP_VERBS for target in _STOP_OBJECTS} | {
    "turn voice mode off",
    "turn the voice mode off",
    "turn voice off",
}
_STOP_BARE = {
    "stop",
    "stop listening",
    "arrete",
    "arreter",
    "arretez",
    "arrete decouter",
    "arreter decouter",
    "arretez decouter",
}
# These end a spoken answer. While listening they are ordinary words.
_STOP_SPEECH = {
    "stop talking",
    "stop speaking",
    "stop reading",
    "be quiet",
    "quiet",
    "silence",
    "enough",
    "thats enough",
    "arrete de parler",
    "arretez de parler",
    "arrete de lire",
    "tais toi",
    "taisez vous",
    "chut",
    "ca suffit",
    "cest bon",
    "cest bon arrete",
}
_STOP_POLITE_START = ("ok", "okay", "hey", "please", "alors", "bon", "sil te plait", "sil vous plait")
_STOP_POLITE_END = (
    "please",
    "now",
    "thanks",
    "thank you",
    "maintenant",
    "merci",
    "svp",
    "sil te plait",
    "sil vous plait",
)


def match_stop_command(text: str, *, speaking: bool = False) -> str | None:
    """Return "explicit", "bare" or None. The whole utterance must be the command.

    `speaking` also accepts the phrases that only end a spoken answer.
    """
    words: list[str] = []
    for word in normalize_phrase(text).split():
        if not words or words[-1] != word:
            words.append(word)
    phrase = " ".join(words)
    changed = True
    while changed:
        changed = False
        for polite in _STOP_POLITE_START:
            if phrase.startswith(polite + " "):
                phrase, changed = phrase[len(polite) + 1 :], True
        for polite in _STOP_POLITE_END:
            if phrase.endswith(" " + polite):
                phrase, changed = phrase[: -len(polite) - 1], True
    if phrase in _STOP_EXPLICIT:
        return "explicit"
    if phrase in _STOP_BARE or (speaking and phrase in _STOP_SPEECH):
        return "bare"
    return None
