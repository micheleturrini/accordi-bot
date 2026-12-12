"""Renderer DOCX e PDF per accordi-bot."""

from accordi_bot.renderers.alignment import RenderResult, compute_monospace_font_size, verify_line_fidelity
from accordi_bot.renderers.docx_renderer import render_docx
from accordi_bot.renderers.pdf_renderer import render_pdf

__all__ = [
    "RenderResult",
    "compute_monospace_font_size",
    "verify_line_fidelity",
    "render_docx",
    "render_pdf",
]
