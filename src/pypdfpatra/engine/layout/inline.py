"""
pypdfpatra.engine.layout.inline
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
Implements the W3C Inline Formatting Context (IFC).
"""

import re
from functools import lru_cache

import pyphen

from pypdfpatra.defaults import SMALL_CAPS_RATIO
from pypdfpatra.engine.font_metrics import GLYPH_UNIT_SCALE, FontMetrics, parse_font
from pypdfpatra.engine.page import PageGeometryTracker, get_page_tracker
from pypdfpatra.engine.styling.utils import parse_css_length
from pypdfpatra.engine.tree import Box, LineBox, Node, TextBox

from .common import PosCB

_pyphen_cache = {}
_TOKEN_SPLIT_RE = re.compile(
    r"(target-counter\s*\(.*?\)|[ \t\n\r]+)", re.IGNORECASE
)
_HYPHEN_SPLIT_RE = re.compile(r"(?<=-)")


def _get_pyphen(lang: str = "en"):
    if lang not in _pyphen_cache:
        try:
            _pyphen_cache[lang] = pyphen.Pyphen(lang=lang)
        except Exception:
            _pyphen_cache[lang] = pyphen.Pyphen(lang="en")
    return _pyphen_cache[lang]


def _get_lang(node):
    curr = node
    while curr:
        if hasattr(curr, "props"):
            lang = curr.props.get("lang")
            if lang:
                return lang
        curr = getattr(curr, "parent", None)
    return "en"


# Removed - functionality merged into _flatten_inline


def _calculate_inline_bg_regions(line_box: LineBox) -> None:
    """
    After a LineBox is populated, traverse its children to calculate
    background regions for InlineBox ancestors of TextBoxes.

    This stores the bounding rectangles on each InlineBox's _inline_bg_regions
    property without modifying the line_box.children structure.
    """
    if not hasattr(line_box, "children") or not line_box.children:
        return

    # Build a mapping of (InlineBox, y_position) -> list of TextBoxes
    inline_regions = {}

    for child in line_box.children:
        if isinstance(child, TextBox):
            # Get inline parent from node.props (stored during flattening)
            parent_inline = None
            if child.node and hasattr(child.node, "props"):
                parent_inline = child.node.props.get("_inline_parent_box")

            if parent_inline and parent_inline.__class__.__name__ == "InlineBox":
                # Round y to group TextBoxes on same baseline
                y_key = round(child.y, 2)
                key = (id(parent_inline), y_key)
                if key not in inline_regions:
                    inline_regions[key] = (parent_inline, [])
                inline_regions[key][1].append(child)

    # For each inline box, calculate its background regions
    for (_inline_id, _y_pos), (inline_box, text_boxes) in inline_regions.items():
        if not text_boxes:
            continue

        # Sort text boxes by x position
        text_boxes_sorted = sorted(text_boxes, key=lambda tb: tb.x)

        # Group consecutive text boxes that should be in one background region
        regions = []
        current_region_boxes = [text_boxes_sorted[0]]

        for tb in text_boxes_sorted[1:]:
            prev_box = current_region_boxes[-1]
            # Check if this box is adjacent or overlapping with previous
            # Allow small gap for spacing
            gap = tb.x - (prev_box.x + prev_box.w)
            if gap <= 0.5:  # Adjacent or overlapping
                current_region_boxes.append(tb)
            else:
                # Start a new region
                regions.append(current_region_boxes)
                current_region_boxes = [tb]

        if current_region_boxes:
            regions.append(current_region_boxes)

        # Calculate bounding box for each region
        bg_regions = []
        for region_boxes in regions:
            min_x = min(tb.x for tb in region_boxes)
            max_x = max(tb.x + tb.w for tb in region_boxes)
            min_y = min(tb.y for tb in region_boxes)
            max_y = max(tb.y + tb.h for tb in region_boxes)

            # Add padding from inline box's padding
            padding_left = getattr(inline_box, "padding_left", 0.0)
            padding_right = getattr(inline_box, "padding_right", 0.0)
            padding_top = getattr(inline_box, "padding_top", 0.0)
            padding_bottom = getattr(inline_box, "padding_bottom", 0.0)

            x = min_x - padding_left
            y = min_y - padding_top
            w = (max_x - min_x) + padding_left + padding_right
            h = (max_y - min_y) + padding_top + padding_bottom

            bg_regions.append((x, y, w, h))

        # Store regions on the inline box
        if hasattr(inline_box, "_inline_bg_regions"):
            inline_box._inline_bg_regions = bg_regions
        else:
            # Should be initialized in tree.pyx
            pass


