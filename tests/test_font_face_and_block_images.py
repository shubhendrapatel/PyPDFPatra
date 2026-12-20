"""Tests for @font-face quoted URL parsing and block/positioned <img> layout."""

from __future__ import annotations

import os

from pypdfpatra import HTML
from pypdfpatra.api import build_tree
from pypdfpatra.engine import (
    apply_styles,
    generate_box_tree,
    layout_block_context,
    parse_stylesheets,
    resolve_styles,
)
from pypdfpatra.engine.context import DocumentContext
from pypdfpatra.engine.tree import ImageBox

BOOK_DIR = os.path.abspath("example/weasyprint-samples-main/book")
SAMPLE_PNG = os.path.abspath("example/test_image1.png")


def _find_boxes(box, predicate) -> list:
    matches = []
    if predicate(box):
        matches.append(box)
    for child in getattr(box, "children", None) or []:
        matches.extend(_find_boxes(child, predicate))
    return matches


def test_font_face_quoted_url_with_format_registers_and_renders_unicode() -> None:
    """Quoted url(\"...\") with format() in @font-face registers the font."""
    html_str = """<!doctype html>
    <html>
      <head>
        <style>
          @font-face {
            font-family: SourceSerifPro;
            src: url("fonts/SourceSerifPro-Regular.ttf") format('truetype');
          }
          body { font-family: SourceSerifPro; font-size: 12pt; }
        </style>
      </head>
      <body><p>Ellipsis check\u2026 and French \u00e9critures.</p></body>
    </html>
    """

    with DocumentContext(base_url=BOOK_DIR) as ctx:
        root = build_tree(html_str)
        parse_stylesheets(root, BOOK_DIR)
        registered = getattr(ctx.font_metrics, "_registered_fonts_data", {})
        assert "sourceserifpro-" in registered

    pdf_bytes = HTML(string=html_str, base_url=BOOK_DIR).write_pdf()
    assert pdf_bytes is not None
    assert pdf_bytes.startswith(b"%PDF")


def test_font_face_single_quoted_and_unquoted_urls() -> None:
    """Both single-quoted and unquoted url() forms in @font-face are accepted."""
    html_str = """<!doctype html>
    <html>
      <head>
        <style>
          @font-face {
            font-family: SingleQuoted;
            src: url('fonts/SourceSerifPro-Regular.ttf');
          }
          @font-face {
            font-family: UnquotedFont;
            src: url(fonts/OpenDyslexic-Regular.otf);
          }
        </style>
      </head>
      <body><p>Fonts</p></body>
    </html>
    """

    with DocumentContext(base_url=BOOK_DIR) as ctx:
        root = build_tree(html_str)
        parse_stylesheets(root, BOOK_DIR)
        registered = getattr(ctx.font_metrics, "_registered_fonts_data", {})
        assert "singlequoted-" in registered
        assert "unquotedfont-" in registered


def test_block_displayed_img_creates_image_box_with_max_width_and_auto_centering() -> (
    None
):
    """img { display: block; max-width: 50%; margin: 0 auto; } lays out as ImageBox."""
    html_str = f"""<!doctype html>
    <html>
      <head>
        <style>
          body {{ margin: 0; padding: 0; }}
          img {{
            display: block;
            max-width: 50%;
            margin: 10pt auto;
          }}
        </style>
      </head>
      <body>
        <img src="{SAMPLE_PNG}" width="400" height="200" alt="Sample">
      </body>
    </html>
    """

    with DocumentContext(base_url=os.path.dirname(SAMPLE_PNG)):
        root = build_tree(html_str)
        css_data = parse_stylesheets(root, os.path.dirname(SAMPLE_PNG))
        apply_styles(root, css_data["qualified_rules"])
        resolve_styles(root)
        root_box = generate_box_tree(root, os.path.dirname(SAMPLE_PNG))
        layout_block_context(root_box, 0.0, 0.0, 400.0, is_root=True)

        img_boxes = _find_boxes(root_box, lambda b: isinstance(b, ImageBox))
        assert len(img_boxes) == 1
        img = img_boxes[0]
        # 50% of 400pt containing block -> 200pt wide, 2:1 aspect ratio -> 100pt tall
        assert abs(img.w - 200.0) < 1e-3
        assert abs(img.h - 100.0) < 1e-3
        # margin: auto centers 200pt box inside 400pt container -> x = 100pt
        assert abs(img.x - 100.0) < 1e-3


