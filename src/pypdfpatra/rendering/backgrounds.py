"""
pypdfpatra.rendering.backgrounds
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
Block and inline element background painters.
"""

from __future__ import annotations

import fpdf

from pypdfpatra.colors import parse_color
from pypdfpatra.defaults import PAGE_HEIGHT
from pypdfpatra.engine.tree import Box
from pypdfpatra.rendering.backend import ensure_page, get_page_margins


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
    """Paint background colors across potentially multiple pages."""
    if style.get("visibility") == "hidden":
        return
    bg_color_str = style.get("background-color")
    if not bg_color_str or bg_color_str == "transparent":
        return

    rgb = parse_color(bg_color_str)
    if rgb is None:
        return
    r, g, b = rgb
    if r is None:
        return

    start_page = int(border_box_y / PAGE_HEIGHT)
    end_page = int((border_box_y + border_box_h) / PAGE_HEIGHT)

    # Fixed boxes draw on the current page without page-range traversal
    if skip_clipping:
        pdf.set_fill_color(r, g, b)
        local_y = border_box_y % PAGE_HEIGHT
        if local_y + border_box_h > PAGE_HEIGHT:
            local_h = PAGE_HEIGHT - local_y
        else:
            local_h = border_box_h

        if local_h > 0:
            pdf.rect(
                x=border_box_x, y=local_y, w=border_box_w, h=local_h, style="F"
            )
        return

    for p in range(start_page, end_page + 1):
        if not getattr(pdf, "_suppress_page_jump", False):
            ensure_page(pdf, p)
        pdf.set_fill_color(r, g, b)

        mt, mb, _ml, _mr = get_page_margins(pdf, p, page_rules, page_names)

        local_y = border_box_y - (p * PAGE_HEIGHT)
        local_h = border_box_h

        is_in_flow = style.get("position", "static") not in ("absolute", "fixed")
        limit_top = mt if is_in_flow else 0.0
        limit_bottom = (PAGE_HEIGHT - mb) if is_in_flow else PAGE_HEIGHT

        if local_y < limit_top:
            local_h -= limit_top - local_y
            local_y = limit_top

        if local_y + local_h > limit_bottom:
            local_h = limit_bottom - local_y

        if local_h > 0:
            pdf.rect(
                x=border_box_x, y=local_y, w=border_box_w, h=local_h, style="F"
            )

    pdf.set_fill_color(0, 0, 0)


def draw_inline_backgrounds(
    pdf: fpdf.FPDF,
    box: Box,
    style: dict,
    dy: float = 0.0,
    page_rules: list | None = None,
    page_names: dict | None = None,
) -> None:
    """Paint pre-calculated background regions for inline elements."""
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

    rgb = parse_color(bg_color_str)
    if rgb is None:
        return
    r, g, b = rgb
    if r is None:
        return

    bg_regions = getattr(parent_inline, "_inline_bg_regions", [])
    if not bg_regions:
        return

    if not hasattr(pdf, "_drawn_inline_boxes"):
        pdf._drawn_inline_boxes = set()

    parent_id = id(parent_inline)
    if parent_id in pdf._drawn_inline_boxes:
        return
    pdf._drawn_inline_boxes.add(parent_id)

    pdf.set_fill_color(r, g, b)

    for x, y, w, h in bg_regions:
        absolute_y = y + dy
        start_page = int(absolute_y / PAGE_HEIGHT)
        end_page = int((absolute_y + h) / PAGE_HEIGHT)

        for p in range(start_page, end_page + 1):
            if not getattr(pdf, "_suppress_page_jump", False):
                ensure_page(pdf, p)
            pdf.set_fill_color(r, g, b)

            mt, mb, _ml, _mr = get_page_margins(pdf, p, page_rules, page_names)

            local_y = absolute_y - (p * PAGE_HEIGHT)
            local_h = h

            if local_y < mt:
                local_h -= mt - local_y
                local_y = mt

            if local_y + local_h > PAGE_HEIGHT - mb:
                local_h = (PAGE_HEIGHT - mb) - local_y

            if local_h > 0:
                pdf.rect(x=x, y=local_y, w=w, h=local_h, style="F")

    pdf.set_fill_color(0, 0, 0)
