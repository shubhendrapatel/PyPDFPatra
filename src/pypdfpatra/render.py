"""
pypdfpatra.render
~~~~~~~~~~~~~~~~~
The rendering orchestrator that traverses the Cython layout tree and dispatches
to focused painters in ``pypdfpatra.rendering``.
"""

from __future__ import annotations

import re

import fpdf

from pypdfpatra.defaults import PAGE_HEIGHT
from pypdfpatra.engine.constants import (
    BOX_TYPE_IMAGE,
    BOX_TYPE_MARKER,
    BOX_TYPE_TABLE,
    BOX_TYPE_TEXT,
)
from pypdfpatra.engine.tree import Box
from pypdfpatra.rendering import (
    DEFAULT_RGB,
    collect_fixed_boxes,
    draw_background as _draw_background,
    draw_borders as _draw_borders,
    draw_image as _draw_image,
    draw_inline_backgrounds as _draw_inline_backgrounds,
    draw_page_border as _draw_page_border,
    draw_page_decorations as _draw_page_decorations,
    draw_page_margin_boxes,
    draw_text as _draw_text,
    ensure_page as _ensure_page,
    get_page_margins as _get_page_margins,
    invalidate_fpdf_state,
    register_anchors,
)

__all__ = [
    "DEFAULT_RGB",
    "collect_fixed_boxes",
    "draw_boxes",
    "draw_page_margin_boxes",
    "invalidate_fpdf_state",
    "register_anchors",
    "_apply_transform",
    "_draw_background",
    "_draw_borders",
    "_draw_image",
    "_draw_inline_backgrounds",
    "_draw_page_border",
    "_draw_page_decorations",
    "_draw_text",
    "_ensure_page",
    "_get_page_margins",
]

_STRING_SET_RE = re.compile(r"(\w+)\s+(content\(\)|(['\"]).*?\3)")


def _apply_transform(transform_matrix: list | None) -> tuple[float, float]:
    """Extract translation components (tx, ty) from a 2x3 affine matrix."""
    if not transform_matrix:
        return 0.0, 0.0
    return transform_matrix[4], transform_matrix[5]