def _collect_inline_anchors(box: Box) -> list[str]:
    """Return ``id`` / ``<a name>`` anchor names defined on an inline box."""
    node = box.node
    if node is None:
        return []
    props = getattr(node, "props", None)
    if not props:
        return []
    anchors: list[str] = []
    node_id = props.get("id")
    if node_id:
        anchors.append(node_id)
    if getattr(node, "tag", "").lower() == "a":
        a_name = props.get("name")
        if a_name and a_name not in anchors:
            anchors.append(a_name)
    return anchors


def _flatten_inline(
    boxes: list[Box],
    parent_inline=None,
    empty_anchors: list[str] | None = None,
) -> list[Box]:
    """
    Flattens nested InlineBox wrappers into a 1D sequence for line wrapper.
    Also tracks inline parent on each TextBox for background-color support,
    and preserves ``href`` / ``id`` / ``<a name>`` metadata across flattening.
    Stores parent reference in node.props (Cython objects lack __dict__).
    """
    flat = []
    for b in boxes:
        if isinstance(b, TextBox):
            # Store the inline parent in node.props for later background calculation
            if b.node and hasattr(b.node, "props"):
                b.node.props["_inline_parent_box"] = parent_inline
            flat.append(b)
        elif b.__class__.__name__ == "InlineBox":
            href = getattr(b.node, "props", {}).get("href")
            anchors = _collect_inline_anchors(b)
            children = _flatten_inline(
                b.children, parent_inline=b, empty_anchors=empty_anchors
            )
            if href:
                for c in children:
                    # Inherit the anchor's href if the child node doesn't have one
                    if c.node and "href" not in c.node.props:
                        c.node.props["href"] = href
            if anchors:
                attached = False
                for c in children:
                    if c.node and hasattr(c.node, "props"):
                        existing = c.node.props.get("_anchors")
                        if existing is None:
                            c.node.props["_anchors"] = list(anchors)
                        else:
                            for key in anchors:
                                if key not in existing:
                                    existing.append(key)
                        attached = True
                        break
                if not attached and empty_anchors is not None:
                    empty_anchors.extend(anchors)
            flat.extend(children)
        elif b.__class__.__name__ == "LineBox":
            flat.extend(_flatten_inline(b.children, parent_inline, empty_anchors))
        else:
            # Store parent reference for non-TextBox children too
            if b.node and hasattr(b.node, "props"):
                b.node.props["_inline_parent_box"] = parent_inline
            flat.append(b)
    return flat


def shift_box(b: Box, dx: float, dy: float) -> None:
    """Recursively shift a box and all of its descendants by (dx, dy)."""
    b.x += dx
    b.y += dy

    # Leaf boxes (TextBox, ImageBox, MarkerBox) store children=None.
    children = b.children
    if children:
        for child in children:
            shift_box(child, dx, dy)


