"""
pypdfpatra.engine.styling.utils
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
Canonical CSS length and font-size parsing utilities.

All layout, styling, font-metric, and rendering modules share these helpers
so unit conversions (pt, px, in, cm, mm, em, rem, %) stay consistent.
"""

from __future__ import annotations

import re

from pypdfpatra.defaults import DEFAULT_FONT_SIZE, UNIT_FACTORS

_LEADING_NUMBER_RE = re.compile(r"^([+-]?\d*\.?\d+)")


def parse_css_length(
    value: str | None,
    parent_value: float = 0.0,
    default_auto: float | None = 0.0,
    font_size: float = 12.0,
    root_font_size: float = 12.0,
    default_invalid: float = 0.0,
) -> float | None:
    """Parse a CSS length string (e.g. '10px', '50%', '1.5rem', 'auto') to points.

    Args:
        value: Raw CSS length string (or None).
        parent_value: Reference length in points for percentage values.
        default_auto: Value returned when input is empty or ``"auto"``.
        font_size: Element font-size in points for ``em`` units.
        root_font_size: Root element font-size in points for ``rem`` units.
        default_invalid: Fallback value if parsing fails.

    Returns:
        Length in PDF points, or ``default_auto`` (which may be ``None``).
    """
    if not value:
        return default_auto

    val = str(value).strip().lower()
    if not val or val == "auto":
        return default_auto

    try:
        if val.endswith("%"):
            return float(val[:-1]) / 100.0 * parent_value
        if val.endswith("rem"):
            return float(val[:-3]) * root_font_size
        if val.endswith("em"):
            return float(val[:-2]) * font_size

        for unit, factor in UNIT_FACTORS.items():
            if factor is not None and val.endswith(unit):
                return float(val[: -len(unit)]) * factor

        return float(val)
    except (ValueError, TypeError):
        match = _LEADING_NUMBER_RE.match(val)
        if match:
            try:
                return float(match.group(1))
            except ValueError:
                pass
        return float(default_invalid)


def parse_length(value: str | None, default: float = 0.0) -> float:
    """Parse an absolute CSS length string into points (pt).

    Convenience wrapper over :func:`parse_css_length` for callers that always
    expect a concrete ``float`` (e.g. ``@page`` margins and border widths).
    """
    result = parse_css_length(
        value,
        parent_value=0.0,
        default_auto=float(default),
        default_invalid=float(default),
    )
    return float(default) if result is None else result


def parse_font_size(
    value: str | None,
    base_size: float = DEFAULT_FONT_SIZE,
    root_font_size: float = DEFAULT_FONT_SIZE,
) -> float:
    """Parse a CSS ``font-size`` value into points (pt)."""
    if not value:
        return float(base_size)

    val = str(value).strip().lower()
    if not val:
        return float(base_size)

    try:
        if val.endswith("rem"):
            return float(val[:-3]) * root_font_size
        if val.endswith("em"):
            return float(val[:-2]) * base_size
        if val.endswith("%"):
            return float(val[:-1]) / 100.0 * base_size

        for unit, factor in UNIT_FACTORS.items():
            if factor is not None and val.endswith(unit):
                return float(val[: -len(unit)]) * factor

        return float(val)
    except (ValueError, TypeError):
        return float(base_size)
