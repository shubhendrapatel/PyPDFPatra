"""
pypdfpatra.engine.layout.flex
~~~~~~~~~~~~~~~~~~~~~~~~~~~~
W3C Flexbox Formatting Context (FFC) implementation.
"""

from __future__ import annotations

from pypdfpatra.engine.styling.utils import parse_css_length
from pypdfpatra.engine.tree import AnonymousBlockBox, Box

from .block import PosCB, layout_block_context
from .inline import shift_box


def _get_intrinsic_width(box: Box) -> float:
    """Finds the maximum content edge (max-content) of a box."""
    if box.__class__.__name__ == "TextBox":
        return box.w

    children = getattr(box, "children", [])
    if not children:
        return box.w if box.w > 0 else 0.0

    max_edge = 0.0
    for child in children:
        child_w = _get_intrinsic_width(child)
        child_x = getattr(child, "x", 0.0) or 0.0
        max_edge = max(max_edge, child_x + child_w)

    padding_r = getattr(box, "padding_right", 0.0)
    border_r = getattr(box, "border_right", 0.0)
    return max_edge + padding_r + border_r


def _get_outer_height(box: Box) -> float:
    """Returns the total vertical space occupied by a box (margin-box height)."""
    return (
        getattr(box, "margin_top", 0.0)
        + getattr(box, "border_top", 0.0)
        + getattr(box, "padding_top", 0.0)
        + box.h
        + getattr(box, "padding_bottom", 0.0)
        + getattr(box, "border_bottom", 0.0)
        + getattr(box, "margin_bottom", 0.0)
    )


def _get_outer_width(box: Box) -> float:
    """Returns the total horizontal space occupied by a box (margin-box width)."""
    return (
        getattr(box, "margin_left", 0.0)
        + getattr(box, "border_left", 0.0)
        + getattr(box, "padding_left", 0.0)
        + box.w
        + getattr(box, "padding_right", 0.0)
        + getattr(box, "border_right", 0.0)
        + getattr(box, "margin_right", 0.0)
    )


def _get_decorations_h(box: Box) -> float:
    """Returns the sum of borders and paddings."""
    return (
        getattr(box, "border_top", 0.0)
        + getattr(box, "padding_top", 0.0)
        + getattr(box, "padding_bottom", 0.0)
        + getattr(box, "border_bottom", 0.0)
    )


def layout_flex_context(
    box: Box,
    content_x: float,
    content_y: float,
    cb_w: float,
    pos_cb: PosCB = None,
    root_font_size: float = 12.0,
    current_page_name: str = "default",
    page_rules: list | None = None,
) -> tuple[float, str]:
    """
    Lays out children in a flex container.
    """
    # Flex items never establish an ICB context for their children
    if pos_cb:
        pos_cb = PosCB(pos_cb.x, pos_cb.y, pos_cb.w, pos_cb.h, is_icb=False)

    style = getattr(box.node, "style", {}) if box.node else {}
    flex_direction = style.get("flex-direction", "row").strip().lower()

    # Determine container's fixed content height using canonical CSS length parser
    container_fixed_h = 0.0
    style_h_str = str(style.get("height", "auto")).strip().lower()
    if style_h_str != "auto":
        parsed_h = parse_css_length(
            style_h_str,
            default_auto=0.0,
            root_font_size=root_font_size,
        )
        if parsed_h is not None:
            container_fixed_h = parsed_h

    # Gather flow children and sort by 'order'
    flow_children = [
        c
        for c in box.children
        if getattr(c, "position", "static") not in ("absolute", "fixed")
    ]
    flow_children.sort(key=lambda c: int(getattr(c.node, "style", {}).get("order", 0)))

    if "reverse" in flex_direction:
        flow_children.reverse()

    is_row = "row" in flex_direction

    if is_row:
        return _layout_flex_row(
            flow_children,
            box,
            content_x,
            content_y,
            cb_w,
            container_fixed_h,
            style,
            pos_cb,
            root_font_size,
            current_page_name,
            page_rules,
        )
    else:
        return _layout_flex_column(
            flow_children,
            box,
            content_x,
            content_y,
            cb_w,
            container_fixed_h,
            style,
            pos_cb,
            root_font_size,
            current_page_name,
            page_rules,
        )


