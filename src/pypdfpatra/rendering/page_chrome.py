"""
pypdfpatra.rendering.page_chrome
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
Page-level chrome painters: @page backgrounds, borders, margin boxes,
internal link anchors, and fixed-element collection.
"""

from __future__ import annotations

import re

import fpdf

from pypdfpatra.colors import parse_color
from pypdfpatra.defaults import DEFAULT_COLOR, PAGE_HEIGHT
from pypdfpatra.engine.context import get_page_dimensions
from pypdfpatra.engine.font_metrics import FontMetrics, get_line_height, parse_font
from pypdfpatra.engine.page import PageRule, get_resolved_margins, resolve_page_style
from pypdfpatra.engine.styling.utils import parse_length
from pypdfpatra.engine.tree import Box
from pypdfpatra.rendering.backend import ensure_page, invalidate_fpdf_state
from pypdfpatra.rendering.backgrounds import draw_background
from pypdfpatra.rendering.borders import draw_borders

_STRING_CALL_RE = re.compile(r"string\(([^)]+)\)")
_TARGET_COUNTER_RE = re.compile(r"target-counter\(([^,]+),\s*page\)")


def collect_fixed_boxes(boxes: list[Box]) -> list[Box]:
    """Recursively collect all boxes with position='fixed'."""
    fixed: list[Box] = []
    for box in boxes:
        if box is None:
            continue
        if getattr(box, "position", "static") == "fixed":
            fixed.append(box)
        if hasattr(box, "children") and box.children:
            fixed.extend(collect_fixed_boxes(box.children))
    return fixed


def register_anchors(
    pdf: fpdf.FPDF,
    boxes: list[Box],
    dy: float = 0.0,
    page_rules: list | None = None,
    page_names: dict | None = None,
) -> dict:
    """Traverse the box tree and register elements with 'id' as PDF link targets."""
    anchor_map: dict = {}

    def _collect(box_list: list[Box], curr_dy: float) -> None:
        for box in box_list:
            if box is None:
                continue

            node_id = getattr(box.node, "props", {}).get("id")
            if node_id and node_id not in anchor_map:
                border_box_y = (box.y + curr_dy) + getattr(box, "margin_top", 0.0)
                page_idx = int(border_box_y / PAGE_HEIGHT)
                local_y = border_box_y - (page_idx * PAGE_HEIGHT)

                ensure_page(
                    pdf, page_idx, page_rules=page_rules, page_names=page_names
                )

                link_id = pdf.add_link()
                pdf.set_link(link_id, y=local_y, page=page_idx + 1)
                anchor_map[node_id] = (link_id, page_idx)

            if hasattr(box, "children") and box.children:
                _collect(box.children, curr_dy)

    _collect(boxes, dy)
    return anchor_map


def draw_page_decorations(
    pdf: fpdf.FPDF,
    page_idx: int,
    page_rules: list | None = None,
    page_names: dict | None = None,
) -> None:
    """Draw @page background behind page content."""
    if not page_rules:
        return

    page_w, page_h = get_page_dimensions()
    page_name = "default"
    if page_names and page_idx in page_names:
        page_name = page_names[page_idx]

    page_style = resolve_page_style(page_rules, page_idx, page_name)
    style = page_style.style

    bg_color = style.get("background-color")
    if bg_color and bg_color != "transparent":
        rgb = parse_color(bg_color)
        if rgb:
            pdf.set_fill_color(*rgb)
            pdf.rect(0, 0, page_w, page_h, style="F")


def draw_page_border(
    pdf: fpdf.FPDF,
    page_idx: int,
    page_rules: list | None = None,
    page_names: dict | None = None,
) -> None:
    """Draw @page border around the page content area (above clipped content)."""
    if not page_rules:
        return

    page_w, page_h = get_page_dimensions()
    page_name = "default"
    if page_names and page_idx in page_names:
        page_name = page_names[page_idx]

    page_style = resolve_page_style(page_rules, page_idx, page_name)
    style = page_style.style

    mt, mb, ml, mr = get_resolved_margins(page_rules, page_idx, page_name)

    border_top_w = parse_length(
        style.get("border-top-width", style.get("border-width", "0"))
    )
    border_bottom_w = parse_length(
        style.get("border-bottom-width", style.get("border-width", "0"))
    )
    border_left_w = parse_length(
        style.get("border-left-width", style.get("border-width", "0"))
    )
    border_right_w = parse_length(
        style.get("border-right-width", style.get("border-width", "0"))
    )

    if any(
        w > 0 for w in (border_top_w, border_bottom_w, border_left_w, border_right_w)
    ):
        border_box_x = ml
        border_box_y = mt
        border_box_w = page_w - ml - mr
        border_box_h = page_h - mt - mb

        orig_suppress = getattr(pdf, "_suppress_page_jump", False)
        pdf._suppress_page_jump = True

        draw_borders(
            pdf,
            style,
            border_top_w,
            border_bottom_w,
            border_left_w,
            border_right_w,
            border_box_x,
            page_idx * page_h + border_box_y,
            border_box_w,
            border_box_h,
            page_rules=None,
            page_names=None,
            skip_clipping=True,
        )
        pdf._suppress_page_jump = orig_suppress


