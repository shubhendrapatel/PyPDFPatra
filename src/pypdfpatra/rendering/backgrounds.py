"""
pypdfpatra.rendering.backgrounds
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
Block and inline element background painters (page-local coordinates).
"""

from __future__ import annotations

import fpdf

from pypdfpatra.colors import parse_color_optional
from pypdfpatra.engine.tree import Box


def draw_background(
    pdf: fpdf.FPDF,
    style: dict,
    border_box_x: float,
    border_box_y: float,
    border_box_w: float,
    border_box_h: float,
    page_rules: list | None = None,
    page_names: dict | None = None,
    skip_clipping: bool = False,
) -> None:
    """Paint a box's background color in page-local coordinates."""
    if style.get("visibility") == "hidden":
        return
    bg_color_str = style.get("background-color")
    if not bg_color_str or bg_color_str == "transparent":
        return

    rgb = parse_color_optional(bg_color_str)
    if rgb is None:
        return
    r, g, b = rgb
    if r is None:
        return

    if border_box_w > 0 and border_box_h > 0:
        pdf.set_fill_color(r, g, b)
        pdf.rect(
            x=border_box_x,
            y=border_box_y,
            w=border_box_w,
            h=border_box_h,
            style="F",
        )
        pdf.set_fill_color(0, 0, 0)


def draw_inline_backgrounds(
    pdf: fpdf.FPDF,
    box: Box,
    style: dict,
    dy: float = 0.0,
    page_rules: list | None = None,
    page_names: dict | None = None,
    page_box: object | None = None,
) -> None:
    """Paint pre-calculated page-local background regions for inline elements."""
    if box.__class__.__name__ != "TextBox":
        return

    parent_inline = None
    if hasattr(box, "node") and hasattr(box.node, "props"):
        parent_inline = box.node.props.get("_inline_parent_box")

    if not parent_inline or parent_inline.__class__.__name__ != "InlineBox":
        return

    node_style = (
        getattr(parent_inline.node, "style", {})
        if hasattr(parent_inline, "node")
        else {}
    )
    if node_style.get("visibility") == "hidden":
        return

    bg_color_str = node_style.get("background-color")
    if not bg_color_str or bg_color_str == "transparent":
        return

    rgb = parse_color_optional(bg_color_str)
    if rgb is None:
        return
    r, g, b = rgb
    if r is None:
        return

    # Key deduplication by (page_index, id(parent_inline)) so an inline <span>
    # wrapping across a page break paints its background on every page it spans.
    parent_id = id(parent_inline)
    if page_box is not None:
        bg_regions = page_box.inline_bg_regions.get(parent_id)
        page_key = (page_box.page_index, parent_id)
    else:
        bg_regions = getattr(parent_inline, "_inline_bg_regions", None)
        page_key = (getattr(pdf, "page", 0), parent_id)

    if not bg_regions:
        return

    if not hasattr(pdf, "_drawn_inline_boxes"):
        pdf._drawn_inline_boxes = set()

    if page_key in pdf._drawn_inline_boxes:
        return
    pdf._drawn_inline_boxes.add(page_key)

    pdf.set_fill_color(r, g, b)
    for rx, ry, rw, rh in bg_regions:
        local_y = ry + dy if page_box is None else ry
        if rw > 0 and rh > 0:
            pdf.rect(x=rx, y=local_y, w=rw, h=rh, style="F")
    pdf.set_fill_color(0, 0, 0)