def _layout_flex_row(
    flow_children,
    box,
    content_x,
    content_y,
    cb_w,
    container_fixed_h,
    style,
    pos_cb,
    root_font_size,
    current_page_name,
    page_rules,
):
    justify_content = style.get("justify-content", "flex-start").strip().lower()
    align_items = style.get("align-items", "stretch").strip().lower()
    align_content = style.get("align-content", "flex-start").strip().lower()
    flex_wrap = style.get("flex-wrap", "nowrap").strip().lower()

    lines = []
    current_line = []
    current_line_outer_w = 0.0

    # Step 1: Divide into lines
    for child_box in flow_children:
        child_style = getattr(child_box.node, "style", {})
        basis = child_style.get("flex-basis", "auto").strip().lower()

        if basis != "auto":
            parsed_basis = parse_css_length(
                basis,
                parent_value=cb_w,
                default_auto=None,
                root_font_size=root_font_size,
            )
            if parsed_basis is not None:
                child_box.w = parsed_basis
        elif basis == "auto":
            style_w = child_style.get("width", "auto")
            if style_w == "auto":
                _, current_page_name = layout_block_context(
                    child_box,
                    0,
                    0,
                    cb_w,
                    pos_cb=pos_cb,
                    root_font_size=root_font_size,
                    current_page_name=current_page_name,
                    page_rules=page_rules,
                )
                child_box.w = _get_intrinsic_width(child_box)
            else:
                _, current_page_name = layout_block_context(
                    child_box,
                    0,
                    0,
                    cb_w,
                    pos_cb=pos_cb,
                    root_font_size=root_font_size,
                    current_page_name=current_page_name,
                    page_rules=page_rules,
                )
        else:
            child_box.w = 0.0

        outer_w = _get_outer_width(child_box)
        if (
            flex_wrap in ("wrap", "wrap-reverse")
            and current_line
            and current_line_outer_w + outer_w > cb_w
        ):
            lines.append(current_line)
            current_line = []
            current_line_outer_w = 0.0

        current_line.append(child_box)
        current_line_outer_w += outer_w
    if current_line:
        lines.append(current_line)

    # Step 2: Distribution
    total_lines_h = 0.0
    line_configs = []
    for line in lines:
        lw = sum(_get_outer_width(c) for c in line)
        rem = cb_w - lw
        if rem > 0:
            total_grow = sum(
                float(getattr(c.node, "style", {}).get("flex-grow", 0)) for c in line
            )
            if total_grow > 0:
                for c in line:
                    grow = float(getattr(c.node, "style", {}).get("flex-grow", 0))
                    if grow > 0:
                        c.w += (grow / total_grow) * rem
                lw = sum(_get_outer_width(c) for c in line)
        elif rem < 0:
            total_overflow = abs(rem)
            total_scaled_shrink = sum(
                float(getattr(c.node, "style", {}).get("flex-shrink", 1)) * c.w
                for c in line
            )
            if total_scaled_shrink > 0:
                for c in line:
                    shrink = float(getattr(c.node, "style", {}).get("flex-shrink", 1))
                    factor = (shrink * c.w) / total_scaled_shrink
                    c.w = max(0.0, c.w - (factor * total_overflow))
                lw = sum(_get_outer_width(c) for c in line)

        # Re-layout at final width
        for c in line:
            _, current_page_name = layout_block_context(
                c,
                0,
                0,
                cb_w,
                pos_cb=pos_cb,
                override_w=c.w,
                root_font_size=root_font_size,
                current_page_name=current_page_name,
                page_rules=page_rules,
            )

        lh = max((_get_outer_height(c) for c in line), default=0.0)
        if len(lines) == 1 and container_fixed_h > lh:
            lh = container_fixed_h

        line_configs.append({"items": line, "lh": lh, "lw": lw})
        total_lines_h += lh

    # Step 3: Vertical line placement
    if flex_wrap == "wrap-reverse":
        line_configs.reverse()

    curr_y = content_y
    line_space = 0.0
    if container_fixed_h > total_lines_h:
        free_h = container_fixed_h - total_lines_h
        if align_content == "flex-end":
            curr_y += free_h
        elif align_content == "center":
            curr_y += free_h / 2
        elif align_content == "space-between" and len(line_configs) > 1:
            line_space = free_h / (len(line_configs) - 1)
        elif align_content == "space-around" and len(line_configs) > 0:
            line_space = free_h / len(line_configs)
            curr_y += line_space / 2
        elif align_content == "stretch" and len(line_configs) > 0:
            extra_per_line = free_h / len(line_configs)
            for config in line_configs:
                config["lh"] += extra_per_line

    # Step 4: Final positioning
    from pypdfpatra.defaults import PAGE_HEIGHT
    from pypdfpatra.engine.page import get_resolved_margins

    for config in line_configs:
        items, lh, lw = config["items"], config["lh"], config["lw"]

        # Phase 15: Predictive Break - If the entire line doesn't fit, move to next page
        current_page_idx = int(curr_y / PAGE_HEIGHT)
        _, mb, _, _ = get_resolved_margins(
            page_rules, current_page_idx, current_page_name
        )
        page_boundary = (current_page_idx + 1) * PAGE_HEIGHT - mb

        if curr_y + lh > page_boundary:
             target_page_idx = current_page_idx + 1
             next_mt, _, next_ml, next_mr = get_resolved_margins(
                 page_rules, target_page_idx, current_page_name
             )
             curr_y = target_page_idx * PAGE_HEIGHT + next_mt
             # Update content_x for the new page if it's the root/ICB flow
             if pos_cb and getattr(pos_cb, "is_icb", False):
                 from pypdfpatra.defaults import PAGE_WIDTH
                 content_x = next_ml
                 cb_w = PAGE_WIDTH - next_ml - next_mr

        curr_x = content_x
        item_space = 0.0
        rem_w = cb_w - lw
        if justify_content == "flex-end":
            curr_x += rem_w
        elif justify_content == "center":
            curr_x += rem_w / 2
        elif justify_content == "space-between" and len(items) > 1:
            item_space = rem_w / (len(items) - 1)

        for c in items:
            c_style = getattr(c.node, "style", {})
            c_align = c_style.get("align-self", "auto").strip().lower()
            if c_align == "auto":
                c_align = align_items

            # Settle height
            if c_align == "stretch":
                dec = _get_decorations_h(c)
                mt, mb = getattr(c, "margin_top", 0), getattr(c, "margin_bottom", 0)
                c.h = max(0.0, lh - dec - mt - mb)

            y_off = 0.0
            if c_align == "flex-end":
                y_off = lh - _get_outer_height(c)
            elif c_align == "center":
                y_off = (lh - _get_outer_height(c)) / 2

            # Global coordinate calculation
            ml = getattr(c, "margin_left", 0)
            bl = getattr(c, "border_left", 0)
            pl = getattr(c, "padding_left", 0)
            mt = getattr(c, "margin_top", 0)
            bt = getattr(c, "border_top", 0)
            pt = getattr(c, "padding_top", 0)

            target_x = curr_x + ml + bl + pl
            target_y = curr_y + y_off + mt + bt + pt

            shift_box(c, target_x - c.x, target_y - c.y)

            if c_align == "stretch":
                if isinstance(c, AnonymousBlockBox):
                    from .inline import layout_inline_context

                    _, current_page_name = layout_inline_context(
                        c,
                        c.x,
                        c.y,
                        c.w,
                        "left",
                        root_font_size=root_font_size,
                        current_page_name=current_page_name,
                        page_rules=page_rules,
                    )
                else:
                    _, current_page_name = layout_block_context(
                        c,
                        curr_x,
                        curr_y + y_off,
                        cb_w,
                        pos_cb=pos_cb,
                        override_w=c.w,
                        override_h=c.h,
                        root_font_size=root_font_size,
                        current_page_name=current_page_name,
                        page_rules=page_rules,
                    )

            curr_x += _get_outer_width(c) + item_space
        curr_y += lh + line_space

    return curr_y, current_page_name


