"""Phonon-2.5 CPU speech-recognition engine catalogue entry."""

from __future__ import annotations

from .types import EngineInfo

INFO = EngineInfo(
    id="phonon",
    label="Phonon",
    licence="Apache-2.0 AND LicenseRef-Fermion-Community-1.1; weights CC-BY-4.0",
    ask={
        "fr": "Phonon est le choix par défaut, sur processeur.",
        "en": "Phonon is the default and runs on the CPU.",
    },
    help={
        "fr": "Phonon fonctionne sur le processeur.",
        "en": "Phonon runs on the CPU.",
    },
    recap={
        "fr": "reconnaissance Phonon sur CPU",
        "en": "Phonon recognition on CPU",
    },
    option={
        "fr": "Phonon sur CPU",
        "en": "Phonon on CPU",
    },
    aliases={
        "fr": ("phonon", "cpu", "phonon sur cpu"),
        "en": ("phonon", "cpu", "phonon on cpu"),
    },
)