def _commit_line(
    current_line_boxes: list[tuple[Box, float, float]],
    line_x: float,
    current_y: float,
    line_w: float,
    parent_box: Box,
    text_align: str = "left",
    is_last_line: bool = False,
    current_page_name: str = "default",
    page_rules: list | None = None,
    float_manager: object = None,
    page_tracker: PageGeometryTracker | None = None,
) -> tuple[float, float]:
    """
    Constructs a LineBox from the accumulated inline boxes and appends it to the parent.
    Returns (consumed_max_h, new_y_bottom).
    """
    if not current_line_boxes:
        return 0.0, current_y

    # Create the LineBox container
    line_box = LineBox(node=None)
    line_box.x = line_x
    line_box.w = line_w

    # Determine line height (max height of outer box dimensions)
    max_h = 0.0
    for item in current_line_boxes:
        _, _, outer_h = item
        if outer_h > max_h:
            max_h = outer_h

    if max_h == 0:
        max_h = 20.0

    # Pagination: move lines to next page if they overflow current boundary.
    tracker = page_tracker if page_tracker is not None else get_page_tracker(page_rules)
    curr_page = tracker.page_for_y(current_y, current_page_name)

    if current_y + max_h > curr_page.content_bottom:
        next_page = tracker.next_page(curr_page.page_index, current_page_name)
        current_y = next_page.content_top

    line_box.y = current_y
    line_box.h = max_h

    # Center horizontally if needed. Right now, W3C aligned left.
    text_align = text_align.strip().lower()

    # Calculate total line width
    total_line_width = 0.0
    if current_line_boxes:
        last_box, last_w, _ = current_line_boxes[-1]
        total_line_width = (last_box.x + last_w) - line_x

    # Calculate horizontal shift
    dx = 0.0
    if text_align == "center":
        dx = max(0.0, (line_w - total_line_width) / 2.0)
    elif text_align == "right":
        dx = max(0.0, line_w - total_line_width)
    elif text_align == "justify":
        # W3C: last line of a paragraph is NOT justified by default (text-align-last).
        if not is_last_line and len(current_line_boxes) > 1:
            extra_total = line_w - total_line_width
            # Only justify if there's a reasonable amount of text (avoid weird gaps)
            if extra_total > 0 and extra_total < (line_w * 0.4):
                gap_per_word = extra_total / (len(current_line_boxes) - 1)
                for i, (child, _, _) in enumerate(current_line_boxes):
                    shift_box(child, i * gap_per_word, 0)
                total_line_width = line_w

    for item in current_line_boxes:
        child, _, outer_h = item
        # Align bottom of outer box to bottom of line box
        target_outer_y = current_y + (max_h - outer_h)

        if isinstance(child, TextBox):
            # Fast path for leaf TextBoxes: no margin/border/padding/children
            child.x += dx
            child.y = target_outer_y
        else:
            target_content_y = (
                target_outer_y
                + getattr(child, "margin_top", 0)
                + getattr(child, "border_top", 0)
                + getattr(child, "padding_top", 0)
            )
            shift_box(child, dx, target_content_y - child.y)

        # Coalesce adjacent contiguous TextBoxes from the same DOM node into
        # a single text run so layout uses fewer Box objects and fpdf2 emits
        # one pdf.text() call per run instead of one per word/space.
        if (
            line_box.children
            and isinstance(child, TextBox)
            and isinstance(line_box.children[-1], TextBox)
            and child.node is line_box.children[-1].node
            and child.computed_font == line_box.children[-1].computed_font
            and (
                (child.h == 0.0 and child.text_content.isspace())
                or (
                    abs(child.y - line_box.children[-1].y) < 0.01
                    and abs(child.h - line_box.children[-1].h) < 0.01
                )
            )
            and abs((line_box.children[-1].x + line_box.children[-1].w) - child.x)
            < 0.05
            and (
                not child.node
                or child.node.style.get("letter-spacing", "normal").strip().lower()
                in ("normal", "0", "0px", "0pt")
            )
        ):
            prev = line_box.children[-1]
            prev.text_content += child.text_content
            prev.w = (child.x + child.w) - prev.x
        else:
            line_box.children.append(child)

    # Calculate background regions for inline elements (after positioning)
    _calculate_inline_bg_regions(line_box)

    parent_box.children.append(line_box)
    return max_h, current_y + max_h


@lru_cache(maxsize=2048)
def _hyphenate_word(lang: str, word: str) -> tuple[tuple[str, str], ...]:
    """Cached wrapper for pyphen hyphenation (materialized as tuple)."""
    dic = _get_pyphen(lang)
    return tuple(dic.iterate(word))


