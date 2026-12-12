"""Modelli dati tipizzati per accordi-bot."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class LineKind(Enum):
    """Tipologia di una riga all'interno di un blocco musicale."""

    SECTION_HEADER = "section_header"
    CONTENT = "content"
    BLANK = "blank"


@dataclass(frozen=True)
class SongLine:
    """Rappresenta una singola riga del testo/accordi di un brano.

    Attributi:
        text: Testo da renderizzare (per CONTENT preserva gli spazi letterali).
        kind: Tipologia della riga (intestazione sezione, contenuto o riga vuota).
        raw_text: Riga originale esatta estratta dal blocco HTML, usata per la
            verifica di fedeltà dell'allineamento.
    """

    text: str
    kind: LineKind
    raw_text: str


@dataclass(frozen=True)
class SongBlock:
    """Blocco musicale (es. accordi principali oppure tab separata)."""

    title: Optional[str]
    lines: list[SongLine] = field(default_factory=list)


@dataclass(frozen=True)
class Song:
    """Rappresentazione completa di un brano estratto da accordiespartiti.it."""

    title: str
    artist: str
    url: str
    tonalita: Optional[str] = None
    capo: Optional[str] = None
    blocks: list[SongBlock] = field(default_factory=list)
    original_tonalita: Optional[str] = None
    transpose_semitones: int = 0

    def all_content_lines(self) -> list[str]:
        """Restituisce tutte le righe di contenuto (accordi e testo) in ordine."""
        result: list[str] = []
        for block in self.blocks:
            for line in block.lines:
                if line.kind is LineKind.CONTENT:
                    result.append(line.text)
        return result

    def max_line_length(self) -> int:
        """Calcola la lunghezza massima in caratteri tra tutte le righe di contenuto."""
        content_lines = self.all_content_lines()
        if not content_lines:
            return 0
        return max(len(line) for line in content_lines)

    def without_capo(self) -> Song:
        """Restituisce una copia del brano senza indicazione di capotasto."""
        return Song(
            title=self.title,
            artist=self.artist,
            url=self.url,
            tonalita=self.tonalita,
            capo=None,
            blocks=self.blocks,
            original_tonalita=self.original_tonalita,
            transpose_semitones=self.transpose_semitones,
        )


@dataclass(frozen=True)
class SearchResult:
    """Risultato di una ricerca sul sito accordiespartiti.it."""

    title: str
    url: str
    artist: str = ""