def draw_page_margin_boxes(
    pdf: fpdf.FPDF,
    page_rules: list[PageRule],
    total_pages: int,
    anchor_map: dict | None = None,
    string_map: dict | None = None,
    page_names: dict[int, str] | None = None,
) -> None:
    """Draw @page borders and margin boxes (@top-left, @bottom-right, etc.)."""
    page_w, page_h = get_page_dimensions()

    if string_map is None:
        string_map = {}

    pdf._suppress_page_jump = True
    pdf.c_margin = 0
    for page_idx in range(total_pages):
        pdf.page = page_idx + 1
        invalidate_fpdf_state(pdf)

        page_name = "default"
        if page_names and page_idx in page_names:
            page_name = page_names[page_idx]

        page_style = resolve_page_style(page_rules, page_idx, page_name=page_name)

        # Paint @page border above clipped page content
        draw_page_border(pdf, page_idx, page_rules=page_rules, page_names=page_names)

        mt, mb, ml, mr = get_resolved_margins(page_rules, page_idx, page_name)
        content_w = page_w - ml - mr

        curr_strings: dict[str, str] = {}
        for p in range(page_idx + 1):
            if p in string_map:
                curr_strings.update(string_map[p])

        for mb_name, mb_style in page_style.margin_boxes.items():
            content = mb_style.get("content", "").strip()
            if not content or content == "none":
                continue

            if "counter(page)" in content:
                content = content.replace("counter(page)", str(page_idx + 1))
            if "counter(pages)" in content:
                content = content.replace("counter(pages)", str(total_pages))

            for sname in _STRING_CALL_RE.findall(content):
                val = curr_strings.get(sname, "")
                content = content.replace(f"string({sname})", val)

            for target_id_raw in _TARGET_COUNTER_RE.findall(content):
                target_id = target_id_raw.strip("#'\" ")
                if anchor_map and target_id in anchor_map:
                    val = anchor_map[target_id]
                    replacement = (
                        str(val[1] + 1) if isinstance(val, tuple) else "??"
                    )
                else:
                    replacement = "??"
                content = content.replace(
                    f"target-counter({target_id_raw}, page)", replacement
                )

            for q in ('"', "'", "“", "”", "‘", "’"):
                content = content.replace(q, "")

            x, y, w, h = 0.0, 0.0, 0.0, 0.0
            align = mb_style.get("text-align", "center")

            if mb_name == "top-left":
                x, y, w, h = ml, 0, content_w / 3, mt
                align = mb_style.get("text-align", "left")
            elif mb_name == "top-center":
                x, y, w, h = ml + content_w / 3, 0, content_w / 3, mt
                align = mb_style.get("text-align", "center")
            elif mb_name == "top-right":
                x, y, w, h = ml + 2 * content_w / 3, 0, content_w / 3, mt
                align = mb_style.get("text-align", "right")
            elif mb_name == "bottom-left":
                x, y, w, h = ml, page_h - mb, content_w / 3, mb
                align = mb_style.get("text-align", "left")
            elif mb_name == "bottom-center":
                x, y, w, h = ml + content_w / 3, page_h - mb, content_w / 3, mb
                align = mb_style.get("text-align", "center")
            elif mb_name == "bottom-right":
                x, y, w, h = ml + 2 * content_w / 3, page_h - mb, content_w / 3, mb
                align = mb_style.get("text-align", "right")
            else:
                continue

            draw_background(pdf, mb_style, x, y, w, h, skip_clipping=True)

            family, fpdf_style, size = parse_font(mb_style)
            color_str = mb_style.get("color", DEFAULT_COLOR)
            rgb = parse_color(color_str)
            r, g, b = rgb if rgb else (0, 0, 0)

            pdf.set_text_color(r, g, b)
            FontMetrics.get_instance().set_font_safe(pdf, family, size, fpdf_style)
            line_h = get_line_height(family, size, fpdf_style)

            v_align = mb_style.get("vertical-align", "middle").strip().lower()
            cell_y = y
            cell_h = h

            if v_align == "top":
                cell_h = line_h
            elif v_align == "bottom":
                cell_y = y + h - line_h
                cell_h = line_h

            pdf.set_xy(x, cell_y)
            fpdf_align = {"left": "L", "center": "C", "right": "R"}.get(align, "C")
            pdf.cell(w=w, h=cell_h, text=content, align=fpdf_align)

    pdf._suppress_page_jump = False
    pdf.set_text_color(0, 0, 0)
