"""Test di fedeltà dell'allineamento orizzontale (spazi esatti) per DOCX e PDF."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn
from pypdf import PdfReader

from accordi_bot.models import LineKind, Song, SongBlock, SongLine
from accordi_bot.renderers.alignment import compute_monospace_font_size, compute_single_page_layout
from accordi_bot.renderers.docx_renderer import render_docx
from accordi_bot.renderers.pdf_renderer import render_pdf


def _sample_aligned_song() -> Song:
    """Costruisce un brano di test con sequenze di spazi note e verificabili."""
    raw_lines = [
        ("Intro", LineKind.SECTION_HEADER),
        ("       MIm  RE  MIm  RE ", LineKind.CONTENT),
        ("    SOL         RE/FA# DO           RE4 RE", LineKind.CONTENT),
        ("e chiunque mangerà     non avrà più fa--me", LineKind.CONTENT),
        ("", LineKind.BLANK),
        ("                                           DO    RE", LineKind.CONTENT),
        ("Verbum caro factum est verbum panis factum est", LineKind.CONTENT),
    ]
    song_lines = [
        SongLine(text=text, kind=kind, raw_text=text) for text, kind in raw_lines
    ]
    return Song(
        title="Test Allineamento",
        artist="Artista Test",
        url="https://www.accordiespartiti.it/accordi/test/test-allineamento/",
        tonalita="SOL",
        capo=None,
        blocks=[SongBlock(title=None, lines=song_lines)],
    )


def test_font_scaling_avoids_line_wrapping() -> None:
    """Righe lunghe devono ridurre il font proporzionalmente fino a un minimo di 9.0pt."""
    assert compute_monospace_font_size(50, base_pt=11.0, min_pt=9.0) == 11.0
    scaled = compute_monospace_font_size(80, base_pt=11.0, min_pt=9.0)
    assert 9.0 <= scaled < 11.0
    assert compute_monospace_font_size(140, base_pt=11.0, min_pt=9.0) == 9.0


def test_docx_preserves_exact_spaces_and_formatting(tmp_path: Path) -> None:
    """Il DOCX generato deve preservare al carattere ogni spazio e non usare tabelle."""
    song = _sample_aligned_song()
    out_docx = tmp_path / "aligned.docx"

    result = render_docx(song, out_docx, generated_on=date(2026, 12, 12))
    assert result.warnings == []
    assert out_docx.is_file()

    doc = Document(str(out_docx))
    # Nessuna tabella usata per simulare l'allineamento
    assert len(doc.tables) == 0

    # Sillabazione automatica disabilitata
    auto_hyph = doc.settings.element.find(qn("w:autoHyphenation"))
    assert auto_hyph is not None
    assert auto_hyph.get(qn("w:val")) == "0"

    # Ogni riga di contenuto deve comparire con la sequenza ESATTA di spazi
    paragraph_texts = [p.text for p in doc.paragraphs]
    for expected in song.all_content_lines():
        assert expected in paragraph_texts


def test_pdf_preserves_exact_spaces_and_single_lines(tmp_path: Path) -> None:
    """Il PDF generato deve contenere le righe con la stessa sequenza di spazi senza spezzarle."""
    song = _sample_aligned_song()
    out_pdf = tmp_path / "aligned.pdf"

    result = render_pdf(song, out_pdf, generated_on=date(2026, 12, 12))
    assert result.warnings == []
    assert out_pdf.is_file()

    reader = PdfReader(str(out_pdf))
    assert len(reader.pages) == 1
    extracted_text = reader.pages[0].extract_text() or ""

    # Verifica che nessuna riga sia stata spezzata e che gli accenti italiani siano intatti
    assert "e chiunque mangerà" in extracted_text
    assert "non avrà più fa--me" in extracted_text
    assert "MIm  RE  MIm  RE" in extracted_text
    assert "SOL         RE/FA# DO           RE4 RE" in extracted_text


def test_single_page_layout_uses_two_columns_for_medium_songs(tmp_path: Path) -> None:
    """Un brano da ~96 righe e ~45 car./riga deve stare su 1 sola facciata a 2 colonne."""
    lines: list[SongLine] = []
    for i in range(48):
        chords = f"    SOL         RE/FA# DO      RE4"
        lyric = f"Riga di testo numero {i + 1:02d} allineata bene"
        lines.append(SongLine(text=chords, kind=LineKind.CONTENT, raw_text=chords))
        lines.append(SongLine(text=lyric, kind=LineKind.CONTENT, raw_text=lyric))

    song = Song(
        title="Brano Medio",
        artist="Artista Test",
        url="https://www.accordiespartiti.it/accordi/test/medio/",
        tonalita="SOL",
        blocks=[SongBlock(title=None, lines=lines)],
    )
    out_pdf = tmp_path / "single_page_two_col.pdf"
    res = render_pdf(song, out_pdf, generated_on=date(2026, 12, 12))

    assert res.warnings == []
    assert res.columns == 2
    assert res.page_count == 1
    assert len(PdfReader(str(out_pdf)).pages) == 1


def test_exceptionally_long_song_falls_back_to_multipage() -> None:
    """Solo un brano eccezionalmente lungo deve andare su più pagine."""
    layout = compute_single_page_layout(total_lines=240, max_chars=55)
    assert layout.single_page is False
    assert layout.columns == 1
    assert layout.font_size_pt >= 9.0
