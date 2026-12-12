"""Utilità per il calcolo del layout monospaziato (1 facciata) e verifica spazi."""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)

# Dimensioni pagina A4 verticale (210 x 297 mm) con margini 20 mm per lato
A4_WIDTH_MM = 210.0
A4_HEIGHT_MM = 297.0
MARGIN_MM = 20.0
MM_TO_PT = 72.0 / 25.4
USABLE_WIDTH_PT = (A4_WIDTH_MM - 2 * MARGIN_MM) * MM_TO_PT  # ~481.89 pt
USABLE_HEIGHT_PT = (A4_HEIGHT_MM - 2 * MARGIN_MM) * MM_TO_PT  # ~728.50 pt

# Rapporto larghezza glifo / dimensione font tipico per Courier New e DejaVu Sans Mono
DEFAULT_MONO_CHAR_WIDTH_RATIO = 0.602

# Spazio centrale (gutter) tra 2 colonne su una singola facciata (~5 mm)
TWO_COL_GUTTER_PT = 14.0

# Dimensione minima leggibile in stampa per forzare una singola facciata
SINGLE_PAGE_MIN_FONT_PT = 7.5


@dataclass(frozen=True)
class PageLayout:
    """Piano di impaginazione scelto per il brano."""

    columns: int
    font_size_pt: float
    line_spacing: float
    single_page: bool


@dataclass(frozen=True)
class RenderResult:
    """Esito della generazione di un file di output (DOCX o PDF)."""

    output_path: Path
    font_size_pt: float
    max_line_chars: int
    columns: int = 1
    page_count: int = 1
    warnings: list[str] = field(default_factory=list)


def _floor_tenth(value: float) -> float:
    """Arrotonda per difetto al decimo di punto."""
    return math.floor(value * 10.0) / 10.0


def compute_monospace_font_size(
    max_chars: int,
    *,
    usable_width_pt: float = USABLE_WIDTH_PT,
    base_pt: float = 11.0,
    min_pt: float = 9.0,
    char_width_ratio: float = DEFAULT_MONO_CHAR_WIDTH_RATIO,
) -> float:
    """Calcola la dimensione font monospaziato per evitare a capo automatici.

    Se la riga più lunga supera la larghezza utile della pagina, riduce la
    dimensione in modo proporzionale fino a un minimo di `min_pt` (default 9pt).
    """
    if max_chars <= 0:
        return base_pt

    required_width_pt = max_chars * base_pt * char_width_ratio
    if required_width_pt <= usable_width_pt:
        return base_pt

    scaled = _floor_tenth(usable_width_pt / (max_chars * char_width_ratio))
    return max(min_pt, min(base_pt, scaled))