def test_absolute_block_img_preserves_explicit_width_and_height() -> None:
    """Out-of-flow img with display: block & position: absolute keeps explicit size."""
    html_str = f"""<!doctype html>
    <html>
      <head>
        <style>
          body {{ margin: 0; padding: 0; }}
          .wrap {{ position: relative; width: 300pt; height: 300pt; }}
          .wrap img {{
            display: block;
            position: absolute;
            left: 10pt;
            top: 20pt;
            width: 120pt;
            height: 180pt;
          }}
        </style>
      </head>
      <body>
        <div class="wrap">
          <img src="{SAMPLE_PNG}" alt="Cover">
        </div>
      </body>
    </html>
    """

    with DocumentContext(base_url=os.path.dirname(SAMPLE_PNG)):
        root = build_tree(html_str)
        css_data = parse_stylesheets(root, os.path.dirname(SAMPLE_PNG))
        apply_styles(root, css_data["qualified_rules"])
        resolve_styles(root)
        root_box = generate_box_tree(root, os.path.dirname(SAMPLE_PNG))
        layout_block_context(root_box, 0.0, 0.0, 400.0, is_root=True)

        wrap_boxes = _find_boxes(
            root_box,
            lambda b: getattr(b, "node", None)
            and b.node.props.get("class") == "wrap",
        )
        assert len(wrap_boxes) == 1
        wrap = wrap_boxes[0]

        img_boxes = _find_boxes(root_box, lambda b: isinstance(b, ImageBox))
        assert len(img_boxes) == 1
        img = img_boxes[0]
        assert abs(img.w - 120.0) < 1e-3
        assert abs(img.h - 180.0) < 1e-3
        assert abs((img.x - wrap.x) - 10.0) < 1e-3
        assert abs((img.y - wrap.y) - 20.0) < 1e-3


def test_img_display_none_generates_no_box() -> None:
    """img { display: none; } still generates no box."""
    html_str = f"""<!doctype html>
    <html>
      <head><style>img {{ display: none; }}</style></head>
      <body><img src="{SAMPLE_PNG}" alt="Hidden"></body>
    </html>
    """

    with DocumentContext(base_url=os.path.dirname(SAMPLE_PNG)):
        root = build_tree(html_str)
        css_data = parse_stylesheets(root, os.path.dirname(SAMPLE_PNG))
        apply_styles(root, css_data["qualified_rules"])
        resolve_styles(root)
        root_box = generate_box_tree(root, os.path.dirname(SAMPLE_PNG))

        assert _find_boxes(root_box, lambda b: isinstance(b, ImageBox)) == []


def test_flex_keyword_shorthand_expansion_and_layout() -> None:
    """flex: none / auto / initial expand per W3C Flexbox §7.1.1 without crashing."""
    html_str = """<!doctype html>
    <html>
      <head>
        <style>
          .row { display: flex; width: 300pt; }
          .a { flex: none; width: 80pt; }
          .b { flex: auto; }
          .c { flex: initial; width: 40pt; }
        </style>
      </head>
      <body>
        <div class="row">
          <div class="a">A</div>
          <div class="b">B</div>
          <div class="c">C</div>
        </div>
      </body>
    </html>
    """

    pdf_bytes = HTML(string=html_str).write_pdf()
    assert pdf_bytes is not None
    assert pdf_bytes.startswith(b"%PDF")


def test_unresolved_fragment_link_and_named_anchor_do_not_crash() -> None:
    """Broken #fragment links are skipped safely; <a name> anchors resolve."""
    html_str = """<!doctype html>
    <html>
      <body>
        <p><a href="#missing-target">Broken TOC Link</a></p>
        <p><a href="#chap1">Valid Named Anchor Link</a></p>
        <h2><a name="chap1">Chapter 1</a></h2>
      </body>
    </html>
    """

    pdf_bytes = HTML(string=html_str).write_pdf()
    assert pdf_bytes is not None
    assert pdf_bytes.startswith(b"%PDF")


def test_missing_image_fallback_preserves_unicode_font_state() -> None:
    """Missing image alt text renders safely without corrupting cached PDF font."""
    html_str = """<!doctype html>
    <html>
      <head>
        <style>
          @font-face {
            font-family: SourceSerifPro;
            src: url("fonts/SourceSerifPro-Regular.ttf") format("truetype");
          }
          * { font-family: SourceSerifPro; font-size: 10pt; }
        </style>
      </head>
      <body>
        <p>Before image\u2019s text.</p>
        <img src="does_not_exist.png" alt="Missing\u2019s alt text">
        <p>After image\u2019s Unicode text.</p>
      </body>
    </html>
    """

    pdf_bytes = HTML(string=html_str, base_url=BOOK_DIR).write_pdf()
    assert pdf_bytes is not None
    assert pdf_bytes.startswith(b"%PDF")



