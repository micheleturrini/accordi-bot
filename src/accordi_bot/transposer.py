"""Motore di trasposizione accurato per accordi italiani e internazionali.

Caratteristiche principali:
- Supporta la notazione italiana (`DO`, `RE`, `MI`, `FA`, `SOL`, `LA`, `SI`) e
  internazionale (`C`, `D`, `E`, `F`, `G`, `A`, `B`), preservando lo stile
  originale del brano.
- Traspone correttamente sia la fondamentale sia l'eventuale basso nei rivolti
  (es. `RE/FA#` +2 -> `MI/SOL#`), distinguendo i bassi dagli intervalli numerici
  (es. `LA7/4` +2 -> `SI7/4`).
- Sceglie enarmonicamente diesis (`#`) o bemolli (`b`) in base al circolo delle
  quinte della tonalità di destinazione (es. in `FA` usa `SIb`, non `LA#`).
- Non modifica MAI le righe di testo cantato: traspone solo righe riconosciute
  come righe di accordi.
- Preserva l'allineamento orizzontale rispetto al testo compensando gli spazi
  quando un accordo cambia lunghezza (es. `RE` -> `MIb` o `FA#m7` -> `SOLm7`).
"""

from __future__ import annotations

import re
from typing import Optional

from accordi_bot.models import LineKind, Song, SongBlock, SongLine


class TransposeError(Exception):
    """Errore sollevato quando una tonalità o trasposizione non è valida."""


# Mapping semitoni (DO / C = 0 .. SI / B = 11)
_ITALIAN_ROOT_TO_PC: dict[str, int] = {
    "DO": 0,
    "DO#": 1,
    "REB": 1,
    "RE": 2,
    "RE#": 3,
    "MIB": 3,
    "MI": 4,
    "FAB": 4,
    "MI#": 5,
    "FA": 5,
    "FA#": 6,
    "SOLB": 6,
    "SOL": 7,
    "SOL#": 8,
    "LAB": 8,
    "LA": 9,
    "LA#": 10,
    "SIB": 10,
    "SI": 11,
    "DOB": 11,
    "SI#": 0,
}

_INTL_ROOT_TO_PC: dict[str, int] = {
    "C": 0,
    "C#": 1,
    "DB": 1,
    "D": 2,
    "D#": 3,
    "EB": 3,
    "E": 4,
    "FB": 4,
    "E#": 5,
    "F": 5,
    "F#": 6,
    "GB": 6,
    "G": 7,
    "G#": 8,
    "AB": 8,
    "A": 9,
    "A#": 10,
    "BB": 10,
    "B": 11,
    "CB": 11,
    "B#": 0,
}

_ITALIAN_SHARPS = ["DO", "DO#", "RE", "RE#", "MI", "FA", "FA#", "SOL", "SOL#", "LA", "LA#", "SI"]
_ITALIAN_FLATS = ["DO", "REb", "RE", "MIb", "MI", "FA", "SOLb", "SOL", "LAb", "LA", "SIb", "SI"]

_INTL_SHARPS = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
_INTL_FLATS = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]

# Tonalità maggiori e minori che teoricamente usano bemolli (circolo delle quinte)
# Major flats: FA(5), SIb(10), MIb(3), LAb(8), REb(1), SOLb(6)
_FLAT_MAJOR_PCS = {1, 3, 5, 6, 8, 10}
# Minor flats: REm(2), SOLm(7), DOm(0), FAm(5), SIbm(10), MIbm(3)
_FLAT_MINOR_PCS = {0, 2, 3, 5, 7, 10}

# Qualità e tensioni valide dopo la radice dell'accordo
_SUFFIX_PATTERN = (
    r"(?:"
    r"maj|min|dim|aug|sus|add|m|M|"
    r"[0-9]{1,2}|"
    r"[+\-°ø]|"
    r"/[0-9]{1,2}|"
    r"\([#b+\-0-9a-zA-Z]+\)"
    r")*"
)

# Nota singola italiana (SOL prima di SI/LA/ecc. per evitare match parziali)
# Richiede la radice in MAIUSCOLO o Capitalized (es. DO, Do, SOL, Sol), mai tutta minuscola
_IT_NOTE = r"(?:SOL|Sol|DO|Do|RE|Re|MI|Mi|FA|Fa|LA|La|SI|Si)[#b]?"
_INTL_NOTE = r"[A-G][#b]?"

_IT_CHORD_RE = re.compile(
    rf"^(?P<prefix>[\(\[\|]*)"
    rf"(?P<root>{_IT_NOTE})"
    rf"(?P<suffix>{_SUFFIX_PATTERN})"
    rf"(?:/(?P<bass>{_IT_NOTE}))?"
    rf"(?P<trailing>[\)\]\|\.,;:\*]*)$"
)

_INTL_CHORD_RE = re.compile(
    rf"^(?P<prefix>[\(\[\|]*)"
    rf"(?P<root>{_INTL_NOTE})"
    rf"(?P<suffix>{_SUFFIX_PATTERN})"
    rf"(?:/(?P<bass>{_INTL_NOTE}))?"
    rf"(?P<trailing>[\)\]\|\.,;:\*]*)$"
)

