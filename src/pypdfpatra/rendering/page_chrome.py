"""
pypdfpatra.rendering.page_chrome
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
Page-level chrome painters: @page backgrounds, borders, margin boxes,
internal link anchors, and fixed-element collection.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import fpdf

from pypdfpatra.colors import parse_color, parse_color_optional
from pypdfpatra.defaults import DEFAULT_COLOR, PAGE_HEIGHT, SMALL_CAPS_RATIO
from pypdfpatra.engine.context import get_page_dimensions
from pypdfpatra.engine.font_metrics import FontMetrics, get_line_height, parse_font
from pypdfpatra.engine.page import PageRule, get_resolved_margins, resolve_page_style
from pypdfpatra.engine.styling.utils import parse_length
from pypdfpatra.engine.tree import Box
from pypdfpatra.rendering.backend import ensure_page, invalidate_fpdf_state
from pypdfpatra.rendering.backgrounds import draw_background
from pypdfpatra.rendering.borders import draw_borders

if TYPE_CHECKING:
    from pypdfpatra.engine.layout.pagination import PageBox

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


def _extract_box_text(box: Box) -> str:
    """Collect plain DOM text inside ``box``, excluding ``::before``/``::after``."""
    parts: list[str] = []
    stack = [box]
    while stack:
        cur = stack.pop()
        if cur is None:
            continue
        cur_tag = getattr(getattr(cur, "node", None), "tag", "")
        if cur is not box and cur_tag in ("::before", "::after"):
            continue
        if cur.__class__.__name__ == "TextBox":
            txt = getattr(cur, "text_content", "")
            if txt:
                parts.append(txt)
        children = getattr(cur, "children", None)
        if children:
            stack.extend(reversed(children))
    return " ".join(" ".join(parts).split())


def register_page_anchors(pdf: fpdf.FPDF, pages: list[PageBox]) -> dict:
    """Register all ``id`` and ``<a name>`` attributes across ``pages``.

    Runs before pages are added to ``fpdf2`` so forward links and
    ``target-counter()`` / ``target-text()`` resolve in a single pass.
    """
    anchor_map: dict = {}

    def _collect(box_list: list[Box], page_idx: int) -> None:
        for box in box_list:
            if box is None:
                continue

            props = getattr(box.node, "props", {})
            node_id = props.get("id")
            anchor_names = [node_id] if node_id else []
            if getattr(box.node, "tag", "").lower() == "a":
                a_name = props.get("name")
                if a_name and a_name not in anchor_names:
                    anchor_names.append(a_name)
            extra_anchors = props.get("_anchors")
            if extra_anchors:
                for a_key in extra_anchors:
                    if a_key and a_key not in anchor_names:
                        anchor_names.append(a_key)

            if anchor_names:
                target_text = _extract_box_text(box)
                target_counters = dict(props.get("_counters", {}))
                for anchor_key in anchor_names:
                    if anchor_key not in anchor_map:
                        local_y = box.y + getattr(box, "margin_top", 0.0)
                        link_id = pdf.add_link()
                        pdf.set_link(link_id, y=local_y, page=page_idx + 1)
                        anchor_map[anchor_key] = (
                            link_id,
                            page_idx,
                            target_text,
                            target_counters,
                        )

            children = getattr(box, "children", None)
            if children:
                _collect(children, page_idx)

    for page_box in pages:
        _collect(page_box.children, page_box.page_index)
        if page_box.fixed_children:
            _collect(page_box.fixed_children, page_box.page_index)

    return anchor_map


def register_anchors(
    pdf: fpdf.FPDF,
    boxes: list[Box],
    dy: float = 0.0,
    page_rules: list | None = None,
    page_names: dict | None = None,
) -> dict:
    """Legacy anchor registration helper for unfragmented box trees."""
    anchor_map: dict = {}

    def _collect(box_list: list[Box], curr_dy: float) -> None:
        for box in box_list:
            if box is None:
                continue

            props = getattr(box.node, "props", {})
            node_id = props.get("id")
            anchor_names = [node_id] if node_id else []
            if getattr(box.node, "tag", "").lower() == "a":
                a_name = props.get("name")
                if a_name and a_name not in anchor_names:
                    anchor_names.append(a_name)
            extra_anchors = props.get("_anchors")
            if extra_anchors:
                for a_key in extra_anchors:
                    if a_key and a_key not in anchor_names:
                        anchor_names.append(a_key)

            if anchor_names:
                target_text = _extract_box_text(box)
                target_counters = dict(props.get("_counters", {}))
                for anchor_key in anchor_names:
                    if anchor_key not in anchor_map:
                        border_box_y = (box.y + curr_dy) + getattr(
                            box, "margin_top", 0.0
                        )
                        page_idx = int(border_box_y / PAGE_HEIGHT)
                        local_y = border_box_y - (page_idx * PAGE_HEIGHT)

                        ensure_page(
                            pdf,
                            page_idx,
                            page_rules=page_rules,
                            page_names=page_names,
                        )

                        link_id = pdf.add_link()
                        pdf.set_link(link_id, y=local_y, page=page_idx + 1)
                        anchor_map[anchor_key] = (
                            link_id,
                            page_idx,
                            target_text,
                            target_counters,
                        )

            if hasattr(box, "children") and box.children:
                _collect(box.children, curr_dy)

    _collect(boxes, dy)
    return anchor_map


def draw_page_decorations_for_page(pdf: fpdf.FPDF, page_box: PageBox) -> None:
    """Draw ``@page`` background behind page content using ``page_box`` metrics."""
    style = page_box.page_style.style if page_box.page_style else {}
    bg_color = style.get("background-color")
    if bg_color and bg_color != "transparent":
        rgb = parse_color_optional(bg_color)
        if rgb:
            pdf.set_fill_color(*rgb)
            pdf.rect(0, 0, page_box.width, page_box.height, style="F")
            pdf.set_fill_color(0, 0, 0)


def draw_page_border_for_page(pdf: fpdf.FPDF, page_box: PageBox) -> None:
    """Draw ``@page`` border around the page content area in local coordinates."""
    style = page_box.page_style.style if page_box.page_style else {}
    if not style:
        return

    mt, mb, ml, mr = page_box.margins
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
        draw_borders(
            pdf,
            style,
            border_top_w,
            border_bottom_w,
            border_left_w,
            border_right_w,
            ml,
            mt,
            page_box.width - ml - mr,
            page_box.height - mt - mb,
        )


def draw_margin_boxes_for_page(
    pdf: fpdf.FPDF,
    page_box: PageBox,
    total_pages: int,
    anchor_map: dict | None = None,
    string_map: dict | None = None,
) -> None:
    """Draw ``@page`` border and margin boxes on the currently active page."""
    if string_map is None:
        string_map = {}

    pdf.c_margin = 0
    draw_page_border_for_page(pdf, page_box)

    margin_boxes = page_box.page_style.margin_boxes if page_box.page_style else {}
    if not margin_boxes:
        return

    page_idx = page_box.page_index
    mt, mb, ml, mr = page_box.margins
    content_w = page_box.content_width

    curr_strings: dict[str, str] = {}
    for p in range(page_idx + 1):
        if p in string_map:
            curr_strings.update(string_map[p])

    has_top_center = bool(
        margin_boxes.get("top-center", {}).get("content", "").strip()
        not in ("", "none")
    )
    has_bottom_center = bool(
        margin_boxes.get("bottom-center", {}).get("content", "").strip()
        not in ("", "none")
    )

    metrics = FontMetrics.get_instance()
    default_doc_family = None
    reg_fonts = getattr(metrics, "_registered_fonts_data", None)
    if reg_fonts:
        default_doc_family = next(iter(reg_fonts.values()))["family"]

    for mb_name, mb_style in margin_boxes.items():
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
                replacement = str(val[1] + 1) if isinstance(val, tuple) else "??"
            else:
                replacement = "??"
            content = content.replace(
                f"target-counter({target_id_raw}, page)", replacement
            )

        for q in ('"', "'", "“", "”", "‘", "’"):
            content = content.replace(q, "")

        if not content.strip():
            continue

        x, y, w, h = 0.0, 0.0, 0.0, 0.0
        align = mb_style.get("text-align", "center")

        top_side_w = content_w / 3.0 if has_top_center else content_w / 2.0
        bottom_side_w = content_w / 3.0 if has_bottom_center else content_w / 2.0

        if mb_name == "top-left":
            x, y, w, h = ml, 0.0, top_side_w, mt
            align = mb_style.get("text-align", "left")
        elif mb_name == "top-center":
            x, y, w, h = ml + content_w / 3.0, 0.0, content_w / 3.0, mt
            align = mb_style.get("text-align", "center")
        elif mb_name == "top-right":
            x, y, w, h = ml + content_w - top_side_w, 0.0, top_side_w, mt
            align = mb_style.get("text-align", "right")
        elif mb_name == "bottom-left":
            x, y, w, h = ml, page_box.height - mb, bottom_side_w, mb
            align = mb_style.get("text-align", "left")
        elif mb_name == "bottom-center":
            x, y, w, h = ml + content_w / 3.0, page_box.height - mb, content_w / 3.0, mb
            align = mb_style.get("text-align", "center")
        elif mb_name == "bottom-right":
            x, y, w, h = (
                ml + content_w - bottom_side_w,
                page_box.height - mb,
                bottom_side_w,
                mb,
            )
            align = mb_style.get("text-align", "right")
        else:
            continue

        draw_background(pdf, mb_style, x, y, w, h)

        effective_mb_style = mb_style
        if "font-family" not in mb_style and default_doc_family:
            effective_mb_style = {**mb_style, "font-family": default_doc_family}
        if "font-size" not in effective_mb_style:
            effective_mb_style = {**effective_mb_style, "font-size": "9pt"}

        family, fpdf_style, size = parse_font(effective_mb_style)
        color_str = mb_style.get("color", DEFAULT_COLOR)
        rgb = parse_color(color_str)
        r, g, b = rgb if rgb else (0, 0, 0)

        pdf.set_text_color(r, g, b)
        metrics.set_font_safe(pdf, family, size, fpdf_style)
        line_h = get_line_height(family, size, fpdf_style)

        v_align = mb_style.get("vertical-align", "middle").strip().lower()
        cell_y = y
        cell_h = h

        if v_align == "top":
            cell_h = line_h
        elif v_align == "bottom":
            cell_y = y + h - line_h
            cell_h = line_h

        variant = mb_style.get("font-variant", "normal").strip().lower()
        fpdf_align = {"left": "L", "center": "C", "right": "R"}.get(align, "C")

        if variant == "small-caps":
            small_size = size * SMALL_CAPS_RATIO
            total_w = 0.0
            char_widths: list[tuple[str, float, float]] = []
            for ch in content:
                is_small = ch.islower()
                draw_sz = small_size if is_small else size
                draw_ch = ch.upper() if is_small else ch
                metrics.set_font_safe(pdf, family, draw_sz, fpdf_style)
                try:
                    cw = pdf.get_string_width(draw_ch)
                except fpdf.errors.FPDFUnicodeEncodingException:
                    draw_ch = draw_ch.encode("latin-1", "replace").decode("latin-1")
                    cw = pdf.get_string_width(draw_ch)
                char_widths.append((draw_ch, draw_sz, cw))
                total_w += cw

            if fpdf_align == "R":
                cur_x = x + max(0.0, w - total_w)
            elif fpdf_align == "C":
                cur_x = x + max(0.0, (w - total_w) / 2.0)
            else:
                cur_x = x

            for draw_ch, draw_sz, cw in char_widths:
                metrics.set_font_safe(pdf, family, draw_sz, fpdf_style)
                pdf.set_xy(cur_x, cell_y)
                pdf.cell(w=cw, h=cell_h, text=draw_ch)
                cur_x += cw
        else:
            pdf.set_xy(x, cell_y)
            try:
                pdf.cell(w=w, h=cell_h, text=content, align=fpdf_align)
            except fpdf.errors.FPDFUnicodeEncodingException:
                safe_content = content.encode("latin-1", "replace").decode("latin-1")
                pdf.cell(w=w, h=cell_h, text=safe_content, align=fpdf_align)

    pdf.set_text_color(0, 0, 0)


def draw_page_decorations(
    pdf: fpdf.FPDF,
    page_idx: int,
    page_rules: list | None = None,
    page_names: dict | None = None,
) -> None:
    """Legacy helper: draw @page background behind page content."""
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
        rgb = parse_color_optional(bg_color)
        if rgb:
            pdf.set_fill_color(*rgb)
            pdf.rect(0, 0, page_w, page_h, style="F")


def draw_page_border(
    pdf: fpdf.FPDF,
    page_idx: int,
    page_rules: list | None = None,
    page_names: dict | None = None,
) -> None:
    """Legacy helper: draw @page border around the page content area."""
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
        draw_borders(
            pdf,
            style,
            border_top_w,
            border_bottom_w,
            border_left_w,
            border_right_w,
            ml,
            mt,
            page_w - ml - mr,
            page_h - mt - mb,
        )


def draw_page_margin_boxes(
    pdf: fpdf.FPDF,
    page_rules: list[PageRule],
    total_pages: int,
    anchor_map: dict | None = None,
    string_map: dict | None = None,
    page_names: dict[int, str] | None = None,
) -> None:
    """Legacy helper: draw @page borders and margin boxes across all pages."""
    from pypdfpatra.engine.layout.pagination import PageBox

    page_w, page_h = get_page_dimensions()
    if string_map is None:
        string_map = {}

    for page_idx in range(total_pages):
        pdf.page = page_idx + 1
        invalidate_fpdf_state(pdf)

        page_name = "default"
        if page_names and page_idx in page_names:
            page_name = page_names[page_idx]

        page_style = resolve_page_style(page_rules, page_idx, page_name=page_name)
        mt, mb, ml, mr = get_resolved_margins(page_rules, page_idx, page_name)
        tmp_page = PageBox(
            page_index=page_idx,
            page_name=page_name,
            width=page_w,
            height=page_h,
            margin_top=mt,
            margin_bottom=mb,
            margin_left=ml,
            margin_right=mr,
            page_style=page_style,
        )
        draw_margin_boxes_for_page(
            pdf,
            tmp_page,
            total_pages,
            anchor_map=anchor_map,
            string_map=string_map,
        )
