"""
pypdfpatra.rendering.text
~~~~~~~~~~~~~~~~~~~~~~~~~
Inline text, list marker, letter-spacing, small-caps, and text-decoration painter
operating directly in page-local coordinates.
"""

from __future__ import annotations

import re

import fpdf
from fpdf.fonts import escape_parens

from pypdfpatra.colors import parse_color
from pypdfpatra.defaults import SMALL_CAPS_RATIO
from pypdfpatra.engine.font_metrics import FontMetrics, parse_font
from pypdfpatra.engine.styling.utils import parse_css_length
from pypdfpatra.engine.tree import TextBox

DEFAULT_RGB: tuple[int, int, int] = (0, 0, 0)
RGB_CHANNEL_MAX: float = 255.0
MAX_CACHED_TEXT_RUN_LENGTH: int = 48
MAX_ENCODED_TEXT_CACHE_ENTRIES: int = 32_768

_TARGET_COUNTER_RE = re.compile(r"target-counter\(([^,]+),\s*([^)]+)\)")
_TARGET_TEXT_RE = re.compile(r"target-text\(([^)]+)\)")
_LEADER_RE = re.compile(r"leader\(([^)]*)\)")


class _TTFCharTable(dict):
    """Per-font ``str.translate`` table mapping codepoint -> escaped UTF-16BE bytes.

    Calls ``font_obj.subset.pick(uni)`` on first sight of each unique character so
    ``fpdf2`` TTF glyph subsetting remains byte-identical to ``TTFFont.encode_text()``,
    while encoding all subsequent text runs in C via ``str.translate()``.
    """

    __slots__ = ("_pick",)

    def __init__(self, subset: object) -> None:
        super().__init__()
        self._pick = subset.pick

    def __missing__(self, uni: int) -> str:
        mapped = self._pick(uni)
        if mapped is None:
            escaped_bytes = ""
        else:
            utf16_bytes = chr(mapped).encode("utf-16-be").decode("latin-1")
            escaped_bytes = escape_parens(utf16_bytes)

        self[uni] = escaped_bytes
        return escaped_bytes


def _create_font_encode_cache(
    pdf: fpdf.FPDF,
    font_obj: object,
) -> tuple[_TTFCharTable | None, dict[str, str]]:
    """Build a ``(char_translation_table, encoded_word_cache)`` pair for ``font_obj``.

    Note: ``pdf.text_shaping`` is checked instead of
    ``font_obj.perform_harfbuzz_shaping`` because the latter is a truthy bound
    method on ``fpdf2``'s ``TTFFont``.
    """
    can_use_fast_ttf_table = (
        getattr(font_obj, "type", "") == "TTF"
        and not getattr(font_obj, "is_symbol", False)
        and not getattr(font_obj, "color_font", False)
        and not getattr(pdf, "text_shaping", None)
        and hasattr(font_obj, "subset")
    )
    char_table = _TTFCharTable(font_obj.subset) if can_use_fast_ttf_table else None
    word_cache: dict[str, str] = {}
    return char_table, word_cache


