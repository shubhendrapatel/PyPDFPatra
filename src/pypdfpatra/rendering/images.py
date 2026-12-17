"""
pypdfpatra.rendering.images
~~~~~~~~~~~~~~~~~~~~~~~~~~~
Image asset and fallback alt-text painter.
"""

from __future__ import annotations

import fpdf

from pypdfpatra.defaults import DEFAULT_FONT_FAMILY, PAGE_HEIGHT
from pypdfpatra.engine.tree import Box
from pypdfpatra.logger import logger
from pypdfpatra.rendering.backend import ensure_page, get_page_margins


def draw_image(
    pdf: fpdf.FPDF,
    box: Box,
    style: dict,
    border_box_x: float,
    border_box_y: float,
    border_top: float,
    border_left: float,
    page_rules: list | None = None,
    page_names: dict | None = None,
) -> None:
    """Paint external image assets onto the PDF respecting absolute geometry."""
    if style.get("visibility") == "hidden":
        return
    img_src = getattr(box, "img_src", "")
    if not img_src:
        return

    content_x = border_box_x + border_left + box.padding_left
    content_y = border_box_y + border_top + box.padding_top

    page_idx = int(content_y / PAGE_HEIGHT)
    is_fixed = style.get("position", "static") == "fixed"
    if is_fixed:
        page_idx = pdf.page - 1
        local_y = content_y % PAGE_HEIGHT
    else:
        ensure_page(pdf, page_idx, page_rules=page_rules, page_names=page_names)
        local_y = content_y - (page_idx * PAGE_HEIGHT)

        is_in_flow = style.get("position", "static") not in ("absolute", "fixed")
        if is_in_flow:
            mt, mb, _, _ = get_page_margins(pdf, page_idx, page_rules, page_names)
            if local_y < mt or local_y + box.h > PAGE_HEIGHT - mb:
                return

    try:
        pdf.image(name=img_src, x=content_x, y=local_y, w=box.w, h=box.h)
    except Exception as e:
        logger.warning(f"Failed to render image {img_src}: {e}")
        pdf.set_draw_color(200, 200, 200)
        pdf.rect(x=content_x, y=local_y, w=box.w, h=box.h, style="D")

        alt_text = getattr(box, "alt_text", "")
        if not alt_text:
            alt_text = img_src.split("/")[-1].split("\\")[-1]

        pdf.set_xy(content_x + 2, local_y + 2)
        pdf.set_text_color(150, 150, 150)
        pdf.set_font(DEFAULT_FONT_FAMILY, size=8)
        pdf.cell(w=max(0, box.w - 4), h=10, text=alt_text, align="L")
        pdf.set_draw_color(0, 0, 0)
        pdf.set_text_color(0, 0, 0)
