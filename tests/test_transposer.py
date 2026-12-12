"""Test unitari completi per il motore di trasposizione musicale."""

from __future__ import annotations

from pathlib import Path

import pytest

from accordi_bot.parser import parse_song_html
from accordi_bot.transposer import (
    TransposeError,
    compute_semitones_between_keys,
    is_chord_line,
    transpose_chord_line,
    transpose_chord_token,
    transpose_key,
    transpose_song,
)

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"


def test_chord_line_detection_never_touches_italian_lyrics() -> None:
    """Le righe di testo italiano non devono mai essere scambiate per accordi."""
    assert is_chord_line("SOL RE               DO/MI           RE") is True
    assert is_chord_line("       MIm  RE  DO7+  RE  MIm") is True
    assert is_chord_line("                     LA") is True
    assert is_chord_line("SOL RE/FA# MIm7 LA7 RE") is True
    assert is_chord_line("    C#m7   F#7/4   B/D#   E") is True

    assert is_chord_line("E di notte passare con lo sguardo") is False
    assert is_chord_line("la collina per scoprire") is False
    assert is_chord_line("ma nella mente tua non c'è") is False
    assert is_chord_line("Prima del tempo,") is False
    assert is_chord_line("E") is False
    assert is_chord_line("") is False


def test_transpose_single_chords_italian_and_international() -> None:
    """Verifica trasposizione di radici, qualità, rivolti e intervalli numerici."""
    # Wrap-around cromatico
    assert transpose_chord_token("SI", 1, use_flats=False) == "DO"
    assert transpose_chord_token("DO", -1, use_flats=False) == "SI"

    # Rivolti (slash chord: traspone sia radice che basso)
    assert transpose_chord_token("RE/FA#", 2, use_flats=False) == "MI/SOL#"
    assert transpose_chord_token("DO/MI", 3, use_flats=True) == "MIb/SOL"

    # Intervalli numerici (LA7/4: il 4 NON è una nota al basso!)
    assert transpose_chord_token("LA7/4", 2, use_flats=False) == "SI7/4"
    assert transpose_chord_token("LA7/4", 1, use_flats=True) == "SIb7/4"

    # Estensioni complesse
    assert transpose_chord_token("DO7+", 2, use_flats=False) == "RE7+"
    assert transpose_chord_token("FA#m7", 3, use_flats=True) == "LAm7"
    assert transpose_chord_token("SOLsus4", -2, use_flats=True) == "FAsus4"

    # Notazione internazionale
    assert transpose_chord_token("F#m7", 2, use_flats=False) == "G#m7"
    assert transpose_chord_token("D/F#", 3, use_flats=True) == "F/A"


def test_enharmonic_spelling_follows_circle_of_fifths() -> None:
    """In tonalità con bemolli (FA, SIb) usa bemolli; in tonalità con diesis (SOL, RE, LA) usa diesis."""
    # RE -> FA (+3): tonalità di FA usa SIb (non LA#)
    assert transpose_key("RE", 3) == "FA"
    assert compute_semitones_between_keys("RE", "FA") == 3
    assert compute_semitones_between_keys("RE", "DO") == -2

    with pytest.raises(TransposeError):
        compute_semitones_between_keys("RE", "XYZ")


def test_transpose_chord_line_preserves_column_alignment() -> None:
    """Quando un accordo cambia lunghezza, gli spazi vengono compensati per mantenere la colonna."""
    # "DO/MI" parte a colonna 21, "RE" parte a colonna 37
    orig = "SOL RE               DO/MI           RE"
    assert orig.index("DO/MI") == 21
    assert orig.index("RE", 20) == 37

    # +1 semitono in bemolli: SOL->LAb (len 3), RE->MIb (len 3, +1 car!), DO/MI->REb/FA (len 6, +1 car!)
    transposed = transpose_chord_line(orig, 1, use_flats=True)
    assert transposed.index("REb/FA") == 21
    assert transposed.index("MIb", 25) == 37


def test_transpose_full_fixture_song_verbum_panis() -> None:
    """Verifica trasposizione end-to-end su fixtures/brano1.html (SOL -> LA, +2 semitoni)."""
    html = (FIXTURES_DIR / "brano1.html").read_text(encoding="utf-8")
    song = parse_song_html(html)
    assert song.tonalita == "SOL"

    transposed = transpose_song(song, 2)
    assert transposed.tonalita == "LA"
    assert transposed.original_tonalita == "SOL"
    assert transposed.transpose_semitones == 2

    lines = transposed.all_content_lines()
    # Prima riga di accordi: "       MIm  RE  MIm  RE " -> "       FA#m MI  FA#m MI "
    assert lines[0].startswith("       FA#m")
    assert "MI" in lines[0]

    # Le righe di testo devono rimanere IDENTICHE al 100%
    orig_lines = song.all_content_lines()
    for orig_line, new_line in zip(orig_lines, lines):
        if not is_chord_line(orig_line):
            assert new_line == orig_line
