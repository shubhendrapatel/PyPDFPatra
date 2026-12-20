"""
pypdfpatra.engine.font_metrics
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
Font parsing, thread/document-isolated ``fpdf2`` font registration, and fast
glyph-advance width measurement for the Inline Formatting Context (IFC).
"""

from __future__ import annotations

import threading
from collections.abc import Callable

import fpdf

from pypdfpatra.defaults import (
    DEFAULT_FONT_FAMILY,
    DEFAULT_FONT_SIZE,
    DEFAULT_LINE_HEIGHT_RATIO,
    DEFAULT_MONOSPACE_FONT,
    UNIT_FACTORS,
)
from pypdfpatra.engine.context import get_current_context
from pypdfpatra.engine.styling.utils import parse_font_size

# Font glyph advance tables store widths in 1/1000 em units.
GLYPH_UNIT_SCALE: float = 0.001
REFERENCE_PROBE_FONT_SIZE: float = 10.0
REFERENCE_PROBE_UNIT_MULTIPLIER: float = 100.0
MAX_WORD_WIDTH_CACHE_ENTRIES: int = 65_536

_thread_local = threading.local()


def parse_font(
    style: dict, base_size: float = DEFAULT_FONT_SIZE
) -> tuple[str, str, float]:
    """
    Parses CSS dictionary into (family, style_str, size_float) for FPDF.

    Args:
        style: CSS property dictionary.
        base_size: The font-size of the current element (used for relative units).

    Returns:
        A tuple of (font_family, fpdf_style, font_size_in_pt).
    """
    family = (
        style.get("font-family", DEFAULT_FONT_FAMILY)
        .split(",")[0]
        .strip()
        .strip("'\"")
        .lower()
        .replace(" ", "")
    )
    if family == "monospace":
        family = DEFAULT_MONOSPACE_FONT

    size_str = style.get("font-size", "1em")
    size = parse_font_size(
        size_str,
        base_size=base_size,
        root_font_size=DEFAULT_FONT_SIZE,
    )

    # Basic style flags for FPDF
    fpdf_style = ""
    if style.get("font-weight", "") == "bold":
        fpdf_style += "B"
    if style.get("font-style", "") == "italic":
        fpdf_style += "I"

    return family, fpdf_style, size


class _CharWidthTable(dict):
    """Lazy ``char -> unscaled glyph advance width`` lookup table for TTF fonts.

    Avoids calling ``ord(ch)`` repeatedly across millions of characters by
    resolving each unique single-character string once via ``__missing__``.
    """

    __slots__ = ("_cw",)

    def __init__(self, cw: dict) -> None:
        super().__init__()
        self._cw = cw

    def __missing__(self, ch: str) -> float:
        width_units = float(self._cw[ord(ch)])
        self[ch] = width_units
        return width_units


class _WordUnitCache(dict):
    """Per-``(family, style)`` ``word -> unscaled glyph units`` cache.

    Lets hot word-wrap loops compute ``cache[word] * (font_size * 0.001)`` via a
    single ``BINARY_SUBSCR`` C dict lookup on cache hits, avoiding per-word
    method calls, 3-tuple key allocations, and repeated ``ord()`` loops.
    """

    __slots__ = ("_char_cw", "_is_ttf", "_fallback")

    def __init__(
        self,
        cw: dict,
        is_ttf: bool,
        fallback: Callable[[str], float],
    ) -> None:
        super().__init__()
        self._char_cw = _CharWidthTable(cw) if is_ttf else cw
        self._is_ttf = is_ttf
        self._fallback = fallback

    def __missing__(self, text: str) -> float:
        if not text:
            self[text] = 0.0
            return 0.0

        # Bound memory growth on pathological documents with unique tokens.
        if len(self) >= MAX_WORD_WIDTH_CACHE_ENTRIES:
            self.clear()

        # Fast path 1: TrueType font character-width table (supports full Unicode).
        if self._is_ttf:
            char_cw = self._char_cw
            units = 0.0
            for ch in text:
                units += char_cw[ch]

            self[text] = units
            return units

        # Fast path 2: PDF core font (Helvetica/Times/Courier) with ASCII text.
        if text.isascii():
            try:
                cw = self._char_cw
                units = 0.0
                for ch in text:
                    units += cw[ch]

                self[text] = units
                return units
            except KeyError:
                pass

        # Fallback to fpdf2 (enforces latin-1 encoding checks on non-ASCII core fonts).
        units = self._fallback(text)
        self[text] = units
        return units


