"""
pypdfpatra.engine.layout.positioning
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
CSS Positioned Layout (position: absolute and position: fixed) helpers.
"""

from __future__ import annotations

import math

from pypdfpatra.engine.layout.common import PosCB
from pypdfpatra.engine.layout.inline import shift_box
from pypdfpatra.engine.page import PageGeometryTracker, get_page_tracker
from pypdfpatra.engine.tree import Box


def get_outer_width(box: Box) -> float:
    """Return total horizontal margin-box width of a box."""
    return (
        getattr(box, "margin_left", 0.0)
        + getattr(box, "border_left", 0.0)
        + getattr(box, "padding_left", 0.0)
        + box.w
        + getattr(box, "padding_right", 0.0)
        + getattr(box, "border_right", 0.0)
        + getattr(box, "margin_right", 0.0)
    )


def get_outer_height(box: Box) -> float:
    """Return total vertical margin-box height of a box."""
    return (
        getattr(box, "margin_top", 0.0)
        + getattr(box, "border_top", 0.0)
        + getattr(box, "padding_top", 0.0)
        + box.h
        + getattr(box, "padding_bottom", 0.0)
        + getattr(box, "border_bottom", 0.0)
        + getattr(box, "margin_bottom", 0.0)
    )


def layout_positioned_children(
    box: Box,
    pos_cb: PosCB,
    root_font_size: float = 12.0,
    current_page_name: str = "default",
    page_rules: list | None = None,
    page_tracker: PageGeometryTracker | None = None,
) -> None:
    """Lay out ``position: absolute`` and ``position: fixed`` children of ``box``.

    Fixed elements anchor to the full viewport of the page containing ``box``
    (resolved via ``page_tracker``), while absolute elements anchor to the
    padding box of their nearest positioned ancestor (``pos_cb``).
    """
    from .block import _resolve_box_geometry, layout_block_context
    from .table import layout_table_context

    if not box.children:
        return

    if page_tracker is None:
        page_tracker = get_page_tracker(page_rules)

    for child_box in box.children:
        child_pos = getattr(child_box, "position", "static")
        if child_pos not in ("absolute", "fixed"):
            continue

        child_style = getattr(child_box.node, "style", {}) if child_box.node else {}
        _resolve_box_geometry(
            child_box,
            pos_cb.w,
            child_style,
            pos_cb=pos_cb,
            root_font_size=root_font_size,
        )

        # Fixed elements anchor to the full page viewport; absolute elements
        # without a positioned ancestor (is_icb) anchor to the page area of the
        # page where they appear in flow; otherwise anchor to the nearest
        # positioned ancestor's padding box.
        if child_pos == "fixed":
            curr_page = page_tracker.page_for_y(box.y, current_page_name)
            ref_x = 0.0
            ref_y = curr_page.virtual_y_start
            ref_w = curr_page.width
            ref_h = curr_page.height
        elif pos_cb.is_icb:
            anchor_y = child_box.y if child_box.y > 0.0 else box.y
            curr_page = page_tracker.page_for_y(anchor_y, current_page_name)
            ref_x = curr_page.margin_left
            ref_y = curr_page.content_top
            ref_w = curr_page.content_width
            ref_h = curr_page.content_height
        else:
            ref_x, ref_y, ref_w, ref_h = pos_cb.x, pos_cb.y, pos_cb.w, pos_cb.h

        # Non-ICB containing block prevents nested positioned children from
        # resetting their horizontal baseline to document page margins.
        cb_for_child = PosCB(ref_x, ref_y, ref_w, ref_h)

        # Initial X coordinate from left / right offsets
        if not math.isnan(child_box.left):
            init_x = ref_x + child_box.left
        elif not math.isnan(child_box.right):
            init_x = ref_x + ref_w - get_outer_width(child_box) - child_box.right
        else:
            init_x = ref_x

        # Initial Y coordinate from top / bottom offsets
        if not math.isnan(child_box.top):
            init_y = ref_y + child_box.top
        elif not math.isnan(child_box.bottom):
            init_y = ref_y + ref_h - get_outer_height(child_box) - child_box.bottom
        else:
            init_y = ref_y

        # Lay out the positioned child using its appropriate formatting context
        if child_box.__class__.__name__ == "TableBox":
            layout_table_context(
                child_box,
                init_x,
                init_y,
                child_box.w,
                root_font_size=root_font_size,
                current_page_name=current_page_name,
                page_rules=page_rules,
                pos_cb=cb_for_child,
                page_tracker=page_tracker,
            )
        elif child_box.__class__.__name__ == "ImageBox":
            from pypdfpatra.engine.layout.block import _resolve_image_box_size

            _resolve_image_box_size(
                child_box,
                ref_w,
                child_style,
                root_font_size=root_font_size,
                clamp_to_container=False,
            )
            child_box.x = init_x
            child_box.y = init_y
        else:
            layout_block_context(
                child_box,
                init_x,
                init_y,
                child_box.w,
                pos_cb=cb_for_child,
                root_font_size=root_font_size,
                current_page_name=current_page_name,
                page_rules=page_rules,
                is_root=False,
                page_tracker=page_tracker,
            )

        # Post-layout adjustment for right/bottom anchoring once intrinsic
        # width/height have been finalized.
        dx = 0.0
        dy = 0.0

        if not math.isnan(child_box.right) and math.isnan(child_box.left):
            target_x = ref_x + ref_w - get_outer_width(child_box) - child_box.right
            dx = target_x - child_box.x

        if not math.isnan(child_box.bottom) and math.isnan(child_box.top):
            target_y = ref_y + ref_h - get_outer_height(child_box) - child_box.bottom
            dy = target_y - child_box.y

        if dx != 0 or dy != 0:
            shift_box(child_box, dx, dy)
