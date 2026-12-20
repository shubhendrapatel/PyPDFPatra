"""
pypdfpatra.engine.layout.box_generator
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
Converts the parsed DOM Tree (Nodes) into a W3C Render Tree (Boxes).

The Box tree is the actual structure used for layout and painting.
Elements with `display: none` are dropped. Nodes are converted into:
- Block Box (`display: block` or `list-item`)
- Inline Box (`display: inline`)
- Text Box (`tag == 'text'`)
"""

from __future__ import annotations

import re

from pypdfpatra.engine.font_metrics import parse_font
from pypdfpatra.engine.image import get_image_info
from pypdfpatra.engine.styling.transform_matrix import (
    compose_transforms,
    normalize_matrix,
)
from pypdfpatra.engine.styling.transform_parser import (
    normalize_length_to_pixels,
    parse_transform_string,
)
from pypdfpatra.engine.tree import (
    BlockBox,
    Box,
    ImageBox,
    InlineBlockBox,
    InlineBox,
    MarkerBox,
    Node,
    TableBox,
    TableCellBox,
    TableRowBox,
    TableRowGroupBox,
    TextBox,
)

_COUNTER_CALL_RE = re.compile(r"counter\(\s*([a-zA-Z0-9_-]+)\s*\)")


def _apply_css_counters(style: dict, counters: dict[str, int]) -> None:
    """Apply CSS ``counter-reset`` and ``counter-increment`` declarations."""
    reset_val = style.get("counter-reset", "").strip()
    if reset_val and reset_val.lower() != "none":
        tokens = reset_val.split()
        idx = 0
        while idx < len(tokens):
            name = tokens[idx]
            val = 0
            if idx + 1 < len(tokens):
                try:
                    val = int(tokens[idx + 1])
                    idx += 1
                except ValueError:
                    pass
            counters[name] = val
            idx += 1

    inc_val = style.get("counter-increment", "").strip()
    if inc_val and inc_val.lower() != "none":
        tokens = inc_val.split()
        idx = 0
        while idx < len(tokens):
            name = tokens[idx]
            step = 1
            if idx + 1 < len(tokens):
                try:
                    step = int(tokens[idx + 1])
                    idx += 1
                except ValueError:
                    pass
            counters[name] = counters.get(name, 0) + step
            idx += 1