def draw_boxes(
    pdf: fpdf.FPDF,
    boxes: list[Box],
    dx: float = 0.0,
    dy: float = 0.0,
    anchor_map: dict | None = None,
    skip_fixed: bool = False,
    string_map: dict | None = None,
    page_rules: list | None = None,
    page_names: dict | None = None,
) -> None:
    """Recursively walk the W3C Box Tree and dispatch painting commands."""
    # Use zero character margin for exact coordinate matching with layout.
    pdf.c_margin = 0
    if string_map is None:
        string_map = {}

    # Phase 9: Stacking Order (W3C Appendix E)
    def stacking_key(b: Box) -> tuple[int, int]:
        zi = getattr(b, "z_index", 0)
        pos = getattr(b, "position", "static")
        if pos != "static":
            return (0, zi) if zi < 0 else (2, zi)
        return (1, 0)

    sorted_boxes = sorted(boxes, key=stacking_key)

    for box in sorted_boxes:
        if box is None:
            continue
        if skip_fixed and getattr(box, "position", "static") == "fixed":
            continue

        style = getattr(box.node, "style", {})
        b_type = box.box_type

        border_left = getattr(box, "border_left", 0)
        border_right = getattr(box, "border_right", 0)
        border_top = getattr(box, "border_top", 0)
        border_bottom = getattr(box, "border_bottom", 0)
        padding_top = getattr(box, "padding_top", 0)
        padding_left = getattr(box, "padding_left", 0)

        tx, ty = _apply_transform(getattr(box, "transform_matrix", None))

        border_box_x = (box.x + dx) - padding_left - border_left + tx
        border_box_y = (box.y + dy) - padding_top - border_top + ty
        border_box_w = (
            border_left
            + padding_left
            + box.w
            + getattr(box, "padding_right", 0)
            + border_right
        )
        border_box_h = (
            border_top
            + padding_top
            + box.h
            + getattr(box, "padding_bottom", 0)
            + border_bottom
        )

        if b_type == BOX_TYPE_TABLE:
            caption_h = 0.0
            for child in box.children:
                if getattr(child.node, "tag", "") == "caption":
                    caption_h += (
                        child.h
                        + child.margin_top
                        + child.margin_bottom
                        + child.border_top
                        + child.border_bottom
                        + child.padding_top
                        + child.padding_bottom
                    )
            border_box_y += caption_h
            border_box_h -= caption_h

        is_fixed = getattr(box, "position", "static") == "fixed"

        _draw_background(
            pdf,
            style,
            border_box_x,
            border_box_y,
            border_box_w,
            border_box_h,
            page_rules=page_rules,
            page_names=page_names,
            skip_clipping=is_fixed,
        )

        _draw_borders(
            pdf,
            style,
            border_top,
            border_bottom,
            border_left,
            border_right,
            border_box_x,
            border_box_y,
            border_box_w,
            border_box_h,
            page_rules=page_rules,
            page_names=page_names,
            skip_clipping=is_fixed,
        )

        _draw_inline_backgrounds(
            pdf,
            box,
            style,
            dy=dy,
            page_rules=page_rules,
            page_names=page_names,
        )

        # Phase 11: Named Strings (string-set)
        string_set = style.get("string-set")
        if string_set:
            match = _STRING_SET_RE.search(string_set)
            if match:
                sname = match.group(1)
                val_raw = match.group(2)

                if val_raw == "content()":
                    text_content = ""
                    box_stack = [box]
                    while box_stack:
                        curr = box_stack.pop()
                        if curr.box_type == BOX_TYPE_TEXT:
                            text_content += curr.text_content
                        if getattr(curr, "children", None):
                            box_stack.extend(reversed(curr.children))
                else:
                    text_content = val_raw
                    for q in ('"', "'", "“", "”", "‘", "’"):
                        text_content = text_content.replace(q, "")

                page_idx = max(0, int((border_box_y - 1.0) / PAGE_HEIGHT))
                if page_idx not in string_map:
                    string_map[page_idx] = {}
                string_map[page_idx][sname] = text_content

        href = getattr(box.node, "props", {}).get("href")
        if href:
            page_idx = int(border_box_y / PAGE_HEIGHT)
            local_y = border_box_y - (page_idx * PAGE_HEIGHT)

            target = href
            if href.startswith("#") and anchor_map:
                target_id = href[1:]
                if target_id in anchor_map:
                    target = anchor_map[target_id]
                    if isinstance(target, tuple):
                        target = target[0]

            pdf.link(
                x=border_box_x, y=local_y, w=border_box_w, h=border_box_h, link=target
            )

        if b_type == BOX_TYPE_TEXT or b_type == BOX_TYPE_MARKER:
            _draw_text(
                pdf,
                box,
                style,
                border_box_x,
                border_box_y,
                border_top,
                border_left,
                anchor_map=anchor_map,
                page_rules=page_rules,
                page_names=page_names,
            )

        # Phase 7: PDF Bookmarks (Outlines) for Headings
        tag = getattr(box.node, "tag", "").lower()
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            level = int(tag[1]) - 1
            heading_text = ""
            for child in box.children:
                if child.box_type == BOX_TYPE_TEXT:
                    heading_text += child.text_content

            if heading_text:
                page_idx = int(border_box_y / PAGE_HEIGHT)
                local_y = border_box_y - (page_idx * PAGE_HEIGHT)
                _ensure_page(
                    pdf, page_idx, page_rules=page_rules, page_names=page_names
                )
                old_y = pdf.y
                pdf.y = local_y
                pdf.start_section(heading_text, level=level - 1)
                pdf.y = old_y

        if b_type == BOX_TYPE_IMAGE:
            _draw_image(
                pdf,
                box,
                style,
                border_box_x,
                border_box_y,
                border_top,
                border_left,
                page_rules=page_rules,
                page_names=page_names,
            )

        if box.children:
            draw_boxes(
                pdf,
                box.children,
                dx=dx + tx,
                dy=dy + ty,
                anchor_map=anchor_map,
                skip_fixed=skip_fixed,
                string_map=string_map,
                page_rules=page_rules,
                page_names=page_names,
            )

        if dy == 0.0 and b_type == BOX_TYPE_TABLE:
            thead_rows = getattr(box, "thead_rows", [])
            if thead_rows:
                start_page = int(border_box_y / PAGE_HEIGHT)
                end_page = int((border_box_y + border_box_h) / PAGE_HEIGHT)

                if end_page > start_page:
                    header_original_y = thead_rows[0].y
                    for p in range(start_page + 1, end_page + 1):
                        mt, _, _, _ = _get_page_margins(pdf, p, page_rules, page_names)
                        header_target_y = (p * PAGE_HEIGHT) + mt
                        repeat_dy = header_target_y - header_original_y
                        draw_boxes(
                            pdf,
                            thead_rows,
                            dx=dx,
                            dy=repeat_dy,
                            anchor_map=anchor_map,
                            page_rules=page_rules,
                            page_names=page_names,
                        )
