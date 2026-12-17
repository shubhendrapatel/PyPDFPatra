"""
pypdfpatra.rendering.backend
~~~~~~~~~~~~~~~~~~~~~~~~~~~~
FPDF2 page-switching, state-invalidation, and margin helpers.
"""

from __future__ import annotations

import fpdf

from pypdfpatra.engine.page import get_resolved_margins


def invalidate_fpdf_state(pdf: fpdf.FPDF) -> None:
    """Reset FPDF2's internal per-page font/color caches after manual page jumps."""
    pdf.font_family = None
    if hasattr(pdf, "_patra_font_state"):
        pdf._patra_font_state["family"] = None
    pdf.draw_color = None
    pdf.fill_color = None
    pdf.text_color = None
    pdf.line_width = -1.0


def get_page_margins(
    pdf: fpdf.FPDF,
    page_idx: int,
    page_rules: list | None,
    page_names: dict | None,
) -> tuple[float, float, float, float]:
    """Return resolved (mt, mb, ml, mr) margins for a specific 0-based page."""
    page_name = "default"
    if page_names and page_idx in page_names:
        page_name = page_names[page_idx]

    return get_resolved_margins(page_rules, page_idx, page_name)


def ensure_page(
    pdf: fpdf.FPDF,
    page_idx: int,
    page_rules: list | None = None,
    page_names: dict | None = None,
) -> None:
    """Ensure the PDF has enough pages and reset cached graphics state on switch."""
    from pypdfpatra.rendering.page_chrome import draw_page_decorations

    target_page = page_idx + 1
    if len(pdf.pages) < target_page:
        while len(pdf.pages) < target_page:
            pdf.add_page()
            new_page_idx = len(pdf.pages) - 1
            draw_page_decorations(pdf, new_page_idx, page_rules, page_names)

    if pdf.page != target_page:
        pdf.page = target_page
        invalidate_fpdf_state(pdf)