def _layout_flex_column(
    flow_children,
    box,
    content_x,
    content_y,
    cb_w,
    container_fixed_h,
    style,
    pos_cb,
    root_font_size,
    current_page_name,
    page_rules,
) -> tuple[float, str]:
    justify_content = style.get("justify-content", "flex-start").strip().lower()
    align_items = style.get("align-items", "stretch").strip().lower()

    # Pass 1: Measure each column item in isolation at y=0 so page-break gaps
    # never inflate an item's intrinsic height.
    for c in flow_children:
        layout_block_context(
            c,
            0.0,
            0.0,
            cb_w,
            pos_cb=pos_cb,
            root_font_size=root_font_size,
            current_page_name=current_page_name,
            page_rules=page_rules,
        )

    total_h = sum(_get_outer_height(c) for c in flow_children)
    if container_fixed_h > total_h:
        rem_h = container_fixed_h - total_h
        # Apply grow (simplified)
        total_grow = sum(
            float(getattr(c.node, "style", {}).get("flex-grow", 0))
            for c in flow_children
        )
        if total_grow > 0:
            for c in flow_children:
                grow = float(getattr(c.node, "style", {}).get("flex-grow", 0))
                if grow > 0:
                    c.h += (grow / total_grow) * rem_h
            total_h = container_fixed_h

    # Apply justify-content vertical offset
    start_y = content_y
    if container_fixed_h > total_h:
        if justify_content == "flex-end":
            start_y += container_fixed_h - total_h
        elif justify_content == "center":
            start_y += (container_fixed_h - total_h) / 2.0

    # Pass 2: Place each item vertically with page-break checks and cross-axis alignment
    from pypdfpatra.defaults import PAGE_HEIGHT
    from pypdfpatra.engine.page import get_resolved_margins

    from .inline import shift_box

    curr_y = start_y

    for c in flow_children:
        c_style = getattr(c.node, "style", {})
        c_align = c_style.get("align-self", "auto").strip().lower()
        if c_align == "auto":
            c_align = align_items

        # Predictive page break: move the whole column item to the next page
        # if it would cross the current page's bottom margin.
        item_outer_h = _get_outer_height(c)
        current_page_idx = int(curr_y / PAGE_HEIGHT)
        _, mb, _, _ = get_resolved_margins(
            page_rules, current_page_idx, current_page_name
        )
        page_boundary = (current_page_idx + 1) * PAGE_HEIGHT - mb

        if curr_y + item_outer_h > page_boundary:
            target_page_idx = current_page_idx + 1
            next_mt, _, _, _ = get_resolved_margins(
                page_rules, target_page_idx, current_page_name
            )
            curr_y = target_page_idx * PAGE_HEIGHT + next_mt

        # For stretched items, expand content width to fill the container minus
        # horizontal margins, borders, and padding.
        if c_align == "stretch":
            horizontal_chrome = (
                getattr(c, "margin_left", 0)
                + getattr(c, "margin_right", 0)
                + getattr(c, "border_left", 0)
                + getattr(c, "border_right", 0)
                + getattr(c, "padding_left", 0)
                + getattr(c, "padding_right", 0)
            )
            c.w = cb_w - horizontal_chrome

        # Finalize layout at the resolved margin-box origin (content_x, curr_y).
        _, current_page_name = layout_block_context(
            c,
            content_x,
            curr_y,
            cb_w,
            pos_cb=pos_cb,
            override_w=c.w,
            override_h=c.h,
            root_font_size=root_font_size,
            current_page_name=current_page_name,
            page_rules=page_rules,
        )

        # Apply horizontal cross-axis shift for non-stretched alignments.
        if c_align == "flex-end":
            dx = cb_w - _get_outer_width(c)
            if dx > 0:
                shift_box(c, dx, 0)
        elif c_align == "center":
            dx = (cb_w - _get_outer_width(c)) / 2.0
            if dx > 0:
                shift_box(c, dx, 0)

        curr_y += _get_outer_height(c)

    return max(curr_y, content_y + container_fixed_h), current_page_name