class PageTextBatch:
    """Buffers text runs for a page and flushes them as a single ``BT ... ET`` block.

    Reduces ``fpdf2`` per-call overhead (decorators, ``normalize_text``,
    repeated ``q ... Q`` color wrappers, and per-line ``BT ... ET`` framing)
    while preserving exact TTF glyph subsetting.
    """

    __slots__ = ("ops",)

    def __init__(self) -> None:
        self.ops: list[
            tuple[float, float, str, object, float, tuple[int, int, int]]
        ] = []

    def append(
        self,
        x: float,
        baseline_y: float,
        text: str,
        font_obj: object,
        font_size_pt: float,
        rgb: tuple[int, int, int],
    ) -> None:
        """Queue a single positioned text run for batched page stream emission."""
        self.ops.append((x, baseline_y, text, font_obj, font_size_pt, rgb))

    def flush(self, pdf: fpdf.FPDF) -> None:
        """Emit all queued text runs into ``pdf`` as one ``BT ... ET`` stream block."""
        ops = self.ops
        if not ops:
            return

        scale_k = pdf.k
        page_height = pdf.h

        # Persist per-font translation and encoded-word caches across pages on pdf.
        encode_caches = getattr(pdf, "_patra_encode_caches", None)
        if encode_caches is None:
            encode_caches = {}
            pdf._patra_encode_caches = encode_caches

        out: list[str] = ["BT"]
        cur_font_key: tuple[int, float] | None = None
        cur_font_id: int = -1
        cur_char_tbl: _TTFCharTable | None = None
        cur_word_cache: dict[str, str] = {}
        cur_rgb: tuple[int, int, int] | None = None
        last_ux: float = 0.0
        last_uy: float = 0.0
        is_first_op: bool = True

        for x, baseline_y, text, font_obj, font_size_pt, rgb in ops:
            # 1. Emit fill-color operator only when RGB changes.
            if rgb != cur_rgb:
                r, g, b = rgb
                if r == g == b:
                    out.append(f"{r / RGB_CHANNEL_MAX:.3f} g")
                else:
                    out.append(
                        f"{r / RGB_CHANNEL_MAX:.3f} "
                        f"{g / RGB_CHANNEL_MAX:.3f} "
                        f"{b / RGB_CHANNEL_MAX:.3f} rg"
                    )
                cur_rgb = rgb

            # 2. Register page font resource and emit Tf only when font or size changes.
            font_id = font_obj.i
            font_key = (font_id, font_size_pt)
            if font_key != cur_font_key:
                pdf._set_font_for_page(font_obj, font_size_pt)
                out.append(f"/F{font_id} {font_size_pt:.2f} Tf")
                cur_font_key = font_key

                if font_id != cur_font_id:
                    cur_font_id = font_id
                    cache_entry = encode_caches.get(font_id)
                    if cache_entry is None:
                        cache_entry = _create_font_encode_cache(pdf, font_obj)
                        encode_caches[font_id] = cache_entry
                    cur_char_tbl, cur_word_cache = cache_entry

            # 3. Emit absolute Td for the first run, then relative Td deltas.
            ux = round(x * scale_k, 2)
            uy = round((page_height - baseline_y) * scale_k, 2)
            if is_first_op:
                out.append(f"{ux:.2f} {uy:.2f} Td")
                is_first_op = False
            else:
                dx = ux - last_ux
                dy = uy - last_uy
                out.append(f"{dx:.2f} {dy:.2f} Td")

            last_ux = ux
            last_uy = uy

            # 4. Encode via word cache, C str.translate table, or fpdf2 fallback.
            encoded = cur_word_cache.get(text)
            if encoded is None:
                if cur_char_tbl is not None:
                    encoded = f"({text.translate(cur_char_tbl)}) Tj"
                else:
                    encoded = font_obj.encode_text(text)

                if len(text) <= MAX_CACHED_TEXT_RUN_LENGTH:
                    if len(cur_word_cache) >= MAX_ENCODED_TEXT_CACHE_ENTRIES:
                        cur_word_cache.clear()
                    cur_word_cache[text] = encoded

            out.append(encoded)

        out.append("ET")
        pdf._out(" ".join(out))
        ops.clear()

        # Keep fpdf2's internal font flag conservative after raw stream emission.
        pdf.current_font_is_set_on_page = False


def flush_text_batch(pdf: fpdf.FPDF) -> None:
    """Flush any pending batched text operations on ``pdf``."""
    batch = getattr(pdf, "_patra_text_batch", None)
    if batch is not None and batch.ops:
        batch.flush(pdf)


