"""
pypdfpatra.rendering.text
~~~~~~~~~~~~~~~~~~~~~~~~~
Inline text, list marker, letter-spacing, small-caps, and text-decoration painter
operating directly in page-local coordinates.
"""

from __future__ import annotations

import re

import fpdf

from pypdfpatra.colors import parse_color
from pypdfpatra.defaults import SMALL_CAPS_RATIO
from pypdfpatra.engine.font_metrics import FontMetrics, parse_font
from pypdfpatra.engine.styling.utils import parse_css_length
from pypdfpatra.engine.tree import TextBox

DEFAULT_RGB = (0, 0, 0)
_TARGET_COUNTER_RE = re.compile(r"target-counter\(([^,]+),\s*([^)]+)\)")
_TARGET_TEXT_RE = re.compile(r"target-text\(([^)]+)\)")
_LEADER_RE = re.compile(r"leader\(([^)]*)\)")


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

        def _replace_target_counter(match: re.Match) -> str:
            target_id = match.group(1).strip("#'\" ")
            counter_name = match.group(2).strip("'\" ")
            entry = anchor_map.get(target_id)
            if not isinstance(entry, tuple):
                return "??"
            if counter_name == "page":
                return str(entry[1] + 1)
            if len(entry) >= 4 and isinstance(entry[3], dict):
                return str(entry[3].get(counter_name, 0))
            return "0"

        text_content = _TARGET_COUNTER_RE.sub(_replace_target_counter, text_content)

    if "target-text" in text_content and anchor_map:
        for target_id_raw in _TARGET_TEXT_RE.findall(text_content):
            target_id = target_id_raw.strip("#'\" ")
            entry = anchor_map.get(target_id)
            if isinstance(entry, tuple) and len(entry) >= 3:
                replacement = entry[2]
            else:
                replacement = ""
            text_content = text_content.replace(
                f"target-text({target_id_raw})", replacement
            )

    content_x = border_box_x + border_left + getattr(box, "padding_left", 0.0)
    local_y = border_box_y + border_top + getattr(box, "padding_top", 0.0)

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

    # Inline pseudo-elements with float: right (e.g. TOC page numbers via
    # ``a::after { float: right; }``) align flush to the page content right edge.
    if style.get("float", "none").strip().lower() == "right":
        content_right = getattr(pdf, "_patra_content_right", pdf.w - content_x)
        text_w = pdf.get_string_width(text_content)
        pdf.set_xy(max(content_x, content_right - text_w), local_y)
        pdf.cell(w=text_w, h=box.h, text=text_content, align="R")
        return

    draw_w = box.w
    if "leader(" in text_content:
        leader_match = _LEADER_RE.search(text_content)
        if leader_match:
            leader_glyph = leader_match.group(1).strip("'\" ") or "."
            left_part = text_content[: leader_match.start()].rstrip()
            right_part = text_content[leader_match.end() :].lstrip()

            content_right = getattr(pdf, "_patra_content_right", pdf.w - content_x)
            avail_w = max(box.w, content_right - content_x)

            left_w = pdf.get_string_width(left_part)
            right_w = pdf.get_string_width(right_part)
            pad_w = pdf.get_string_width(" ")
            glyph_unit = leader_glyph + " "
            unit_w = pdf.get_string_width(glyph_unit)
            if unit_w <= 0:
                glyph_unit = "."
                unit_w = max(1.0, pdf.get_string_width("."))

            gap_w = avail_w - left_w - right_w - (2.0 * pad_w)
            repeat_n = max(1, int(gap_w / unit_w)) if gap_w > 0 else 1
            dots = (glyph_unit * repeat_n).rstrip()

            # Draw left label, leader dots, and right-aligned page number
            pdf.set_xy(content_x, local_y)
            pdf.cell(w=left_w + pad_w, h=box.h, text=left_part, align="L")
            pdf.set_xy(content_x + left_w + pad_w, local_y)
            pdf.cell(w=max(0.0, gap_w), h=box.h, text=dots, align="C")
            pdf.set_xy(content_x + avail_w - right_w, local_y)
            pdf.cell(w=right_w, h=box.h, text=right_part, align="R")
            return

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
        pdf.cell(w=draw_w, h=box.h, text=text_content, align=fpdf_align)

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