def generate_box_tree(
    node: Node,
    base_url: str = "",
    _list_index: int = None,
    _counters: dict[str, int] | None = None,
) -> Box | None:
    """
    Recursively processes an HTML DOM Node and generates the appropriate W3C
    Formatting Context Box geometries based on the computed CSS `display` style.
    """
    if not isinstance(node, Node):
        return None
    if _counters is None:
        _counters = {}

    style = getattr(node, "style", {})
    float_mode = style.get("float", "none").strip().lower()
    display = style.get("display", "inline").strip().lower()

    if float_mode != "none" and display != "none":
        # W3C: Floating elements compute their display to 'block'
        display = "block"

    if display == "none":
        return None  # Node and its children generate no boxes

    tag = getattr(node, "tag", "")
    if tag != "#text":
        _apply_css_counters(style, _counters)
        if _counters:
            props = getattr(node, "props", None)
            if isinstance(props, dict):
                props["_counters"] = dict(_counters)

    # Process form inputs (synthesize text children representing their values)
    if tag in ("input", "textarea") and display != "none":
        # Form inputs don't usually have children in the DOM, so synthesize one
        value = (
            getattr(node, "props", {}).get("value")
            or getattr(node, "props", {}).get("placeholder")
            or ""
        )
        if tag == "textarea" and not value and getattr(node, "children", []):
            # For textarea, content might actually be a DOM child
            pass
        elif value:
            text_node = Node(tag="#text", props={})
            text_node.style = {"content": value}
            node.children = [text_node]

    # Determine the fundamental W3C box type and instantiate the Box geometry object
    if tag == "#text":
        box = TextBox(text_content=style.get("content", ""), node=node)
    elif tag == "img":
        # Replaced elements always create an ImageBox regardless of display
        # (e.g. ``img { display: block; }``).
        src = getattr(node, "props", {}).get("src", "")
        alt_text = getattr(node, "props", {}).get("alt", "")

        info = get_image_info(src, base_url)

        img_w = info["width"] if info else 100.0  # Default fallback box
        img_h = info["height"] if info else 100.0

        box = ImageBox(
            img_src=info["src"] if info else src,
            image_w=img_w,
            image_h=img_h,
            alt_text=alt_text,
            node=node,
        )
    elif display in ("block", "list-item"):
        box = BlockBox(node=node)
    elif display == "inline-block":
        box = InlineBlockBox(node=node)
    elif display == "table":
        box = TableBox(node=node)
    elif display == "flex":
        box = BlockBox(node=node)
    elif display in ("table-row-group", "table-header-group", "table-footer-group"):
        box = TableRowGroupBox(node=node)
    elif display == "table-row":
        box = TableRowBox(node=node)
    elif display == "table-cell":
        box = TableCellBox(node=node)
    else:
        # Defaults to inline for spans, anchors, strong, etc.
        box = InlineBox(node=node)

    # Pre-calculate font once and store it on the box for the renderer
    # This prevents redundant parse_font() calls in hot loops.
    box.computed_font = parse_font(style)

    # Leaf text boxes have no children, markers, pseudos, positioning, or transforms
    if tag == "#text":
        return box

    # Leaf replaced elements (e.g. ImageBox) have children=None; only populate
    # child boxes, list markers, and pseudo-elements for container boxes.
    if box.children is not None:
        # Process children, keeping track of list items for ol/ul tags
        child_li_counter = 1
        if tag == "ol" or tag == "ul":
            start_val = getattr(node, "props", {}).get("start")
            if start_val is not None:
                try:
                    child_li_counter = int(start_val)
                except ValueError:
                    pass

        for child in getattr(node, "children", []):
            if isinstance(child, Node):
                child_style = getattr(child, "style", {})
                child_display = child_style.get("display", "inline").strip().lower()

                # Pass counter down only if it's a list item
                if child_display == "list-item" or getattr(child, "tag", "") == "li":
                    child_box = generate_box_tree(
                        child,
                        base_url,
                        _list_index=child_li_counter,
                        _counters=_counters,
                    )
                    child_li_counter += 1
                else:
                    child_box = generate_box_tree(
                        child, base_url, _counters=_counters
                    )

                if child_box is not None:
                    if getattr(child_box, "position", "static").startswith("running("):
                        # Remove from normal flow
                        pass
                    else:
                        box.children.append(child_box)

        # 3. Generate MarkerBox for list-items
        if display == "list-item":
            _inject_list_marker(box, style, _list_index)

        # 4. Generate Pseudo-Elements (Phase 8 - Refactored)
        _process_pseudo_elements(node, box, base_url, _counters)

    # 5. Populate Positioning fields (Phase 9)
    pos = style.get("position", "static").strip().lower()
    box.position = pos

    if pos.startswith("running("):
        # We mark it as running and keep it for now.
        # The caller (generate_box_tree) will decide whether to include it in children.
        pass

    # Just set z_index if present.
    try:
        box.z_index = int(style.get("z-index", "0"))
    except ValueError:
        box.z_index = 0

    box.float_mode = float_mode
    box.clear_mode = style.get("clear", "none").strip().lower()

    # 6. Parse and compute CSS Transform (Phase 9b)
    # Transforms are visual-only and do not affect layout
    transform_str = style.get("transform", "none").strip().lower()
    if transform_str and transform_str != "none":
        try:
            # Parse transform property value into structured format
            transforms = parse_transform_string(transform_str)

            if transforms:
                # 6.5 Resolve font sizes for em/rem normalization
                # Find root font size for 'rem'
                root_node = node
                while root_node.parent:
                    root_node = root_node.parent
                _, _, resolved_root_font_size = parse_font(root_node.style)

                # Find current and parent font size for 'em'
                parent_style = getattr(node.parent, "style", {}) if node.parent else {}
                _, _, parent_font_size = parse_font(
                    parent_style, base_size=resolved_root_font_size
                )
                _, _, current_font_size = parse_font(style, base_size=parent_font_size)

                # Normalize length values
                for t in transforms:
                    if "units" in t:
                        normalized_args = []
                        for i, arg in enumerate(t["args"]):
                            if i < len(t["units"]):
                                unit = t["units"][i]
                                normalized_args.append(
                                    normalize_length_to_pixels(
                                        arg,
                                        unit,
                                        ref_font_size=current_font_size,
                                        root_font_size=resolved_root_font_size,
                                    )
                                )
                            else:
                                normalized_args.append(arg)
                        t["args"] = normalized_args
                        del t["units"]

                # Compose multiple transforms into a single matrix
                matrix = compose_transforms(transforms)

                # Normalize matrix to avoid floating-point precision issues
                matrix = normalize_matrix(matrix)

                # Store the transformation matrix
                box.transform_matrix = matrix
        except Exception as e:
            # Log error but continue (graceful degradation)
            import warnings

            warnings.warn(
                f"Failed to parse transform property: {e}",
                UserWarning,
                stacklevel=2,
            )
            box.transform_matrix = None

    return box