class FontMetrics:
    """
    Measures text width accurately for the Inline Formatting Context (IFC).

    Each ``DocumentContext`` owns an isolated ``FontMetrics`` instance so
    concurrent PDF renders never race or leak registered fonts across
    documents. Direct callers outside a ``DocumentContext`` fall back to a
    thread-local instance.
    """

    def __init__(self) -> None:
        self._pdf = fpdf.FPDF(unit="pt")
        self._pdf.add_page()
        self._registered_fonts_data: dict[str, dict[str, str]] = {}
        # Size-independent unscaled glyph-unit cache: (text, family, style) -> units
        self._width_cache: dict[tuple[str, str, str], float] = {}
        # Fast-path glyph advance-width tables: (family, style) -> (cw, is_ttf) | None
        self._font_cw_cache: dict[tuple[str, str], tuple[dict, bool] | None] = {}
        # Direct per-(family, style) word -> unscaled units dict caches
        self._word_unit_caches: dict[tuple[str, str], _WordUnitCache | None] = {}

    @classmethod
    def get_instance(cls) -> FontMetrics:
        ctx = get_current_context()
        if ctx is not None:
            return ctx.font_metrics

        instance = getattr(_thread_local, "font_metrics", None)
        if instance is None:
            instance = cls()
            _thread_local.font_metrics = instance
        return instance

    def register_font(self, family: str, style: str, path: str):
        """Registers a custom TTF font for measurement and later rendering."""
        key = f"{family}-{style}"
        if key not in self._registered_fonts_data:
            self._pdf.add_font(family, style=style, fname=path)
            self._registered_fonts_data[key] = {
                "family": family,
                "style": style,
                "path": path,
            }
            # Invalidate any previously cached fallback entry for this family
            self._font_cw_cache.pop((family, style), None)
            self._font_cw_cache.pop((family, ""), None)
            self._word_unit_caches.pop((family, style), None)
            self._word_unit_caches.pop((family, ""), None)

    def set_font_safe(
        self,
        pdf_instance: fpdf.FPDF,
        font_family: str,
        font_size: float,
        font_style: str,
    ):
        """
        Attempts to set a font, falling back to base styles if a specific
        bold/italic TTF is unmapped.
        """
        # Optimized state tracking: Attach state directly to the PDF instance
        # to avoid slow dictionary/weakref lookups in hot loops.
        state = getattr(pdf_instance, "_patra_font_state", None)
        if state is None:
            state = {"family": None, "style": None, "size": None}
            pdf_instance._patra_font_state = state

        if (
            state["family"] == font_family
            and state["style"] == font_style
            and state["size"] == font_size
        ):
            return

        try:
            pdf_instance.set_font(font_family, style=font_style, size=font_size)
            state["family"] = font_family
            state["style"] = font_style
            state["size"] = font_size
        except fpdf.errors.FPDFException:
            try:
                pdf_instance.set_font(font_family, style="", size=font_size)
                state["family"] = font_family
                state["style"] = ""
                state["size"] = font_size
            except fpdf.errors.FPDFException:
                pdf_instance.set_font(DEFAULT_FONT_FAMILY, style="", size=font_size)
                state["family"] = DEFAULT_FONT_FAMILY
                state["style"] = ""
                state["size"] = font_size

    def _resolve_cw_table(
        self, font_family: str, font_style: str
    ) -> tuple[dict, bool] | None:
        """Return ``(cw_dict, is_ttf)`` for direct glyph-width summation."""
        fkey = (font_family, font_style)
        if fkey in self._font_cw_cache:
            return self._font_cw_cache[fkey]

        self.set_font_safe(
            self._pdf, font_family, REFERENCE_PROBE_FONT_SIZE, font_style
        )
        font_obj = self._pdf.current_font

        # Note: check ``self._pdf.text_shaping`` rather than
        # ``font_obj.perform_harfbuzz_shaping`` (a truthy bound method on TTFFont).
        if (
            font_obj is not None
            and not getattr(font_obj, "is_symbol", False)
            and not getattr(self._pdf, "text_shaping", None)
            and hasattr(font_obj, "cw")
        ):
            entry = (font_obj.cw, getattr(font_obj, "type", "") == "TTF")
        else:
            entry = None

        self._font_cw_cache[fkey] = entry
        return entry

    def _measure_fallback_units(
        self, text: str, font_family: str, font_style: str
    ) -> float:
        """Measure unscaled 1000-unit width via ``fpdf2`` (validates encoding)."""
        self.set_font_safe(
            self._pdf, font_family, REFERENCE_PROBE_FONT_SIZE, font_style
        )
        return self._pdf.get_string_width(text) * REFERENCE_PROBE_UNIT_MULTIPLIER

    def get_word_unit_cache(
        self,
        font_family: str = DEFAULT_FONT_FAMILY,
        font_style: str = "",
    ) -> _WordUnitCache | None:
        """Return direct ``word -> unscaled units`` cache for ``(family, style)``."""
        fkey = (font_family, font_style)
        if fkey in self._word_unit_caches:
            return self._word_unit_caches[fkey]

        cw_entry = self._resolve_cw_table(font_family, font_style)
        if cw_entry is None:
            self._word_unit_caches[fkey] = None
            return None

        cw, is_ttf = cw_entry
        cache = _WordUnitCache(
            cw,
            is_ttf,
            lambda token: self._measure_fallback_units(token, font_family, font_style),
        )
        self._word_unit_caches[fkey] = cache
        return cache

    def get_text_width(
        self,
        text: str,
        font_family: str = DEFAULT_FONT_FAMILY,
        font_size: float = DEFAULT_FONT_SIZE,
        font_style: str = "",
    ) -> float:
        """Return the rendered advance width of ``text`` in PDF points."""
        if not text:
            return 0.0

        unit_cache = self.get_word_unit_cache(font_family, font_style)
        if unit_cache is not None:
            return unit_cache[text] * (font_size * GLYPH_UNIT_SCALE)

        # Fallback path for symbol fonts or active HarfBuzz text shaping.
        key = (text, font_family, font_style)
        units = self._width_cache.get(key)
        if units is not None:
            return units * font_size * GLYPH_UNIT_SCALE

        self.set_font_safe(self._pdf, font_family, font_size, font_style)
        width_pt = self._pdf.get_string_width(text)

        if font_size > 0:
            if len(self._width_cache) >= MAX_WORD_WIDTH_CACHE_ENTRIES:
                self._width_cache.clear()
            self._width_cache[key] = width_pt / (font_size * GLYPH_UNIT_SCALE)

        return width_pt

    def get_line_height(
        self,
        font_family: str = DEFAULT_FONT_FAMILY,
        font_size: float = DEFAULT_FONT_SIZE,
        font_style: str = "",
        css_line_height: str | float | None = None,
    ) -> float:
        """
        Calculates line height based on CSS property or ratio.

        Args:
            font_family: Registered font family name.
            font_size: Actual font size of the text block in PT.
            font_style: FPDF style string ('', 'B', 'I', 'BI').
            css_line_height: Raw CSS line-height value ('1.2', '24px', '200%', etc.).

        Returns:
            Line height in points.
        """
        if css_line_height is None or css_line_height == "normal":
            return font_size * DEFAULT_LINE_HEIGHT_RATIO

        # 1. Numeric values (e.g. 1.5) are ratios of current font-size
        if isinstance(css_line_height, (int, float)):
            return font_size * float(css_line_height)

        val = str(css_line_height).strip().lower()

        # Handle numeric ratio as string
        try:
            return font_size * float(val)
        except ValueError:
            pass

        # 2. Percentage (%) is relative to font-size
        if val.endswith("%"):
            try:
                return font_size * (float(val[:-1]) / 100.0)
            except ValueError:
                pass

        # 3. Relative units em/rem
        if val.endswith("rem"):
            try:
                return DEFAULT_FONT_SIZE * float(val[:-3])
            except ValueError:
                pass
        if val.endswith("em"):
            try:
                return font_size * float(val[:-2])
            except ValueError:
                pass

        # 4. Absolute units (converted to PT)
        for unit, factor in UNIT_FACTORS.items():
            if factor is not None and val.endswith(unit):
                try:
                    return float(val[: -len(unit)]) * factor
                except ValueError:
                    pass

        # Fallback to default ratio
        return font_size * DEFAULT_LINE_HEIGHT_RATIO


def measure_text(
    text: str, font_family=DEFAULT_FONT_FAMILY, size=DEFAULT_FONT_SIZE, style=""
) -> float:
    return FontMetrics.get_instance().get_text_width(text, font_family, size, style)


def get_line_height(
    font_family=DEFAULT_FONT_FAMILY,
    size=DEFAULT_FONT_SIZE,
    style="",
    css_line_height=None,
) -> float:
    return FontMetrics.get_instance().get_line_height(
        font_family, size, style, css_line_height=css_line_height
    )