def compute_single_page_layout(
    total_lines: int,
    max_chars: int,
    *,
    usable_width_pt: float = USABLE_WIDTH_PT,
    usable_body_height_pt: float = 640.0,
    base_pt: float = 10.5,
    preferred_min_pt: float = 9.0,
    single_page_min_pt: float = SINGLE_PAGE_MIN_FONT_PT,
    char_width_ratio: float = DEFAULT_MONO_CHAR_WIDTH_RATIO,
    gutter_pt: float = TWO_COL_GUTTER_PT,
) -> PageLayout:
    """Calcola il layout ottimale per far stare il brano in 1 singola facciata.

    Strategia (salvo brani eccezionalmente lunghi):
    1. Prova 1 colonna con interlinea standard (1.22x) o compatta (1.12x):
       se entra con font >= `preferred_min_pt` (9.0pt), usa 1 colonna.
    2. Altrimenti valuta anche 2 colonne sulla stessa facciata (con margine di
       tolleranza per spezzare le colonne tra strofe senza dividere accordi e testo).
    3. Tra 1 e 2 colonne sceglie la configurazione che garantisce il font più
       grande e leggibile (>= `single_page_min_pt`, 7.5pt) senza mai spezzare righe.
    4. Solo per brani eccezionalmente lunghi (nessuna opzione >= 7.5pt su 1 pagina),
       ripiega su multipagina a 1 colonna con font tra `preferred_min_pt` e `base_pt`.
    """
    if total_lines <= 0:
        return PageLayout(
            columns=1,
            font_size_pt=base_pt,
            line_spacing=1.25,
            single_page=True,
        )

    width_cap_1 = (
        usable_width_pt / (max_chars * char_width_ratio)
        if max_chars > 0
        else base_pt
    )

    # 1a. Tentativo 1 colonna con interlinea standard (1.22x)
    size_1_std = _floor_tenth(
        min(base_pt, width_cap_1, usable_body_height_pt / (total_lines * 1.22))
    )
    if size_1_std >= preferred_min_pt:
        return PageLayout(
            columns=1,
            font_size_pt=size_1_std,
            line_spacing=1.22,
            single_page=True,
        )

    # 1b. Tentativo 1 colonna con interlinea compatta (1.12x)
    size_1_cmp = _floor_tenth(
        min(base_pt, width_cap_1, usable_body_height_pt / (total_lines * 1.12))
    )
    if size_1_cmp >= preferred_min_pt:
        return PageLayout(
            columns=1,
            font_size_pt=size_1_cmp,
            line_spacing=1.12,
            single_page=True,
        )

    # 2. Tentativo 2 colonne sulla stessa facciata
    # +3 righe di margine per consentire lo stacco pulito su riga vuota tra strofe
    lines_per_col = math.ceil(total_lines / 2) + 3
    col_width = (usable_width_pt - gutter_pt) / 2.0
    width_cap_2 = (
        col_width / (max_chars * char_width_ratio)
        if max_chars > 0
        else base_pt
    )
    size_2_std = _floor_tenth(
        min(base_pt, width_cap_2, usable_body_height_pt / (lines_per_col * 1.22))
    )
    size_2_cmp = _floor_tenth(
        min(base_pt, width_cap_2, usable_body_height_pt / (lines_per_col * 1.12))
    )
    if size_2_std >= size_2_cmp:
        size_2, spacing_2 = size_2_std, 1.22
    else:
        size_2, spacing_2 = size_2_cmp, 1.12

    # 3. Confronto tra 1 colonna e 2 colonne (preferenza alla dimensione font maggiore)
    best_1_ok = size_1_cmp >= single_page_min_pt
    best_2_ok = size_2 >= single_page_min_pt

    if best_1_ok and best_2_ok:
        if size_2 > size_1_cmp:
            return PageLayout(
                columns=2,
                font_size_pt=size_2,
                line_spacing=spacing_2,
                single_page=True,
            )
        return PageLayout(
            columns=1,
            font_size_pt=size_1_cmp,
            line_spacing=1.12,
            single_page=True,
        )
    if best_2_ok:
        return PageLayout(
            columns=2,
            font_size_pt=size_2,
            line_spacing=spacing_2,
            single_page=True,
        )
    if best_1_ok:
        return PageLayout(
            columns=1,
            font_size_pt=size_1_cmp,
            line_spacing=1.12,
            single_page=True,
        )

    # 4. Brano eccezionalmente lungo: multipagina a 1 colonna leggibile
    multi_size = compute_monospace_font_size(
        max_chars,
        usable_width_pt=usable_width_pt,
        base_pt=base_pt,
        min_pt=preferred_min_pt,
        char_width_ratio=char_width_ratio,
    )
    return PageLayout(
        columns=1,
        font_size_pt=multi_size,
        line_spacing=1.25,
        single_page=False,
    )


def verify_line_fidelity(
    expected_lines: list[str],
    rendered_lines: list[str],
    *,
    format_label: str = "output",
) -> list[str]:
    """Verifica che ogni riga renderizzata abbia lunghezza e spazi identici all'originale.

    Logga un warning esplicito per ogni discrepanza rilevata e restituisce la
    lista dei messaggi di warning.
    """
    warnings: list[str] = []

    if len(expected_lines) != len(rendered_lines):
        msg = (
            f"[{format_label}] Numero di righe di contenuto diverso: "
            f"attese {len(expected_lines)}, trovate {len(rendered_lines)}."
        )
        logger.warning(msg)
        warnings.append(msg)

    for idx, (exp, got) in enumerate(zip(expected_lines, rendered_lines), start=1):
        if len(exp) != len(got):
            msg = (
                f"[{format_label}] Riga {idx}: lunghezza alterata "
                f"(attesi {len(exp)} caratteri, trovati {len(got)})."
            )
            logger.warning(msg)
            warnings.append(msg)
        elif exp != got:
            msg = (
                f"[{format_label}] Riga {idx}: sequenza caratteri/spazi alterata "
                f"pur con stessa lunghezza ({len(exp)})."
            )
            logger.warning(msg)
            warnings.append(msg)

    return warnings
