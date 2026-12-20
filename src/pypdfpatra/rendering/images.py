"""
pypdfpatra.rendering.images
~~~~~~~~~~~~~~~~~~~~~~~~~~~
Image asset and fallback alt-text painter (page-local coordinates).
"""

from __future__ import annotations

import fpdf

from pypdfpatra.defaults import DEFAULT_FONT_FAMILY
from pypdfpatra.engine.font_metrics import FontMetrics
from pypdfpatra.engine.tree import Box
from pypdfpatra.logger import logger
from pypdfpatra.rendering.clipping import (
    compute_cover_rect,
    parse_border_radius,
    rounded_rect_clip,
)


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
    """Paint external image assets onto the current PDF page in local coordinates."""
    if style.get("visibility") == "hidden":
        return
    img_src = getattr(box, "img_src", "")
    if not img_src:
        return

    content_x = border_box_x + border_left + box.padding_left
    local_y = border_box_y + border_top + box.padding_top

    radii = parse_border_radius(style.get("border-radius"), box.w, box.h)
    object_fit = style.get("object-fit", "fill").strip().lower()
    use_cover = object_fit == "cover"

    try:
        if use_cover:
            dx, dy, dw, dh = compute_cover_rect(
                content_x,
                local_y,
                box.w,
                box.h,
                getattr(box, "image_w", 0.0),
                getattr(box, "image_h", 0.0),
            )
            with rounded_rect_clip(pdf, content_x, local_y, box.w, box.h, radii):
                pdf.image(name=img_src, x=dx, y=dy, w=dw, h=dh)
        elif radii is not None:
            with rounded_rect_clip(pdf, content_x, local_y, box.w, box.h, radii):
                pdf.image(name=img_src, x=content_x, y=local_y, w=box.w, h=box.h)
        else:
            pdf.image(name=img_src, x=content_x, y=local_y, w=box.w, h=box.h)
    except Exception as e:
        logger.warning(f"Failed to render image {img_src}: {e}")
        pdf.set_draw_color(200, 200, 200)
        pdf.rect(x=content_x, y=local_y, w=box.w, h=box.h, style="D")

        alt_text = getattr(box, "alt_text", "")
        if not alt_text:
            alt_text = img_src.split("/")[-1].split("\\")[-1]

        computed_font = getattr(box, "computed_font", None)
        font_family = computed_font[0] if computed_font else DEFAULT_FONT_FAMILY

        pdf.set_xy(content_x + 2, local_y + 2)
        pdf.set_text_color(150, 150, 150)
        # Route through FontMetrics.set_font_safe so pdf._patra_font_state stays
        # synchronized with fpdf2's active font for subsequent text boxes.
        FontMetrics.get_instance().set_font_safe(pdf, font_family, 8.0, "")
        try:
            pdf.cell(w=max(0, box.w - 4), h=10, text=alt_text, align="L")
        except fpdf.errors.FPDFUnicodeEncodingException:
            safe_alt = alt_text.encode("latin-1", errors="replace").decode("latin-1")
            pdf.cell(w=max(0, box.w - 4), h=10, text=safe_alt, align="L")
        pdf.set_draw_color(0, 0, 0)
        pdf.set_text_color(0, 0, 0)
