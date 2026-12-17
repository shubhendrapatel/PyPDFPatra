"""
pypdfpatra.rendering.text
~~~~~~~~~~~~~~~~~~~~~~~~~
Inline text, list marker, letter-spacing, small-caps, and text-decoration painter.
"""

from __future__ import annotations

import re

import fpdf

from pypdfpatra.colors import parse_color
from pypdfpatra.defaults import PAGE_HEIGHT, SMALL_CAPS_RATIO
from pypdfpatra.engine.font_metrics import FontMetrics, parse_font
from pypdfpatra.engine.styling.utils import parse_css_length
from pypdfpatra.engine.tree import TextBox
from pypdfpatra.rendering.backend import ensure_page, get_page_margins

DEFAULT_RGB = (0, 0, 0)
_TARGET_COUNTER_RE = re.compile(r"target-counter\(([^,]+),\s*page\)")


def draw_text(
    pdf: fpdf.FPDF,
    box: TextBox,
    style: dict,
    border_box_x: float,
    border_box_y: float,
    border_top: float,
    border_left: float,
    anchor_map: dict | None = None,
    page_rules: list | None = None,
    page_names: dict | None = None,
) -> None:
    """Paint formatted inline text primitives or vector list markers."""
    if style.get("visibility") == "hidden":
        return

    text_content = box.text_content
    if not text_content:
        return

    transform = style.get("text-transform", "none").lower()
    if transform == "uppercase":
        text_content = text_content.upper()
    elif transform == "lowercase":
        text_content = text_content.lower()
    elif transform == "capitalize":
        text_content = text_content.title()

    if "target-counter" in text_content and anchor_map:
        for target_id_raw in _TARGET_COUNTER_RE.findall(text_content):
            target_id = target_id_raw.strip("#'\" ")
            if target_id in anchor_map and isinstance(anchor_map[target_id], tuple):
                replacement = str(anchor_map[target_id][1] + 1)
            else:
                replacement = "??"
            text_content = text_content.replace(
                f"target-counter({target_id_raw}, page)", replacement
            )

    content_x = border_box_x + border_left + getattr(box, "padding_left", 0.0)
    content_y = border_box_y + border_top + getattr(box, "padding_top", 0.0)

    page_idx = int(content_y / PAGE_HEIGHT)
    is_fixed = style.get("position", "static") == "fixed"

    if is_fixed:
        page_idx = pdf.page - 1
        local_y = content_y % PAGE_HEIGHT
    else:
        if not getattr(pdf, "_suppress_page_jump", False):
            ensure_page(pdf, page_idx, page_rules=page_rules, page_names=page_names)
        local_y = content_y - (page_idx * PAGE_HEIGHT)

        is_in_flow = style.get("position", "static") not in ("absolute", "fixed")
        if is_in_flow:
            mt, mb, _, _ = get_page_margins(pdf, page_idx, page_rules, page_names)
            if local_y < mt or local_y + box.h > PAGE_HEIGHT - mb:
                return

    color_str = style.get("color")
    if color_str:
        rgb = parse_color(color_str)
        r, g, b = rgb if rgb else DEFAULT_RGB
    else:
        r, g, b = DEFAULT_RGB

    if box.__class__.__name__ == "MarkerBox" and text_content in (
        "__disc__",
        "__circle__",
        "__square__",
    ):
        pdf.set_fill_color(r, g, b)
        pdf.set_draw_color(r, g, b)
        pdf.set_line_width(0.5)

        if text_content == "__disc__":
            pdf.ellipse(x=content_x, y=local_y, w=box.w, h=box.h, style="F")
        elif text_content == "__circle__":
            pdf.ellipse(x=content_x, y=local_y, w=box.w, h=box.h, style="D")
        elif text_content == "__square__":
            pdf.rect(x=content_x, y=local_y, w=box.w, h=box.h, style="F")

        pdf.set_fill_color(0, 0, 0)
        pdf.set_draw_color(0, 0, 0)
        return

    pdf.set_xy(content_x, local_y)
    if box.computed_font:
        family, fpdf_style, size = box.computed_font
    else:
        family, fpdf_style, size = parse_font(style)

    # IFC pre-calculates absolute x/y coordinates after alignment shifts
    fpdf_align = "L"

    pdf.set_text_color(r, g, b)
    metrics = FontMetrics.get_instance()
    metrics.set_font_safe(pdf, family, size, fpdf_style)

    ls_str = style.get("letter-spacing", "normal").strip().lower()
    letter_spacing = 0.0
    if ls_str != "normal":
        parsed_ls = parse_css_length(ls_str, font_size=size)
        if parsed_ls is not None:
            letter_spacing = parsed_ls

    variant = style.get("font-variant", "normal").lower()

    if letter_spacing != 0 or variant == "small-caps":
        current_x = content_x
        small_size = size * SMALL_CAPS_RATIO

        for char in text_content:
            is_small = variant == "small-caps" and char.islower()
            draw_size = small_size if is_small else size
            char_to_draw = char.upper() if is_small else char

            metrics.set_font_safe(pdf, family, draw_size, fpdf_style)
            c_w = pdf.get_string_width(char_to_draw) + letter_spacing

            pdf.set_xy(current_x, local_y)
            pdf.cell(w=c_w, h=box.h, text=char_to_draw)
            current_x += c_w
    else:
        pdf.cell(w=box.w, h=box.h, text=text_content, align=fpdf_align)

    decoration = style.get("text-decoration", "none").strip().lower()
    if decoration not in ("none", ""):
        line_w = box.w
        line_weight = max(0.4, size * 0.05)

        pdf.set_draw_color(r, g, b)
        pdf.set_line_width(line_weight)

        if "underline" in decoration:
            underline_y = local_y + box.h - line_weight
            pdf.line(content_x, underline_y, content_x + line_w, underline_y)

        if "line-through" in decoration:
            strikethrough_y = local_y + box.h * 0.55
            pdf.line(content_x, strikethrough_y, content_x + line_w, strikethrough_y)

        pdf.set_line_width(0.2)
        pdf.set_draw_color(0, 0, 0)