def _layout_fast_prose_text(
    content: str,
    child_node: object,
    computed_font: tuple[str, str, float],
    size: float,
    word_h: float,
    space_width: float,
    unit_scale: float,
    word_units: dict[str, float],
    line_w: float,
    line_x: float,
    current_y: float,
    current_line_width: float,
    current_line_ends_with_space: bool,
    current_line_boxes: list[tuple[Box, float, float]],
    parent_box: Box,
    text_align: str,
    current_page_name: str,
    page_rules: list | None,
    float_manager: object,
    page_tracker: PageGeometryTracker | None,
) -> tuple[float, float, bool, float, float]:
    """Fast C-tokenized inline layout for standard ``white-space: normal`` prose.

    Covers >98% of book and document paragraphs by splitting words in C via
    ``str.split()`` and measuring tokens via direct ``word_units[word]`` dict
    subscripts, avoiding regex whitespace tokenization and per-token string
    classification calls.
    """
    can_batch_run = text_align.strip().lower() != "justify"
    run_parts: list[str] = []
    run_start_x: float = 0.0
    run_width: float = 0.0
    run_has_word: bool = False

    def _emit_space() -> None:
        nonlocal run_start_x, run_width
        if can_batch_run:
            if not run_parts:
                run_start_x = line_x + current_line_width
            run_parts.append(" ")
            run_width += space_width
        else:
            space_box = TextBox(text_content=" ", node=child_node)
            space_box.w = space_width
            space_box.h = 0.0
            space_box.x = line_x + current_line_width
            space_box.y = 0.0
            space_box.computed_font = computed_font
            current_line_boxes.append((space_box, space_width, 0.0))

    def _flush_batched_run() -> None:
        nonlocal run_width, run_has_word
        if not run_parts:
            return
        run_box = TextBox(text_content="".join(run_parts), node=child_node)
        run_box.w = run_width
        run_box.h = word_h if run_has_word else 0.0
        run_box.x = run_start_x
        run_box.y = 0.0
        run_box.computed_font = computed_font
        current_line_boxes.append((run_box, run_width, run_box.h))
        run_parts.clear()
        run_width = 0.0
        run_has_word = False

    # 1. Preserve collapsed leading whitespace when continuing an active line.
    if (
        content[0].isspace()
        and current_line_width > 0.0
        and not current_line_ends_with_space
    ):
        _emit_space()
        current_line_width += space_width
        current_line_ends_with_space = True

    raw_words = content.split()
    last_word_idx = len(raw_words) - 1
    has_trailing_space = content[-1].isspace()

    # 2. Measure and wrap words (splitting hyphenated compounds into breakable parts).
    for word_idx, raw_word in enumerate(raw_words):
        if "-" in raw_word and len(raw_word) > 1:
            subtokens = [part for part in _HYPHEN_SPLIT_RE.split(raw_word) if part]
        else:
            subtokens = (raw_word,)

        for subtoken in subtokens:
            word_w = word_units[subtoken] * unit_scale

            # Commit current line if adding this word overflows available line width.
            if current_line_width + word_w > line_w and current_line_width > 0.0:
                if can_batch_run:
                    _flush_batched_run()

                _, current_y = _commit_line(
                    current_line_boxes,
                    line_x,
                    current_y,
                    line_w,
                    parent_box,
                    text_align,
                    is_last_line=False,
                    current_page_name=current_page_name,
                    page_rules=page_rules,
                    float_manager=float_manager,
                    page_tracker=page_tracker,
                )
                current_line_boxes.clear()
                current_line_width = 0.0
                current_line_ends_with_space = False

                if float_manager:
                    line_x, line_w = float_manager.get_line_geometry(
                        current_y, size, parent_box.x, parent_box.w
                    )

            # Append word either to the coalesced line run or as a standalone TextBox.
            if can_batch_run:
                if not run_parts:
                    run_start_x = line_x + current_line_width
                run_parts.append(subtoken)
                run_width += word_w
                run_has_word = True
            else:
                word_box = TextBox(text_content=subtoken, node=child_node)
                word_box.w = word_w
                word_box.h = word_h
                word_box.x = line_x + current_line_width
                word_box.y = 0.0
                word_box.computed_font = computed_font
                current_line_boxes.append((word_box, word_w, word_h))

            current_line_width += word_w
            current_line_ends_with_space = False

        # Emit inter-word (or trailing) collapsed space after the whole word.
        if (word_idx < last_word_idx or has_trailing_space) and (
            current_line_width > 0.0 and not current_line_ends_with_space
        ):
            _emit_space()
            current_line_width += space_width
            current_line_ends_with_space = True

    if can_batch_run:
        _flush_batched_run()

    return current_y, current_line_width, current_line_ends_with_space, line_x, line_w