# Token neutri ammessi su una riga di accordi (ripetizioni, stanghette, pause)
_NEUTRAL_TOKEN_RE = re.compile(
    r"^(?:\|+|\.+|-+|/+|\*+|x\d+|\(\s*x\d+\s*\)|N\.?C\.?|\(rit\.?\)|\(2x\)|\(4x\))$",
    re.IGNORECASE,
)

# Regex per riconoscere la tonalità (es. "SOL", "MIm", "FA#", "SIb", "LA minore", "F#m")
_KEY_RE = re.compile(
    rf"^\s*(?P<root>{_IT_NOTE}|{_INTL_NOTE})\s*(?P<minor>m|min|minore|-)?\s*$"
)

# Token non-spazio con la sua posizione esatta nella riga
_TOKEN_SPAN_RE = re.compile(r"\S+")


def _root_to_pc(root: str) -> tuple[int, bool]:
    """Converte una radice in `(pitch_class, is_italian)`."""
    upper = root.upper()
    if upper in _ITALIAN_ROOT_TO_PC:
        return _ITALIAN_ROOT_TO_PC[upper], True
    if upper in _INTL_ROOT_TO_PC:
        return _INTL_ROOT_TO_PC[upper], False
    raise TransposeError(f"Nota radice non riconosciuta: '{root}'")


def _format_note(pc: int, *, is_italian: bool, use_flats: bool, capitalized: bool = False) -> str:
    """Formatta una pitch class (0..11) nel nome della nota secondo stile e alterazione."""
    idx = pc % 12
    if is_italian:
        note = _ITALIAN_FLATS[idx] if use_flats else _ITALIAN_SHARPS[idx]
        if capitalized:
            # Mantiene la prima lettera maiuscola e il resto minuscolo (es. "Sol", "Reb")
            return note[0].upper() + note[1:].lower()
        return note
    return _INTL_FLATS[idx] if use_flats else _INTL_SHARPS[idx]


def parse_key(key_str: str) -> tuple[int, bool, bool]:
    """Interpreta una tonalità e restituisce `(pitch_class, is_minor, is_italian)`."""
    match = _KEY_RE.match(key_str.strip())
    if not match:
        raise TransposeError(
            f"Tonalità non valida: '{key_str}'. Esempi validi: DO, SOL, RE, MIm, FA#, SIb, C, Am."
        )
    root = match.group("root")
    is_minor = bool(match.group("minor"))
    pc, is_italian = _root_to_pc(root)
    return pc, is_minor, is_italian


def should_use_flats_for_key(pc: int, *, is_minor: bool = False) -> bool:
    """Determina secondo la teoria musicale se una tonalità usa bemolli o diesis."""
    return (pc % 12) in (_FLAT_MINOR_PCS if is_minor else _FLAT_MAJOR_PCS)


def compute_semitones_between_keys(from_key: str, to_key: str) -> int:
    """Calcola la distanza minima in semitoni (tra -5 e +6) da `from_key` a `to_key`."""
    from_pc, _, _ = parse_key(from_key)
    to_pc, _, _ = parse_key(to_key)
    diff = (to_pc - from_pc) % 12
    if diff > 6:
        diff -= 12
    return diff


def transpose_key(
    key_str: str,
    semitones: int,
    *,
    prefer_flats: Optional[bool] = None,
) -> str:
    """Traspone il nome di una tonalità (es. `'RE'` +2 -> `'MI'`, `'SOL'` -2 -> `'FA'`)."""
    pc, is_minor, is_italian = parse_key(key_str)
    new_pc = (pc + semitones) % 12
    use_flats = (
        prefer_flats
        if prefer_flats is not None
        else should_use_flats_for_key(new_pc, is_minor=is_minor)
    )
    note = _format_note(new_pc, is_italian=is_italian, use_flats=use_flats)
    return f"{note}m" if is_minor else note


def _match_chord_token(token: str) -> Optional[tuple[re.Match[str], bool]]:
    """Verifica se un token è un accordo valido (prima italiano, poi internazionale)."""
    m_it = _IT_CHORD_RE.match(token)
    if m_it is not None:
        return m_it, True

    m_intl = _INTL_CHORD_RE.match(token)
    if m_intl is not None:
        return m_intl, False

    return None


def is_chord_line(line: str) -> bool:
    """Determina in modo affidabile se una riga contiene accordi e non testo cantato."""
    tokens = line.split()
    if not tokens:
        return False

    chord_count = 0
    for token in tokens:
        if _NEUTRAL_TOKEN_RE.match(token):
            continue
        if _match_chord_token(token) is None:
            return False
        chord_count += 1

    if chord_count == 0:
        return False

    # Evita falsi positivi su singole lettere ambigue come "E" o "A" isolate senza spazi iniziali
    if len(tokens) == 1 and tokens[0] in ("E", "A") and not line.startswith(" "):
        return False

    return True