def _merge_pseudo_style(node: Node, pseudo_style: dict) -> dict:
    """Inherit typography properties from the host element into a pseudo-element."""
    inherited_keys = (
        "font-family",
        "font-size",
        "font-weight",
        "font-style",
        "font-variant",
        "color",
        "line-height",
        "letter-spacing",
        "text-transform",
        "text-align",
    )
    host_style = getattr(node, "style", {}) or {}
    merged = {k: host_style[k] for k in inherited_keys if k in host_style}
    merged.update(pseudo_style)
    return merged


def _resolve_pseudo_content(
    raw_content: str, node: Node, counters: dict[str, int]
) -> str:
    """Resolve CSS ``content`` tokens: quoted strings, ``attr()``, ``counter()``."""
    import tinycss2

    def _resolve_attr(match: re.Match) -> str:
        attr_name = match.group(1)
        return getattr(node, "props", {}).get(attr_name, "")

    def _resolve_counter(match: re.Match) -> str:
        cname = match.group(1)
        return str(counters.get(cname, 0))

    tokens = tinycss2.parse_component_value_list(raw_content, skip_comments=True)
    parts: list[str] = []
    for tok in tokens:
        t_type = getattr(tok, "type", "")
        if t_type == "whitespace":
            continue
        if t_type == "string":
            parts.append(tok.value)
        else:
            serialized = tok.serialize() if hasattr(tok, "serialize") else str(tok)
            serialized = re.sub(r"attr\((\w+)\)", _resolve_attr, serialized)
            serialized = _COUNTER_CALL_RE.sub(_resolve_counter, serialized)
            parts.append(serialized)
    return "".join(parts)


