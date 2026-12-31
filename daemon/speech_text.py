"""Stable import point for the spoken-text rules. The code lives in the modules below."""

from .answers import match_confirmation, match_option
from .speech_cleanup import (
    choose_speech_language,
    clean_for_speech,
    detect_text_language,
    is_verbatim,
    prepare_speech,
)
from .text_normalize import normalize_phrase
from .transcripts import guard_transcript, is_echo, match_stop_command

__all__ = [
    "choose_speech_language",
    "clean_for_speech",
    "detect_text_language",
    "guard_transcript",
    "is_echo",
    "is_verbatim",
    "match_confirmation",
    "match_option",
    "match_stop_command",
    "normalize_phrase",
    "prepare_speech",
]