def transpose_chord_token(
    token: str,
    semitones: int,
    *,
    use_flats: bool = False,
) -> str:
    """Traspone un singolo token accordo preservando prefissi, suffissi e rivolti."""
    matched = _match_chord_token(token)
    if matched is None:
        return token

    m, is_italian = matched
    prefix = m.group("prefix") or ""
    root = m.group("root")
    suffix = m.group("suffix") or ""
    bass = m.group("bass")
    trailing = m.group("trailing") or ""

    # Preserva eventuale capitalizzazione "Do"/"Sol" se l'originale non era tutto maiuscolo
    root_letters = root.rstrip("#b")
    capitalized = is_italian and len(root_letters) >= 2 and root_letters[1:].islower()

    root_pc, _ = _root_to_pc(root)
    new_root = _format_note(
        root_pc + semitones,
        is_italian=is_italian,
        use_flats=use_flats,
        capitalized=capitalized,
    )

    bass_part = ""
    if bass:
        bass_letters = bass.rstrip("#b")
        bass_cap = is_italian and len(bass_letters) >= 2 and bass_letters[1:].islower()
        bass_pc, _ = _root_to_pc(bass)
        new_bass = _format_note(
            bass_pc + semitones,
            is_italian=is_italian,
            use_flats=use_flats,
            capitalized=bass_cap,
        )
        bass_part = f"/{new_bass}"

    return f"{prefix}{new_root}{suffix}{bass_part}{trailing}"


def transpose_chord_line(
    line: str,
    semitones: int,
    *,
    use_flats: bool = False,
) -> str:
    """Traspone una riga di accordi mantenendo ogni accordo alla sua colonna originale.

    Quando un accordo cambia lunghezza (es. `RE` -> `MIb` oppure `FA#m7` -> `SOLm7`),
    gli spazi tra un accordo e il successivo vengono compensati automaticamente
    così che gli accordi successivi rimangano allineati sulle stesse sillabe del testo.
    Garantisce comunque almeno 1 spazio tra due accordi adiacenti.
    """
    if semitones % 12 == 0 or not is_chord_line(line):
        return line

    out_parts: list[str] = []
    cursor = 0

    for idx, match in enumerate(_TOKEN_SPAN_RE.finditer(line)):
        orig_start = match.start()
        token = match.group(0)
        transposed = (
            token
            if _NEUTRAL_TOKEN_RE.match(token)
            else transpose_chord_token(token, semitones, use_flats=use_flats)
        )

        if idx == 0:
            spaces = orig_start
        else:
            # Prova a mantenere esattamente la colonna iniziale originale `orig_start`,
            # garantendo almeno 1 spazio di separazione dall'accordo precedente.
            spaces = max(1, orig_start - cursor)

        out_parts.append(" " * spaces)
        out_parts.append(transposed)
        cursor += spaces + len(transposed)

    # Preserva eventuali spazi finali se presenti
    trailing_spaces = len(line) - len(line.rstrip(" "))
    if trailing_spaces > 0:
        out_parts.append(" " * trailing_spaces)

    return "".join(out_parts)


def transpose_song(
    song: Song,
    semitones: int,
    *,
    prefer_flats: Optional[bool] = None,
) -> Song:
    """Traspone tutti gli accordi e la tonalità di un `Song` di `semitones` semitoni.

    Args:
        song: Brano originale.
        semitones: Intervallo di trasposizione in semitoni (es. +2, -3).
        prefer_flats: Forza bemolli (True) o diesis (False); se None sceglie
            automaticamente in base alla teoria musicale della tonalità target.

    Returns:
        Nuovo oggetto `Song` trasposto, con allineamento orizzontale preservato.
    """
    if semitones % 12 == 0:
        return song

    new_tonalita: Optional[str] = song.tonalita
    original_tonalita = song.original_tonalita or song.tonalita

    if prefer_flats is not None:
        use_flats = prefer_flats
    elif song.tonalita:
        try:
            pc, is_minor, _ = parse_key(song.tonalita)
            use_flats = should_use_flats_for_key(pc + semitones, is_minor=is_minor)
        except TransposeError:
            use_flats = semitones < 0
    else:
        use_flats = semitones < 0

    if song.tonalita:
        try:
            new_tonalita = transpose_key(
                song.tonalita, semitones, prefer_flats=use_flats
            )
        except TransposeError:
            new_tonalita = song.tonalita

    new_blocks: list[SongBlock] = []
    for block in song.blocks:
        new_lines: list[SongLine] = []
        for line in block.lines:
            if line.kind is LineKind.CONTENT and is_chord_line(line.text):
                transposed_text = transpose_chord_line(
                    line.text, semitones, use_flats=use_flats
                )
                new_lines.append(
                    SongLine(
                        text=transposed_text,
                        kind=LineKind.CONTENT,
                        raw_text=transposed_text,
                    )
                )
            else:
                new_lines.append(line)
        new_blocks.append(SongBlock(title=block.title, lines=new_lines))

    return Song(
        title=song.title,
        artist=song.artist,
        url=song.url,
        tonalita=new_tonalita,
        capo=song.capo,
        blocks=new_blocks,
        original_tonalita=original_tonalita,
        transpose_semitones=song.transpose_semitones + semitones,
    )