def _emit_text(
    pdf: fpdf.FPDF,
    x: float,
    local_y: float,
    baseline_y: float,
    w: float,
    h: float,
    text: str,
    rgb: tuple[int, int, int] = DEFAULT_RGB,
) -> None:
    """Emit text via the active ``PageTextBatch``, ``pdf.text()``, or ``pdf.cell()``."""
    batch = getattr(pdf, "_patra_text_batch", None)
    if batch is not None:
        font_obj = getattr(pdf, "current_font", None)
        if font_obj is not None and getattr(font_obj, "type", "") == "TTF":
            batch.append(x, baseline_y, text, font_obj, pdf.font_size_pt, rgb)
            return
        if font_obj is not None and text.isascii():
            batch.append(x, baseline_y, text, font_obj, pdf.font_size_pt, rgb)
            return
        batch.flush(pdf)

    pdf_text = getattr(pdf, "text", None)
    if pdf_text is not None:
        pdf_text(x, baseline_y, text)
    else:
        pdf.set_xy(x, local_y)
        pdf.cell(w=w, h=h, text=text, align="L")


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

    if box.computed_font:
        family, fpdf_style, size = box.computed_font
    else:
        family, fpdf_style, size = parse_font(style)

    pdf.set_text_color(r, g, b)
    metrics = FontMetrics.get_instance()
    metrics.set_font_safe(pdf, family, size, fpdf_style)

    # Inline pseudo-elements with float: right (e.g. TOC page numbers via
    # ``a::after { float: right; }``) align flush to the page content right edge.
    rgb = (r, g, b)
    if style.get("float", "none").strip().lower() == "right":
        content_right = getattr(pdf, "_patra_content_right", pdf.w - content_x)
        text_w = metrics.get_text_width(text_content, family, size, fpdf_style)
        baseline_y = local_y + 0.5 * box.h + 0.3 * size
        _emit_text(
            pdf,
            max(content_x, content_right - text_w),
            local_y,
            baseline_y,
            text_w,
            box.h,
            text_content,
            rgb,
        )
        return

    if "leader(" in text_content:
        leader_match = _LEADER_RE.search(text_content)
        if leader_match:
            leader_glyph = leader_match.group(1).strip("'\" ") or "."
            left_part = text_content[: leader_match.start()].rstrip()
            right_part = text_content[leader_match.end() :].lstrip()

            content_right = getattr(pdf, "_patra_content_right", pdf.w - content_x)
            avail_w = max(box.w, content_right - content_x)

            left_w = metrics.get_text_width(left_part, family, size, fpdf_style)
            right_w = metrics.get_text_width(right_part, family, size, fpdf_style)
            pad_w = metrics.get_text_width(" ", family, size, fpdf_style)
            glyph_unit = leader_glyph + " "
            unit_w = metrics.get_text_width(glyph_unit, family, size, fpdf_style)
            if unit_w <= 0:
                glyph_unit = "."
                unit_w = max(1.0, metrics.get_text_width(".", family, size, fpdf_style))

            gap_w = avail_w - left_w - right_w - (2.0 * pad_w)
            repeat_n = max(1, int(gap_w / unit_w)) if gap_w > 0 else 1
            dots = (glyph_unit * repeat_n).rstrip()

            # Draw left label, leader dots, and right-aligned page number
            baseline_y = local_y + 0.5 * box.h + 0.3 * size
            dots_w = metrics.get_text_width(dots, family, size, fpdf_style)
            dots_x = content_x + left_w + pad_w + max(0.0, (gap_w - dots_w) / 2.0)
            _emit_text(
                pdf, content_x, local_y, baseline_y, left_w, box.h, left_part, rgb
            )
            _emit_text(pdf, dots_x, local_y, baseline_y, dots_w, box.h, dots, rgb)
            _emit_text(
                pdf,
                content_x + avail_w - right_w,
                local_y,
                baseline_y,
                right_w,
                box.h,
                right_part,
                rgb,
            )
            return

    ls_str = style.get("letter-spacing", "normal").strip().lower()
    letter_spacing = 0.0
    if ls_str != "normal":
        parsed_ls = parse_css_length(ls_str, font_size=size)
        if parsed_ls is not None:
            letter_spacing = parsed_ls

    variant = style.get("font-variant", "normal").lower()
    baseline_y = local_y + 0.5 * box.h + 0.3 * size

    if letter_spacing != 0 or variant == "small-caps":
        current_x = content_x
        small_size = size * SMALL_CAPS_RATIO

        for char in text_content:
            is_small = variant == "small-caps" and char.islower()
            draw_size = small_size if is_small else size
            char_to_draw = char.upper() if is_small else char

            metrics.set_font_safe(pdf, family, draw_size, fpdf_style)
            c_w = (
                metrics.get_text_width(char_to_draw, family, draw_size, fpdf_style)
                + letter_spacing
            )
            _emit_text(
                pdf, current_x, local_y, baseline_y, c_w, box.h, char_to_draw, rgb
            )
            current_x += c_w
    else:
        # Fast direct text emission: matches fpdf.cell()'s exact baseline
        # (local_y + 0.5*h + 0.3*font_size) without graphics_state copying or
        # redundant string-width re-measurement.
        _emit_text(
            pdf, content_x, local_y, baseline_y, box.w, box.h, text_content, rgb
        )

    decoration = style.get("text-decoration", "none").strip().lower()
    if decoration not in ("none", ""):
        flush_text_batch(pdf)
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