def _process_text_box(
    child: TextBox,
    line_w: float,
    line_x: float,
    current_y: float,
    current_line_width: float,
    current_line_ends_with_space: bool,
    current_line_boxes: list[tuple[Box, float, float]],
    parent_box: Box,
    text_align: str = "left",
    root_font_size: float = 12.0,
    current_page_name: str = "default",
    page_rules: list | None = None,
    float_manager: object = None,
    page_tracker: PageGeometryTracker | None = None,
) -> tuple[float, float, bool, float, float]:
    content = child.text_content
    if not content:
        return (
            current_y,
            current_line_width,
            current_line_ends_with_space,
            line_x,
            line_w,
        )

    child_node = child.node
    style = getattr(child_node, "style", {}) if child_node else {}
    white_space = style.get("white-space", "normal")
    css_lh = style.get("line-height", "normal")

    if child.computed_font:
        family, fpdf_style, size = child.computed_font
        computed_font = child.computed_font
    else:
        family, fpdf_style, size = parse_font(style)
        computed_font = (family, fpdf_style, size)

    # Hoist FontMetrics lookup, line height, and style flags out of per-word loop
    metrics = FontMetrics.get_instance()
    get_width = metrics.get_text_width
    word_units = metrics.get_word_unit_cache(family, fpdf_style)
    unit_scale = size * GLYPH_UNIT_SCALE
    word_h = metrics.get_line_height(
        family, size, fpdf_style, css_line_height=css_lh
    )
    variant = style.get("font-variant", "normal").lower()
    hyphens_mode = style.get("hyphens", "manual").lower()
    lang = _get_lang(child_node).split("-")[0] if hyphens_mode == "auto" else "en"
    hyphen_w = (
        get_width("-", family, size, fpdf_style) if hyphens_mode == "auto" else 0.0
    )

    # Phase 12: Support letter-spacing
    ls_str = style.get("letter-spacing", "normal").strip().lower()
    letter_spacing = 0.0
    if ls_str != "normal":
        parsed_ls = parse_css_length(ls_str, font_size=size)
        if parsed_ls is not None:
            letter_spacing = parsed_ls
        else:
            try:
                letter_spacing = float(ls_str)
            except ValueError:
                pass
    transform = style.get("text-transform", "none").lower()
    if transform == "uppercase":
        content = content.upper()
    elif transform == "lowercase":
        content = content.lower()
    elif transform == "capitalize":
        content = content.title()

    space_width = (
        word_units[" "] * unit_scale
        if word_units is not None
        else get_width(" ", family, size, fpdf_style)
    )

    if white_space == "pre":
        lines = content.split("\n")
        for i, line in enumerate(lines):
            if i > 0:
                consumed_h, current_y = _commit_line(
                    current_line_boxes,
                    line_x,
                    current_y,
                    line_w,
                    parent_box,
                    text_align,
                    is_last_line=True,
                    current_page_name=current_page_name,
                    page_rules=page_rules,
                    float_manager=float_manager,
                    page_tracker=page_tracker,
                )
                current_line_boxes.clear()
                current_line_width = 0.0
                current_line_ends_with_space = False
                if float_manager:
                    line_x, line_w = float_manager.get_line_geometry(
                        current_y, size, parent_box.x, parent_box.w
                    )

            if not line:
                continue

            word_w = get_width(line, family, size, fpdf_style)
            while current_line_width + word_w > line_w:
                if current_line_width > 0:
                    consumed_h, current_y = _commit_line(
                        current_line_boxes,
                        line_x,
                        current_y,
                        line_w,
                        parent_box,
                        text_align,
                        is_last_line=False,
                        current_page_name=current_page_name,
                        page_rules=page_rules,
                        float_manager=float_manager,
                        page_tracker=page_tracker,
                    )
                    current_line_boxes.clear()
                    current_line_width = 0.0
                    current_line_ends_with_space = False
                    if float_manager:
                        line_x, line_w = float_manager.get_line_geometry(
                            current_y, size, parent_box.x, parent_box.w
                        )
                else:
                    break

            word_box = TextBox(text_content=line, node=child_node)
            word_box.w = word_w
            word_box.h = word_h
            word_box.x = line_x + current_line_width
            word_box.y = 0.0  # Will be shifted
            word_box.computed_font = computed_font

            current_line_width += word_w
            current_line_boxes.append((word_box, word_w, word_h))
    elif (
        white_space == "normal"
        and word_units is not None
        and variant != "small-caps"
        and letter_spacing == 0.0
        and hyphens_mode != "auto"
        and ("-" not in content or "target-counter" not in content.lower())
    ):
        return _layout_fast_prose_text(
            content=content,
            child_node=child_node,
            computed_font=computed_font,
            size=size,
            word_h=word_h,
            space_width=space_width,
            unit_scale=unit_scale,
            word_units=word_units,
            line_w=line_w,
            line_x=line_x,
            current_y=current_y,
            current_line_width=current_line_width,
            current_line_ends_with_space=current_line_ends_with_space,
            current_line_boxes=current_line_boxes,
            parent_box=parent_box,
            text_align=text_align,
            current_page_name=current_page_name,
            page_rules=page_rules,
            float_manager=float_manager,
            page_tracker=page_tracker,
        )
    else:
        # Preserve newlines and spaces, then handle them according to
        # white-space property.
        # Phase 14: Improve tokenization to support breaking after hyphens
        raw_tokens = _TOKEN_SPLIT_RE.split(content)
        tokens = []
        for t in raw_tokens:
            if not t:
                continue
            if t.isspace() or t.lower().startswith("target-counter"):
                tokens.append(t)
                continue
            # Split after hyphen but NOT if it's the only character
            if "-" in t and len(t) > 1:
                for st in _HYPHEN_SPLIT_RE.split(t):
                    if st:
                        tokens.append(st)
            else:
                tokens.append(t)

        # For non-justified runs without letter-spacing/small-caps, accumulate
        # contiguous words+spaces on the same line into a single TextBox run to
        # avoid allocating and shifting 15-25 TextBoxes per line.
        can_batch_run = (
            text_align.strip().lower() != "justify"
            and letter_spacing == 0.0
            and variant != "small-caps"
        )
        run_parts: list[str] = []
        run_start_x = 0.0
        run_width = 0.0
        run_has_word = False

        def _flush_run() -> None:
            nonlocal run_width, run_has_word
            if not run_parts:
                return
            run_box = TextBox(text_content="".join(run_parts), node=child_node)
            run_box.w = run_width
            run_box.h = word_h if run_has_word else 0.0
            run_box.x = run_start_x
            run_box.y = 0.0
            run_box.computed_font = computed_font
            current_line_boxes.append((run_box, run_width, run_box.h))
            run_parts.clear()
            run_width = 0.0
            run_has_word = False

        for token in tokens:
            if "\n" in token or "\r" in token:
                if white_space == "pre-line":
                    _flush_run()
                    consumed_h, current_y = _commit_line(
                        current_line_boxes,
                        line_x,
                        current_y,
                        line_w,
                        parent_box,
                        text_align,
                        is_last_line=True,
                        current_page_name=current_page_name,
                        page_rules=page_rules,
                        float_manager=float_manager,
                        page_tracker=page_tracker,
                    )
                    current_line_boxes.clear()
                    current_line_width = 0.0
                    current_line_ends_with_space = False
                    if float_manager:
                        line_x, line_w = float_manager.get_line_geometry(
                            current_y, size, parent_box.x, parent_box.w
                        )
                    continue
                else:
                    # Treat newline as space for 'normal'
                    token = " "

            if token.isspace():
                if current_line_width > 0 and not current_line_ends_with_space:
                    if can_batch_run:
                        if not run_parts:
                            run_start_x = line_x + current_line_width
                        run_parts.append(" ")
                        run_width += space_width
                    else:
                        s_box = TextBox(text_content=" ", node=child_node)
                        s_box.w = space_width
                        s_box.h = 0.0
                        s_box.x = line_x + current_line_width
                        s_box.y = 0.0
                        s_box.computed_font = computed_font
                        current_line_boxes.append((s_box, space_width, 0.0))

                    current_line_width += space_width
                    current_line_ends_with_space = True
                continue

            if token[:14].lower() == "target-counter":
                # Estimate width as a 2-digit page number for layout purposes
                word_w = get_width("00", family, size, fpdf_style)
            elif variant == "small-caps":
                word_w = 0.0
                small_size = size * SMALL_CAPS_RATIO
                for char in token:
                    if char.islower():
                        word_w += (
                            get_width(char.upper(), family, small_size, fpdf_style)
                            + letter_spacing
                        )
                    else:
                        word_w += (
                            get_width(char, family, size, fpdf_style)
                            + letter_spacing
                        )
                if token:
                    word_w -= letter_spacing
            else:
                word_w = get_width(token, family, size, fpdf_style)
                if letter_spacing != 0 and len(token) > 1:
                    word_w += (len(token) - 1) * letter_spacing

            if current_line_width + word_w > line_w:
                if hyphens_mode == "auto":
                    hyphenated = _hyphenate_word(lang, token)
                    remaining_space = line_w - current_line_width

                    best_prefix = None
                    best_prefix_w = 0.0
                    leftover = token

                    for prefix, suffix in hyphenated:
                        p_w = get_width(prefix, family, size, fpdf_style)
                        if variant == "small-caps":
                            p_w = 0.0
                            small_size = size * SMALL_CAPS_RATIO
                            for char in prefix:
                                if char.islower():
                                    p_w += (
                                        get_width(
                                            char.upper(),
                                            family,
                                            small_size,
                                            fpdf_style,
                                        )
                                        + letter_spacing
                                    )
                                else:
                                    p_w += (
                                        get_width(char, family, size, fpdf_style)
                                        + letter_spacing
                                    )
                            if prefix:
                                p_w -= letter_spacing
                        elif letter_spacing != 0 and len(prefix) > 1:
                            p_w += (len(prefix) - 1) * letter_spacing

                        if p_w + hyphen_w <= remaining_space:
                            best_prefix = prefix + "-"
                            best_prefix_w = p_w + hyphen_w
                            leftover = suffix
                            break

                    if best_prefix:
                        if can_batch_run:
                            if not run_parts:
                                run_start_x = line_x + current_line_width
                            run_parts.append(best_prefix)
                            run_width += best_prefix_w
                            run_has_word = True
                            _flush_run()
                        else:
                            p_box = TextBox(text_content=best_prefix, node=child_node)
                            p_box.w = best_prefix_w
                            p_box.h = word_h
                            p_box.x = line_x + current_line_width
                            p_box.y = 0.0
                            p_box.computed_font = computed_font
                            current_line_boxes.append((p_box, best_prefix_w, word_h))

                        consumed_h, current_y = _commit_line(
                            current_line_boxes,
                            line_x,
                            current_y,
                            line_w,
                            parent_box,
                            text_align,
                            current_page_name=current_page_name,
                            page_rules=page_rules,
                            float_manager=float_manager,
                            page_tracker=page_tracker,
                        )
                        current_line_boxes.clear()
                        current_line_width = 0.0
                        current_line_ends_with_space = False
                        if float_manager:
                            line_x, line_w = float_manager.get_line_geometry(
                                current_y, size, parent_box.x, parent_box.w
                            )

                        token = leftover
                        if variant == "small-caps":
                            word_w = 0.0
                            small_size = size * SMALL_CAPS_RATIO
                            for char in token:
                                if char.islower():
                                    word_w += (
                                        get_width(
                                            char.upper(), family, small_size, fpdf_style
                                        )
                                        + letter_spacing
                                    )
                                else:
                                    word_w += (
                                        get_width(char, family, size, fpdf_style)
                                        + letter_spacing
                                    )
                            if token:
                                word_w -= letter_spacing
                        else:
                            word_w = get_width(token, family, size, fpdf_style)
                            if letter_spacing != 0 and len(token) > 1:
                                word_w += (len(token) - 1) * letter_spacing
                    elif current_line_width > 0:
                        _flush_run()
                        consumed_h, current_y = _commit_line(
                            current_line_boxes,
                            line_x,
                            current_y,
                            line_w,
                            parent_box,
                            text_align,
                            is_last_line=False,
                            current_page_name=current_page_name,
                            page_rules=page_rules,
                            float_manager=float_manager,
                            page_tracker=page_tracker,
                        )
                        current_line_boxes.clear()
                        current_line_width = 0.0
                        current_line_ends_with_space = False
                        if float_manager:
                            line_x, line_w = float_manager.get_line_geometry(
                                current_y, size, parent_box.x, parent_box.w
                            )
                elif current_line_width > 0:
                    _flush_run()
                    consumed_h, current_y = _commit_line(
                        current_line_boxes,
                        line_x,
                        current_y,
                        line_w,
                        parent_box,
                        text_align,
                        is_last_line=False,
                        current_page_name=current_page_name,
                        page_rules=page_rules,
                        float_manager=float_manager,
                        page_tracker=page_tracker,
                    )
                    current_line_boxes.clear()
                    current_line_width = 0.0
                    current_line_ends_with_space = False
                    if float_manager:
                        line_x, line_w = float_manager.get_line_geometry(
                            current_y, size, parent_box.x, parent_box.w
                        )

            if can_batch_run:
                if not run_parts:
                    run_start_x = line_x + current_line_width
                run_parts.append(token)
                run_width += word_w
                run_has_word = True
            else:
                word_box = TextBox(text_content=token, node=child_node)
                word_box.w = word_w
                word_box.h = word_h
                word_box.x = line_x + current_line_width
                word_box.y = 0.0  # Will be shifted
                word_box.computed_font = computed_font
                current_line_boxes.append((word_box, word_w, word_h))

            current_line_width += word_w
            current_line_ends_with_space = False

        _flush_run()

    return current_y, current_line_width, current_line_ends_with_space, line_x, line_w


