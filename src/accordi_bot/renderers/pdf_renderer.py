"""Renderer PDF stampabile in bianco e nero con ReportLab e vincolo singola facciata."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Optional

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas as rl_canvas

from accordi_bot.models import LineKind, Song
from accordi_bot.renderers.alignment import (
    RenderResult,
    TWO_COL_GUTTER_PT,
    compute_single_page_layout,
    verify_line_fidelity,
)

PDF_BASE_FONT_PT = 10.5
PDF_MIN_FONT_PT = 9.0
MARGIN_PT = 2.0 * cm

# Percorsi tipici di DejaVu Sans Mono su Linux/macOS/Windows per pieno supporto accenti italiani
_DEJAVU_CANDIDATE_DIRS = [
    Path("/usr/share/fonts/truetype/dejavu"),
    Path("/usr/share/fonts/dejavu"),
    Path("/usr/local/share/fonts"),
    Path("/Library/Fonts"),
    Path("C:/Windows/Fonts"),
]


@dataclass(frozen=True)
class _FontFamily:
    regular: str
    bold: str
    italic: str
    char_width_ratio: float


def _register_monospace_fonts() -> _FontFamily:
    """Registra DejaVu Sans Mono TTF se disponibile, altrimenti usa Courier built-in."""
    registered = set(pdfmetrics.getRegisteredFontNames())
    if {
        "DejaVuSansMono",
        "DejaVuSansMono-Bold",
        "DejaVuSansMono-Oblique",
    }.issubset(registered):
        ratio = pdfmetrics.stringWidth("M", "DejaVuSansMono", 1.0)
        return _FontFamily(
            regular="DejaVuSansMono",
            bold="DejaVuSansMono-Bold",
            italic="DejaVuSansMono-Oblique",
            char_width_ratio=ratio,
        )

    for directory in _DEJAVU_CANDIDATE_DIRS:
        reg_path = directory / "DejaVuSansMono.ttf"
        bold_path = directory / "DejaVuSansMono-Bold.ttf"
        obl_path = directory / "DejaVuSansMono-Oblique.ttf"
        if reg_path.is_file() and bold_path.is_file() and obl_path.is_file():
            pdfmetrics.registerFont(TTFont("DejaVuSansMono", str(reg_path)))
            pdfmetrics.registerFont(TTFont("DejaVuSansMono-Bold", str(bold_path)))
            pdfmetrics.registerFont(TTFont("DejaVuSansMono-Oblique", str(obl_path)))
            ratio = pdfmetrics.stringWidth("M", "DejaVuSansMono", 1.0)
            return _FontFamily(
                regular="DejaVuSansMono",
                bold="DejaVuSansMono-Bold",
                italic="DejaVuSansMono-Oblique",
                char_width_ratio=ratio,
            )

    # Fallback garantito su qualsiasi piattaforma: Courier Type1 nativo PDF
    ratio = pdfmetrics.stringWidth("M", "Courier", 1.0)
    return _FontFamily(
        regular="Courier",
        bold="Courier-Bold",
        italic="Courier-Oblique",
        char_width_ratio=ratio,
    )


@dataclass(frozen=True)
class _RenderItem:
    kind: str  # "block_title" | "section_header" | "content" | "blank"
    text: str


def _item_weight(item: _RenderItem) -> float:
    """Altezza relativa dell'elemento in unità di `line_height_pt`."""
    if item.kind == "block_title":
        return 1.6
    if item.kind == "section_header":
        return 1.35
    return 1.0


