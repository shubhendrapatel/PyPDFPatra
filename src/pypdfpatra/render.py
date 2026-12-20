"""
pypdfpatra.render
~~~~~~~~~~~~~~~~~
The rendering orchestrator that paints paginated ``PageBox`` trees sequentially
onto ``fpdf2`` and dispatches to focused painters in ``pypdfpatra.rendering``.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import fpdf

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
    draw_margin_boxes_for_page as _draw_margin_boxes_for_page,
    draw_page_border as _draw_page_border,
    draw_page_decorations as _draw_page_decorations,
    draw_page_decorations_for_page as _draw_page_decorations_for_page,
    draw_page_margin_boxes,
    draw_text as _draw_text,
    ensure_page as _ensure_page,
    get_page_margins as _get_page_margins,
    invalidate_fpdf_state,
    register_anchors,
    register_page_anchors,
)
from pypdfpatra.rendering.page_chrome import _extract_box_text
from pypdfpatra.rendering.text import (
    PageTextBatch as _PageTextBatch,
    flush_text_batch as _flush_text_batch,
)

if TYPE_CHECKING:
    from pypdfpatra.engine.layout.pagination import PageBox

__all__ = [
    "DEFAULT_RGB",
    "collect_fixed_boxes",
    "draw_boxes",
    "draw_pages",
    "draw_page_margin_boxes",
    "invalidate_fpdf_state",
    "register_anchors",
    "register_page_anchors",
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


def draw_pages(
    pdf: fpdf.FPDF,
    pages: list[PageBox],
    page_rules: list | None = None,
) -> None:
    """Paint ``pages`` 1..N sequentially without ``pdf.page`` jumping.

    Pre-registers all internal ``#id`` link anchors before creating pages so
    forward links resolve on page 1, then paints each page in strict CSS
    layering order:
    1. ``@page`` background decorations
    2. Page-local normal flow and positioned boxes (``page_box.children``)
    3. Page-local ``position: fixed`` overlays (``page_box.fixed_children``)
    4. ``@page`` border and margin boxes (``@top-left`` .. ``@bottom-right``)
    """
    if not pages:
        return

    # Register all #anchor link targets upfront so forward links work on page 1.
    anchor_map = register_page_anchors(pdf, pages)
    string_map: dict[int, dict[str, str]] = {}
    total_pages = len(pages)

    for page_box in pages:
        # Each page gets its own PDF /MediaBox matching its resolved @page size.
        pdf.add_page(format=(page_box.width, page_box.height))
        invalidate_fpdf_state(pdf)
        pdf._patra_content_right = page_box.margin_left + page_box.content_width
        pdf._patra_text_batch = _PageTextBatch()

        # Layer 1: @page background behind all content.
        _draw_page_decorations_for_page(pdf, page_box)

        # Layer 2: Main page-local flow & positioned box tree.
        if page_box.children:
            draw_boxes(
                pdf,
                page_box.children,
                anchor_map=anchor_map,
                string_map=string_map,
                page_rules=page_rules,
                page_box=page_box,
            )
        _flush_text_batch(pdf)

        # Layer 3: position: fixed headers/footers stamped on this page.
        if page_box.fixed_children:
            draw_boxes(
                pdf,
                page_box.fixed_children,
                anchor_map=anchor_map,
                string_map=string_map,
                page_rules=page_rules,
                page_box=page_box,
            )
        _flush_text_batch(pdf)

        # Layer 4: @page border and running margin boxes above clipped content.
        _draw_margin_boxes_for_page(
            pdf,
            page_box,
            total_pages,
            anchor_map=anchor_map,
            string_map=string_map,
        )
        pdf._patra_text_batch = None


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
    page_box: PageBox | None = None,
) -> None:
    """Recursively walk a page-local W3C Box Tree and dispatch painting commands."""
    # Use zero character margin for exact coordinate matching with layout.
    pdf.c_margin = 0
    if string_map is None:
        string_map = {}

    current_page_idx = (
        page_box.page_index
        if page_box is not None
        else max(0, getattr(pdf, "page", 1) - 1)
    )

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

        if (
            style.get("background-color")
            or style.get("background-image")
            or border_top > 0
            or border_bottom > 0
            or border_left > 0
            or border_right > 0
        ):
            _flush_text_batch(pdf)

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
            page_box=page_box,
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
                        curr_tag = getattr(getattr(curr, "node", None), "tag", "")
                        if curr is not box and curr_tag in ("::before", "::after"):
                            continue
                        if curr.box_type == BOX_TYPE_TEXT:
                            text_content += curr.text_content
                        if getattr(curr, "children", None):
                            box_stack.extend(reversed(curr.children))
                else:
                    text_content = val_raw
                    for q in ('"', "'", "“", "”", "‘", "’"):
                        text_content = text_content.replace(q, "")

                if current_page_idx not in string_map:
                    string_map[current_page_idx] = {}
                string_map[current_page_idx][sname] = text_content

        href = getattr(box.node, "props", {}).get("href")
        if href:
            target = href
            if href.startswith("#"):
                target_id = href[1:]
                if anchor_map and target_id in anchor_map:
                    target = anchor_map[target_id]
                    if isinstance(target, tuple):
                        target = target[0]
                else:
                    # Skip unresolved internal fragment links rather than passing
                    # an unregistered "#name" destination that crashes fpdf2 output.
                    target = None

            if target is not None:
                pdf.link(
                    x=border_box_x,
                    y=border_box_y,
                    w=border_box_w,
                    h=border_box_h,
                    link=target,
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
            seen_headings = getattr(pdf, "_patra_seen_headings", None)
            if seen_headings is None:
                seen_headings = set()
                pdf._patra_seen_headings = seen_headings
            node_key = id(box.node)
            if node_key not in seen_headings:
                heading_text = _extract_box_text(box)
                if heading_text:
                    seen_headings.add(node_key)
                    raw_level = max(0, int(tag[1]) - 1)
                    last_level = getattr(pdf, "_patra_last_outline_level", -1)
                    # fpdf2 rejects skipped outline levels; clamp to last_level + 1.
                    level = min(raw_level, last_level + 1)
                    pdf._patra_last_outline_level = level
                    old_y = pdf.y
                    pdf.y = border_box_y
                    pdf.start_section(heading_text, level=level)
                    pdf.y = old_y

        if b_type == BOX_TYPE_IMAGE:
            _flush_text_batch(pdf)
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
                page_box=page_box,
            )