def _process_inline_box(
    child: Box,
    line_w: float,
    line_x: float,
    current_y: float,
    current_line_width: float,
    current_line_boxes: list[tuple[Box, float, float]],
    parent_box: Box,
    text_align: str = "left",
    root_font_size: float = 12.0,
    current_page_name: str = "default",
    page_rules: list | None = None,
    float_manager: object = None,
    page_tracker: PageGeometryTracker | None = None,
) -> tuple[float, float, bool, float, float]:
    child_style = getattr(child.node, "style", {})

    if child.__class__.__name__ == "InlineBlockBox":
        from .block import _parse_length, layout_block_context

        css_width = _parse_length(
            child_style.get("width", "auto"),
            line_w,
            default_auto=None,
            root_font_size=root_font_size,
        )
        if css_width is None:
            css_width = 150.0

        layout_block_context(
            child,
            0.0,
            0.0,
            css_width,
            root_font_size=root_font_size,
            current_page_name=current_page_name,
            page_rules=page_rules,
            pos_cb=PosCB(0, 0, css_width, 0),
            page_tracker=page_tracker,
        )

    elif child.__class__.__name__ == "ImageBox":
        from .block import _parse_length

        css_width = _parse_length(
            child_style.get("width", "auto"),
            line_w,
            default_auto=None,
            root_font_size=root_font_size,
        )
        css_height = _parse_length(
            child_style.get("height", "auto"),
            line_w,
            default_auto=None,
            root_font_size=root_font_size,
        )

        # Fallback to HTML attributes if no CSS width/height is present
        if css_width is None:
            attr_w = getattr(child.node, "props", {}).get("width")
            if attr_w:
                css_width = float(str(attr_w).replace("px", ""))
        if css_height is None:
            attr_h = getattr(child.node, "props", {}).get("height")
            if attr_h:
                css_height = float(str(attr_h).replace("px", ""))

        if css_width is not None and css_height is None:
            child.w = css_width
            child.h = (
                (child.image_h / child.image_w * css_width)
                if child.image_w > 0
                else css_width
            )
        elif css_height is not None and css_width is None:
            child.h = css_height
            child.w = (
                (child.image_w / child.image_h * css_height)
                if child.image_h > 0
                else css_height
            )
        elif css_width is not None and css_height is not None:
            child.w = css_width
            child.h = css_height
        else:
            child.w = child.image_w
            child.h = child.image_h

        # Responsive layout: don't bleed outside container
        if child.w > line_w and line_w > 0:
            ratio = line_w / child.w
            child.w = line_w
            child.h *= ratio

    child_total_w = (
        child.margin_left
        + child.border_left
        + child.padding_left
        + child.w
        + child.padding_right
        + child.border_right
        + child.margin_right
    )
    child_total_h = (
        child.margin_top
        + child.border_top
        + child.padding_top
        + child.h
        + child.padding_bottom
        + child.border_bottom
        + child.margin_bottom
    )

    if current_line_width + child_total_w > line_w and current_line_width > 0:
        consumed_h, current_y = _commit_line(
            current_line_boxes,
            line_x,
            current_y,
            line_w,
            parent_box,
            text_align,
            current_page_name=current_page_name,
            page_rules=page_rules,
            float_manager=float_manager,
            page_tracker=page_tracker,
        )
        current_line_boxes.clear()
        current_line_width = 0.0
        if float_manager:
            line_x, line_w = float_manager.get_line_geometry(
                current_y, root_font_size, parent_box.x, parent_box.w
            )

    target_content_x = (
        line_x
        + current_line_width
        + child.margin_left
        + child.border_left
        + child.padding_left
    )
    dx = target_content_x - child.x

    shift_box(child, dx, 0)

    current_line_width += child_total_w
    current_line_boxes.append((child, child_total_w, child_total_h))

    return current_y, current_line_width, False, line_x, line_w