def _build_pseudo_box(
    pseudo_name: str,
    pseudo_style: dict,
    node: Node,
    parent_box: Box,
    base_url: str,
    counters: dict[str, int],
) -> Box | None:
    """Construct either a container box (block/positioned) or inline TextBox."""
    raw_content = pseudo_style.get("content")
    if raw_content is None:
        return None
    if raw_content.strip().lower() in ("none", "normal"):
        return None

    content_val = _resolve_pseudo_content(raw_content, node, counters)
    merged_style = _merge_pseudo_style(node, pseudo_style)

    p_display = merged_style.get("display", "inline").strip().lower()
    p_position = merged_style.get("position", "static").strip().lower()
    is_block_container = isinstance(parent_box, BlockBox) and (
        p_display in ("block", "flex", "table")
        or p_position in ("absolute", "fixed")
    )

    if is_block_container:
        pseudo_node = Node(tag=f"::{pseudo_name}", props={})
        pseudo_node.parent = node
        pseudo_node.style = merged_style
        if p_position in ("absolute", "fixed") and p_display == "inline":
            pseudo_node.style["display"] = "block"
        if content_val:
            text_child = Node(tag="#text", props={})
            text_child.parent = pseudo_node
            text_child.style = _merge_pseudo_style(
                pseudo_node, {"content": content_val}
            )
            pseudo_node.children.append(text_child)
        return generate_box_tree(pseudo_node, base_url, _counters=counters)

    if not content_val:
        return None

    pseudo_node = Node(tag="#text", props={})
    pseudo_node.parent = node
    pseudo_node.style = merged_style
    pseudo_node.style["content"] = content_val
    return generate_box_tree(pseudo_node, base_url, _counters=counters)


def _process_pseudo_elements(
    node: Node,
    box: Box,
    base_url: str,
    counters: dict[str, int] | None = None,
) -> None:
    """
    Synthesizes virtual boxes for ::before and ::after pseudo-elements.
    """
    active_counters = counters if counters is not None else {}

    before_style = node.pseudos.get("before")
    if before_style and "content" in before_style:
        pseudo_box = _build_pseudo_box(
            "before", before_style, node, box, base_url, active_counters
        )
        if pseudo_box is not None:
            box.children.insert(0, pseudo_box)

    after_style = node.pseudos.get("after")
    if after_style and "content" in after_style:
        pseudo_box = _build_pseudo_box(
            "after", after_style, node, box, base_url, active_counters
        )
        if pseudo_box is not None:
            box.children.append(pseudo_box)


def _int_to_roman(n: int) -> str:
    """Converts an integer to a Roman numeral."""
    val = [1000, 900, 500, 400, 100, 90, 50, 40, 10, 9, 5, 4, 1]
    syb = ["M", "CM", "D", "CD", "C", "XC", "L", "XL", "X", "IX", "V", "IV", "I"]
    roman_num = ""
    i = 0
    while n > 0:
        for _ in range(n // val[i]):
            roman_num += syb[i]
            n -= val[i]
        i += 1
    return roman_num


def _int_to_alpha(n: int) -> str:
    """Converts an integer to an alphabetical sequence (A, B, ..., Z, AA, ...)."""
    alpha = ""
    while n > 0:
        n, rem = divmod(n - 1, 26)
        alpha = chr(ord("A") + rem) + alpha
    return alpha


def _inject_list_marker(box: Box, style: dict, _list_index: int):
    """Generates the bullet/number marker for a list item."""
    list_style_type = style.get("list-style-type", "disc").strip().lower()

    marker_content = "__disc__"
    if list_style_type == "circle":
        marker_content = "__circle__"
    elif list_style_type == "square":
        marker_content = "__square__"
    elif list_style_type in ("decimal", "decimal-leading-zero"):
        val = _list_index if _list_index is not None else 1
        if list_style_type == "decimal-leading-zero" and val < 10:
            marker_content = f"0{val}."
        else:
            marker_content = f"{val}."
    elif list_style_type == "lower-roman":
        val = _list_index if _list_index is not None else 1
        marker_content = f"{_int_to_roman(val).lower()}."
    elif list_style_type == "upper-roman":
        val = _list_index if _list_index is not None else 1
        marker_content = f"{_int_to_roman(val)}."
    elif list_style_type == "lower-alpha" or list_style_type == "lower-latin":
        val = _list_index if _list_index is not None else 1
        marker_content = f"{_int_to_alpha(val).lower()}."
    elif list_style_type == "upper-alpha" or list_style_type == "upper-latin":
        val = _list_index if _list_index is not None else 1
        marker_content = f"{_int_to_alpha(val)}."

    marker_box = MarkerBox(text_content=marker_content, node=box.node)
    box.children.insert(0, marker_box)
