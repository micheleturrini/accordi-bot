"""Renderer DOCX con preservazione letterale degli spazi e vincolo singola facciata."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Optional

from docx import Document
from docx.enum.section import WD_ORIENT, WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from accordi_bot.models import LineKind, Song
from accordi_bot.renderers.alignment import (
    RenderResult,
    USABLE_WIDTH_PT,
    compute_single_page_layout,
    verify_line_fidelity,
)

DOCX_MONO_FONT = "Courier New"
DOCX_BASE_FONT_PT = 11.0
DOCX_MIN_FONT_PT = 9.0


def _disable_document_hyphenation(doc: Document) -> None:
    """Disattiva la sillabazione automatica a livello di documento Word."""
    settings = doc.settings.element
    for existing in settings.findall(qn("w:autoHyphenation")):
        settings.remove(existing)
    auto_hyph = OxmlElement("w:autoHyphenation")
    auto_hyph.set(qn("w:val"), "0")
    settings.append(auto_hyph)


def _suppress_paragraph_hyphenation(paragraph) -> None:
    """Disattiva la sillabazione automatica sul singolo paragrafo."""
    p_pr = paragraph._p.get_or_add_pPr()
    if p_pr.find(qn("w:suppressAutoHyphens")) is None:
        suppress = OxmlElement("w:suppressAutoHyphens")
        suppress.set(qn("w:val"), "1")
        p_pr.append(suppress)


def _configure_section_page(section) -> None:
    """Imposta formato A4 verticale e margini 2 cm su tutti i lati."""
    section.orientation = WD_ORIENT.PORTRAIT
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2.0)
    section.bottom_margin = Cm(2.0)
    section.left_margin = Cm(2.0)
    section.right_margin = Cm(2.0)


def _set_section_two_columns(section) -> None:
    """Abilita 2 colonne native di Word sulla sezione (senza tabelle) con linea separatrice."""
    sect_pr = section._sectPr
    for existing in sect_pr.findall(qn("w:cols")):
        sect_pr.remove(existing)
    cols = OxmlElement("w:cols")
    cols.set(qn("w:num"), "2")
    cols.set(qn("w:space"), "280")  # ~5 mm (280 twips = 14 pt)
    cols.set(qn("w:sep"), "1")
    sect_pr.append(cols)


def _set_run_font(
    run,
    font_name: str,
    size_pt: float,
    *,
    bold: bool = False,
    italic: bool = False,
    small_caps: bool = False,
) -> None:
    """Imposta font, dimensione e stile su un run DOCX in modo coerente su tutti gli script."""
    run.font.name = font_name
    run.font.size = Pt(size_pt)
    run.font.bold = bold
    run.font.italic = italic
    run.font.small_caps = small_caps
    run.font.color.rgb = RGBColor(0x00, 0x00, 0x00)

    r_pr = run._r.get_or_add_rPr()
    r_fonts = r_pr.find(qn("w:rFonts"))
    if r_fonts is None:
        r_fonts = OxmlElement("w:rFonts")
        r_pr.insert(0, r_fonts)
    r_fonts.set(qn("w:ascii"), font_name)
    r_fonts.set(qn("w:hAnsi"), font_name)
    r_fonts.set(qn("w:cs"), font_name)
    r_fonts.set(qn("w:eastAsia"), font_name)


def _add_preserved_text_run(paragraph, text: str, font_name: str, size_pt: float) -> None:
    """Aggiunge un run con `xml:space="preserve"` per garantire spazi letterali esatti."""
    run = paragraph.add_run(text)
    _set_run_font(run, font_name, size_pt)
    for t_el in run._r.findall(qn("w:t")):
        t_el.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")


def _extract_docx_content_lines(
    docx_path: Path,
    content_paragraph_indices: list[int],
) -> list[str]:
    """Rilegge il file DOCX salvato ed estrae le righe di contenuto ai rispettivi indici."""
    reopened = Document(str(docx_path))
    extracted: list[str] = []
    for idx in content_paragraph_indices:
        if 0 <= idx < len(reopened.paragraphs):
            extracted.append(reopened.paragraphs[idx].text)
    return extracted


def render_docx(
    song: Song,
    output_path: Path,
    *,
    generated_on: Optional[date] = None,
) -> RenderResult:
    """Genera un file DOCX stampabile preservando l'allineamento e il vincolo 1 facciata.

    Specifiche applicate:
    - Pagina A4 verticale, margini 2 cm su tutti i lati, nessuna sillabazione.
    - Titolo 18pt bold centrato, Artista 12pt corsivo centrato, Tonalità/Capo 10pt centrato.
    - Blocco accordi/testo in Courier New, una riga per paragrafo, nessuna tabella.
    - Salvo brani eccezionalmente lunghi, impagina su 1 singola facciata (passando
      a 2 colonne native di Word se necessario per mantenere ottima leggibilità).
    - Piè di pagina con URL di origine, data di generazione e "uso personale".
    """
    gen_date = generated_on or date.today()
    max_chars = song.max_line_length()
    total_lines = sum(
        len(block.lines) + (1 if block.title else 0) for block in song.blocks
    )
    meta_present = bool(song.tonalita or song.capo)
    usable_body_height_pt = 640.0 if meta_present else 655.0

    layout = compute_single_page_layout(
        total_lines,
        max_chars,
        usable_width_pt=USABLE_WIDTH_PT,
        usable_body_height_pt=usable_body_height_pt,
        base_pt=DOCX_BASE_FONT_PT,
        preferred_min_pt=DOCX_MIN_FONT_PT,
        char_width_ratio=0.600,  # Rapporto esatto di Courier New
    )
    font_size_pt = layout.font_size_pt

    doc = Document()
    _disable_document_hyphenation(doc)

    # Configurazione pagina A4 verticale con margini 2 cm
    header_section = doc.sections[0]
    _configure_section_page(header_section)

    # Intestazione del brano: Titolo (18pt bold centrato)
    p_title = doc.add_paragraph()
    p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_title.paragraph_format.space_before = Pt(0)
    p_title.paragraph_format.space_after = Pt(2)
    _suppress_paragraph_hyphenation(p_title)
    r_title = p_title.add_run(song.title)
    _set_run_font(r_title, DOCX_MONO_FONT, 18.0, bold=True)

    # Artista (12pt corsivo centrato)
    p_artist = doc.add_paragraph()
    p_artist.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_artist.paragraph_format.space_before = Pt(0)
    p_artist.paragraph_format.space_after = Pt(3)
    _suppress_paragraph_hyphenation(p_artist)
    r_artist = p_artist.add_run(song.artist)
    _set_run_font(r_artist, DOCX_MONO_FONT, 12.0, italic=True)

    # Metadati musicali: Tonalità / Trasposizione / Capotasto (10pt centrato)
    meta_parts: list[str] = []
    if song.tonalita:
        if song.transpose_semitones != 0 and song.original_tonalita:
            sign = "+" if song.transpose_semitones > 0 else ""
            meta_parts.append(
                f"Tonalità: {song.tonalita} "
                f"(trasposta {sign}{song.transpose_semitones} da {song.original_tonalita})"
            )
        else:
            meta_parts.append(f"Tonalità: {song.tonalita}")
    elif song.transpose_semitones != 0:
        sign = "+" if song.transpose_semitones > 0 else ""
        meta_parts.append(f"Trasposta: {sign}{song.transpose_semitones} semitoni")
    if song.capo:
        meta_parts.append(f"Capotasto: {song.capo}")

    if meta_parts:
        p_meta = doc.add_paragraph()
        p_meta.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_meta.paragraph_format.space_before = Pt(0)
        p_meta.paragraph_format.space_after = Pt(8)
        _suppress_paragraph_hyphenation(p_meta)
        r_meta = p_meta.add_run("  •  ".join(meta_parts))
        _set_run_font(r_meta, DOCX_MONO_FONT, 10.0)
    else:
        p_artist.paragraph_format.space_after = Pt(8)

    # Se servono 2 colonne per stare in 1 singola facciata, aggiunge sezione continua a 2 colonne
    if layout.columns == 2:
        body_section = doc.add_section(WD_SECTION.CONTINUOUS)
        _configure_section_page(body_section)
        _set_section_two_columns(body_section)
        body_section.footer.is_linked_to_previous = True

    # Traccia gli indici dei paragrafi CONTENT per la verifica post-salvataggio
    content_paragraph_indices: list[int] = []
    line_spacing_val = 1.0 if layout.line_spacing <= 1.15 else 1.05

    for block_idx, block in enumerate(song.blocks):
        if block.title:
            p_block = doc.add_paragraph()
            p_block.alignment = WD_ALIGN_PARAGRAPH.LEFT
            p_block.paragraph_format.space_before = Pt(8 if block_idx > 0 else 2)
            p_block.paragraph_format.space_after = Pt(2)
            p_block.paragraph_format.keep_with_next = True
            _suppress_paragraph_hyphenation(p_block)
            r_block = p_block.add_run(block.title)
            _set_run_font(
                r_block, DOCX_MONO_FONT, min(font_size_pt + 1.0, 12.0), bold=True, small_caps=True
            )

        for line in block.lines:
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT
            p.paragraph_format.left_indent = Cm(0)
            p.paragraph_format.right_indent = Cm(0)
            p.paragraph_format.first_line_indent = Cm(0)
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = line_spacing_val
            _suppress_paragraph_hyphenation(p)

            if line.kind is LineKind.SECTION_HEADER:
                p.paragraph_format.space_before = Pt(4)
                p.paragraph_format.space_after = Pt(1)
                p.paragraph_format.keep_with_next = True
                r_sec = p.add_run(line.text)
                _set_run_font(r_sec, DOCX_MONO_FONT, font_size_pt, bold=True, small_caps=True)
            elif line.kind is LineKind.BLANK:
                r_blank = p.add_run("")
                _set_run_font(r_blank, DOCX_MONO_FONT, font_size_pt)
            else:
                content_paragraph_indices.append(len(doc.paragraphs) - 1)
                _add_preserved_text_run(p, line.text, DOCX_MONO_FONT, font_size_pt)

    # Piè di pagina: URL + data + "uso personale"
    footer = header_section.footer
    p_footer = footer.paragraphs[0]
    p_footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_footer.paragraph_format.space_before = Pt(0)
    p_footer.paragraph_format.space_after = Pt(0)
    footer_parts: list[str] = []
    if song.url:
        footer_parts.append(song.url)
    footer_parts.append(f"Generato il {gen_date.isoformat()}")
    footer_parts.append("uso personale")
    r_footer = p_footer.add_run("  |  ".join(footer_parts))
    _set_run_font(r_footer, DOCX_MONO_FONT, 8.0)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(output_path))

    # Verifica fedeltà degli spazi rileggendo il DOCX appena scritto
    expected_lines = song.all_content_lines()
    rendered_lines = _extract_docx_content_lines(output_path, content_paragraph_indices)
    warnings = verify_line_fidelity(expected_lines, rendered_lines, format_label="DOCX")

    return RenderResult(
        output_path=output_path.resolve(),
        font_size_pt=font_size_pt,
        max_line_chars=max_chars,
        columns=layout.columns,
        page_count=1 if layout.single_page else 2,
        warnings=warnings,
    )
