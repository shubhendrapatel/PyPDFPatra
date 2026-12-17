import pytest

from pypdfpatra.engine.styling.utils import (
    parse_css_length,
    parse_font_size,
    parse_length,
)


def test_parse_css_length_distinguishes_auto_and_zero():
    assert parse_css_length("auto", parent_value=200.0, default_auto=None) is None
    assert parse_css_length("", parent_value=200.0, default_auto=None) is None
    assert parse_css_length("0px", parent_value=200.0, default_auto=None) == 0.0
    assert parse_css_length("0", parent_value=200.0, default_auto=None) == 0.0


def test_parse_css_length_units():
    assert parse_css_length("50%", parent_value=400.0) == pytest.approx(200.0)
    assert parse_css_length("2em", font_size=14.0) == pytest.approx(28.0)
    assert parse_css_length("1.5rem", root_font_size=16.0) == pytest.approx(24.0)
    assert parse_css_length("1in") == pytest.approx(72.0)
    assert parse_css_length("2.54cm") == pytest.approx(72.0, rel=1e-3)
    assert parse_css_length("25.4mm") == pytest.approx(72.0, rel=1e-3)
    assert parse_css_length("18pt") == pytest.approx(18.0)
    assert parse_css_length("16px") == pytest.approx(12.0)  # W3C 96 DPI -> 72pt


def test_parse_length_fallback_default():
    assert parse_length(None, default=40.0) == 40.0
    assert parse_length("", default=40.0) == 40.0
    assert parse_length("invalid", default=12.0) == 12.0
    assert parse_length("60pt", default=40.0) == 60.0


def test_parse_font_size_relative_and_absolute():
    assert parse_font_size("2em", base_size=12.0) == pytest.approx(24.0)
    assert parse_font_size("1.5rem", base_size=12.0, root_font_size=16.0) == pytest.approx(24.0)
    assert parse_font_size("150%", base_size=10.0) == pytest.approx(15.0)
    assert parse_font_size("18pt", base_size=12.0) == pytest.approx(18.0)
    assert parse_font_size("bad", base_size=14.0) == pytest.approx(14.0)