def _draw_running_header(
    c: rl_canvas.Canvas,
    song: Song,
    fonts: _FontFamily,
    page_width: float,
    page_height: float,
    page_num: int,
) -> float:
    """Disegna l'intestazione in testa alla pagina e restituisce la Y iniziale del corpo."""
    c.setFillColor(colors.black)
    c.setStrokeColor(colors.black)

    if page_num == 1:
        y = page_height - MARGIN_PT
        # Titolo: 18pt bold centrato
        c.setFont(fonts.bold, 18.0)
        c.drawCentredString(page_width / 2.0, y - 14.0, song.title)
        y -= 23.0

        # Artista: 12pt corsivo centrato
        c.setFont(fonts.italic, 12.0)
        c.drawCentredString(page_width / 2.0, y - 10.0, song.artist)
        y -= 17.0

        # Tonalità / Trasposizione / Capotasto: 10pt centrato (se presenti)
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
            c.setFont(fonts.regular, 10.0)
            c.drawCentredString(page_width / 2.0, y - 8.0, "  •  ".join(meta_parts))
            y -= 15.0

        # Linea sottile B&W di separazione
        c.setLineWidth(0.5)
        c.line(MARGIN_PT, y, page_width - MARGIN_PT, y)
        return y - 12.0

    # Pagine successive (solo per brani eccezionalmente lunghi)
    y = page_height - MARGIN_PT + 6.0
    c.setFont(fonts.bold, 9.0)
    c.drawString(MARGIN_PT, y, f"{song.title} — {song.artist}")
    c.setLineWidth(0.4)
    c.line(MARGIN_PT, y - 4.0, page_width - MARGIN_PT, y - 4.0)
    return page_height - MARGIN_PT - 14.0


def _draw_footer(
    c: rl_canvas.Canvas,
    song: Song,
    fonts: _FontFamily,
    page_width: float,
    gen_date: date,
    page_num: int,
    total_pages: int,
) -> None:
    """Disegna il piè di pagina in bianco e nero con URL, data, uso personale e numero pagina."""
    c.setFillColor(colors.black)
    c.setStrokeColor(colors.black)
    c.setLineWidth(0.4)

    footer_line_y = MARGIN_PT - 8.0
    c.line(MARGIN_PT, footer_line_y, page_width - MARGIN_PT, footer_line_y)

    c.setFont(fonts.regular, 7.5)
    page_label = f"Pag. {page_num}/{total_pages}"
    usable_footer_w = (page_width - 2 * MARGIN_PT) - pdfmetrics.stringWidth(
        page_label, fonts.regular, 7.5
    ) - 12.0

    suffix = f"{gen_date.isoformat()} | uso personale"
    if song.url:
        url_text = song.url
        candidate = f"{url_text} | {suffix}"
        if pdfmetrics.stringWidth(candidate, fonts.regular, 7.5) > usable_footer_w:
            while (
                len(url_text) > 10
                and pdfmetrics.stringWidth(f"{url_text}… | {suffix}", fonts.regular, 7.5)
                > usable_footer_w
            ):
                url_text = url_text[:-1]
            left_text = f"{url_text}… | {suffix}"
        else:
            left_text = candidate
    else:
        left_text = suffix

    text_y = MARGIN_PT - 18.0
    c.drawString(MARGIN_PT, text_y, left_text)
    c.drawRightString(page_width - MARGIN_PT, text_y, page_label)


def _split_into_two_columns(
    items: list[_RenderItem],
    max_col_height_pt: float,
    line_height_pt: float,
) -> tuple[list[_RenderItem], list[_RenderItem]]:
    """Divide le righe in 2 colonne scegliendo preferibilmente una riga vuota tra strofe."""
    total_weight = sum(_item_weight(it) for it in items)
    target_weight = total_weight / 2.0

    best_split = len(items) // 2
    best_score = float("inf")

    acc = 0.0
    for idx, item in enumerate(items):
        acc += _item_weight(item)
        left_h = acc * line_height_pt
        right_h = (total_weight - acc) * line_height_pt
        if left_h > max_col_height_pt or right_h > max_col_height_pt:
            continue

        # Preferisci spezzare su una riga vuota (fine strofa) o subito prima di una sezione
        is_clean_break = item.kind == "blank" or (
            idx + 1 < len(items) and items[idx + 1].kind in ("section_header", "block_title")
        )
        penalty = 0.0 if is_clean_break else 4.0
        score = abs(acc - target_weight) + penalty
        if score < best_score:
            best_score = score
            best_split = idx + 1

    left_col = items[:best_split]
    right_col = items[best_split:]

    # Rimuove eventuali righe vuote in cima alla seconda colonna per allineamento estetico
    while right_col and right_col[0].kind == "blank":
        right_col.pop(0)

    return left_col, right_col