def layout_inline_context(
    parent_box: Box,
    cb_x: float,
    cb_y: float,
    cb_w: float,
    text_align: str = "left",
    root_font_size: float = 12.0,
    current_page_name: str = "default",
    page_rules: list | None = None,
    float_manager: object = None,
    page_tracker: PageGeometryTracker | None = None,
) -> None:
    """
    Implements a basic W3C Inline Formatting Context (IFC).
    """
    inline_children = parent_box.children
    if not inline_children:
        return

    if page_tracker is None:
        page_tracker = get_page_tracker(page_rules)

    # Clear original children to replace them with LineBoxes
    parent_box.children = []

    current_line_boxes: list[tuple[Box, float, float]] = []
    current_line_width = 0.0
    current_line_ends_with_space = False

    current_y = cb_y
    if float_manager:
        line_x, line_w = float_manager.get_line_geometry(
            current_y, root_font_size, cb_x, cb_w
        )
    else:
        line_x, line_w = cb_x, cb_w

    # Flow the inline children
    empty_anchors: list[str] = []
    flat_children = _flatten_inline(inline_children, empty_anchors=empty_anchors)
    if empty_anchors:
        anchor_node = Node(tag="#anchor", props={"_anchors": empty_anchors})
        anchor_box = Box(node=anchor_node, init_children=False)
        anchor_box.x = line_x
        anchor_box.y = current_y
        parent_box.children.append(anchor_box)
    for child in flat_children:
        if isinstance(child, TextBox):
            (
                current_y,
                current_line_width,
                current_line_ends_with_space,
                line_x,
                line_w,
            ) = _process_text_box(
                child,
                line_w,
                line_x,
                current_y,
                current_line_width,
                current_line_ends_with_space,
                current_line_boxes,
                parent_box,
                text_align,
                root_font_size=root_font_size,
                current_page_name=current_page_name,
                page_rules=page_rules,
                float_manager=float_manager,
                page_tracker=page_tracker,
            )
        else:
            (
                current_y,
                current_line_width,
                current_line_ends_with_space,
                line_x,
                line_w,
            ) = _process_inline_box(
                child,
                line_w,
                line_x,
                current_y,
                current_line_width,
                current_line_boxes,
                parent_box,
                text_align,
                root_font_size=root_font_size,
                current_page_name=current_page_name,
                page_rules=page_rules,
                float_manager=float_manager,
                page_tracker=page_tracker,
            )

    # Final commit for the last remaining line of the paragraph
    consumed_h, current_y = _commit_line(
        current_line_boxes,
        line_x,
        current_y,
        line_w,
        parent_box,
        text_align,
        is_last_line=True,
        current_page_name=current_page_name,
        page_rules=page_rules,
        float_manager=float_manager,
        page_tracker=page_tracker,
    )

    # The parent block box height expands to fit all the line boxes
    parent_box.h = max(0.0, current_y - cb_y)