def _draw_column_items(
    c: rl_canvas.Canvas,
    items: list[_RenderItem],
    *,
    x: float,
    start_y: float,
    fonts: _FontFamily,
    font_size_pt: float,
    line_height_pt: float,
    drawn_content_lines: list[str],
) -> None:
    """Disegna una sequenza di righe in una colonna senza mai applicare word-wrap."""
    y = start_y
    for item in items:
        if item.kind == "block_title":
            y -= line_height_pt * 0.3
            c.setFont(fonts.bold, min(font_size_pt + 1.0, 12.0))
            c.drawString(x, y, item.text)
            y -= line_height_pt * 1.3
        elif item.kind == "section_header":
            y -= line_height_pt * 0.2
            c.setFont(fonts.bold, font_size_pt)
            c.drawString(x, y, item.text)
            y -= line_height_pt * 1.15
        elif item.kind == "blank":
            y -= line_height_pt
        else:
            c.setFont(fonts.regular, font_size_pt)
            c.drawString(x, y, item.text)
            drawn_content_lines.append(item.text)
            y -= line_height_pt


def _paginate_items_multipage(
    items: list[_RenderItem],
    first_page_top: float,
    next_page_top: float,
    bottom_limit: float,
    line_height_pt: float,
) -> list[list[_RenderItem]]:
    """Suddivide in più pagine solo per brani eccezionalmente lunghi."""
    pages: list[list[_RenderItem]] = []
    current_page: list[_RenderItem] = []
    y = first_page_top

    for idx, item in enumerate(items):
        needed = _item_weight(item) * line_height_pt
        if item.kind in ("section_header", "block_title") and idx + 1 < len(items):
            needed += line_height_pt

        if y - needed < bottom_limit and current_page:
            pages.append(current_page)
            current_page = []
            y = next_page_top

        current_page.append(item)
        y -= _item_weight(item) * line_height_pt

    if current_page or not pages:
        pages.append(current_page)

    return pages


def render_pdf(
    song: Song,
    output_path: Path,
    *,
    generated_on: Optional[date] = None,
) -> RenderResult:
    """Genera un PDF A4 verticale B&W cercando sempre di stare in 1 singola facciata.

    Salvo brani eccezionalmente lunghi, il layout sceglie automaticamente la
    combinazione migliore tra 1 colonna o 2 colonne sulla stessa facciata,
    preservando integralmente spazi e allineamento senza mai spezzare una riga.
    """
    gen_date = generated_on or date.today()
    page_width, page_height = A4
    usable_width_pt = page_width - 2.0 * MARGIN_PT

    fonts = _register_monospace_fonts()
    max_chars = song.max_line_length()

    items: list[_RenderItem] = []
    for block in song.blocks:
        if block.title:
            items.append(_RenderItem(kind="block_title", text=block.title.upper()))
        for line in block.lines:
            if line.kind is LineKind.SECTION_HEADER:
                items.append(_RenderItem(kind="section_header", text=line.text.upper()))
            elif line.kind is LineKind.BLANK:
                items.append(_RenderItem(kind="blank", text=""))
            else:
                items.append(_RenderItem(kind="content", text=line.text))

    meta_present = bool(song.tonalita or song.capo)
    first_page_top = page_height - MARGIN_PT - (67.0 if meta_present else 52.0)
    next_page_top = page_height - MARGIN_PT - 14.0
    bottom_limit = MARGIN_PT + 2.0
    usable_body_height_pt = first_page_top - bottom_limit

    effective_lines = int(round(sum(_item_weight(it) for it in items)))
    layout = compute_single_page_layout(
        effective_lines,
        max_chars,
        usable_width_pt=usable_width_pt,
        usable_body_height_pt=usable_body_height_pt,
        base_pt=PDF_BASE_FONT_PT,
        preferred_min_pt=PDF_MIN_FONT_PT,
        char_width_ratio=fonts.char_width_ratio,
    )

    font_size_pt = layout.font_size_pt
    line_height_pt = font_size_pt * layout.line_spacing

    output_path.parent.mkdir(parents=True, exist_ok=True)
    c = rl_canvas.Canvas(str(output_path), pagesize=A4)
    c.setTitle(f"{song.title} - {song.artist}")
    c.setAuthor(song.artist)
    c.setSubject("Accordi per uso personale")

    drawn_content_lines: list[str] = []

    if layout.single_page and layout.columns == 2:
        total_pages = 1
        start_y = _draw_running_header(c, song, fonts, page_width, page_height, 1)
        left_items, right_items = _split_into_two_columns(
            items, usable_body_height_pt, line_height_pt
        )
        col_width = (usable_width_pt - TWO_COL_GUTTER_PT) / 2.0
        left_x = MARGIN_PT
        right_x = MARGIN_PT + col_width + TWO_COL_GUTTER_PT

        _draw_column_items(
            c,
            left_items,
            x=left_x,
            start_y=start_y,
            fonts=fonts,
            font_size_pt=font_size_pt,
            line_height_pt=line_height_pt,
            drawn_content_lines=drawn_content_lines,
        )
        _draw_column_items(
            c,
            right_items,
            x=right_x,
            start_y=start_y,
            fonts=fonts,
            font_size_pt=font_size_pt,
            line_height_pt=line_height_pt,
            drawn_content_lines=drawn_content_lines,
        )

        # Sottile linea verticale B&W separatrice tra le due colonne
        divider_x = MARGIN_PT + col_width + TWO_COL_GUTTER_PT / 2.0
        c.setStrokeColor(colors.black)
        c.setLineWidth(0.25)
        c.line(divider_x, start_y + 4.0, divider_x, bottom_limit)

        _draw_footer(c, song, fonts, page_width, gen_date, 1, 1)
        c.showPage()
    elif layout.single_page:
        total_pages = 1
        start_y = _draw_running_header(c, song, fonts, page_width, page_height, 1)
        _draw_column_items(
            c,
            items,
            x=MARGIN_PT,
            start_y=start_y,
            fonts=fonts,
            font_size_pt=font_size_pt,
            line_height_pt=line_height_pt,
            drawn_content_lines=drawn_content_lines,
        )
        _draw_footer(c, song, fonts, page_width, gen_date, 1, 1)
        c.showPage()
    else:
        pages = _paginate_items_multipage(
            items, first_page_top, next_page_top, bottom_limit, line_height_pt
        )
        total_pages = len(pages)
        for page_idx, page_items in enumerate(pages, start=1):
            start_y = _draw_running_header(
                c, song, fonts, page_width, page_height, page_idx
            )
            _draw_column_items(
                c,
                page_items,
                x=MARGIN_PT,
                start_y=start_y,
                fonts=fonts,
                font_size_pt=font_size_pt,
                line_height_pt=line_height_pt,
                drawn_content_lines=drawn_content_lines,
            )
            _draw_footer(c, song, fonts, page_width, gen_date, page_idx, total_pages)
            c.showPage()

    c.save()

    expected_lines = song.all_content_lines()
    warnings = verify_line_fidelity(expected_lines, drawn_content_lines, format_label="PDF")

    # Verifica larghezza effettiva rispetto alla colonna scelta
    if max_chars > 0:
        col_limit = (
            (usable_width_pt - TWO_COL_GUTTER_PT) / 2.0
            if layout.columns == 2
            else usable_width_pt
        )
        actual_max_width = max(
            pdfmetrics.stringWidth(line, fonts.regular, font_size_pt)
            for line in expected_lines
        )
        if actual_max_width > col_limit + 0.5:
            warnings.append(
                f"[PDF] La riga più lunga ({max_chars} caratteri) supera leggermente "
                f"la larghezza utile a {font_size_pt:.1f}pt (nessun a capo forzato)."
            )

    return RenderResult(
        output_path=output_path.resolve(),
        font_size_pt=font_size_pt,
        max_line_chars=max_chars,
        columns=layout.columns,
        page_count=total_pages,
        warnings=warnings,
    )
