"""Tests for background color safety, @page :blank, break-after, and TOC leaders."""

from __future__ import annotations

import subprocess
import tempfile

from pypdfpatra import HTML
from pypdfpatra.colors import parse_color_optional
from pypdfpatra.engine.styling.shorthand import expand_shorthand_properties


def test_parse_color_optional_handles_keywords_and_rgb() -> None:
    """Reset keywords and invalid tokens return None; rgb/rgba parse cleanly."""
    for keyword in ("initial", "none", "unset", "revert", "transparent", "center / cover"):
        assert parse_color_optional(keyword) is None

    assert parse_color_optional("#fff") == (255, 255, 255)
    assert parse_color_optional("#112233") == (17, 34, 51)
    assert parse_color_optional("rgb(10, 20, 30)") == (10, 20, 30)
    assert parse_color_optional("rgba(10, 20, 30, 0.5)") == (10, 20, 30)
    assert parse_color_optional("rgba(10, 20, 30, 0)") is None


def test_background_shorthand_does_not_paint_black_for_initial_or_position() -> None:
    """background: initial / center / cover must not turn into solid black."""
    assert expand_shorthand_properties({"background": "initial"}) == {
        "background-color": "transparent"
    }
    assert expand_shorthand_properties({"background": "center / cover"}) == {
        "background-size": "cover"
    }
    assert expand_shorthand_properties({"background": "#dde url(a.png) no-repeat"}) == {
        "background-color": "#dde",
        "background-image": "url(a.png)",
    }


def test_break_after_right_blank_page_and_toc_target_text_leader() -> None:
    """break-after: right, named page scoping, running headers, and TOC resolve."""
    paras = "".join(f"<p>Paragraph {i} body text for page overflow testing.</p>" for i in range(45))
    html_str = f"""<!doctype html>
    <html>
      <head>
        <style>
          @page {{ size: 110mm 170mm; margin: 20mm 12mm 12mm 12mm; }}
          @page :left {{
            @top-left {{ content: counter(page); }}
            @top-right {{ content: string(heading); }}
          }}
          @page :right {{
            @top-left {{ content: string(heading); }}
            @top-right {{ content: counter(page); }}
          }}
          @page :blank {{
            @top-left {{ content: none; }}
            @top-right {{ content: none; }}
          }}
          @page clean {{
            @top-left {{ content: none; }}
            @top-right {{ content: none; }}
          }}
          section {{ break-after: right; }}
          #toc {{ page: clean; }}
          #toc a::before {{
            content: target-text(attr(href)) ' ' leader('.') ' ' target-counter(attr(href), page);
          }}
          h2 {{ page: clean; string-set: heading content(); }}
        </style>
      </head>
      <body>
        <section id="toc">
          <p>Contents</p>
          <ul><li><a href="#ch1"></a></li></ul>
        </section>
        <section>
          <h2 id="ch1">First Chapter</h2>
          {paras}
        </section>
      </body>
    </html>
    """

    with tempfile.NamedTemporaryFile(suffix=".pdf") as tmp:
        HTML(string=html_str).write_pdf(tmp.name)
        p1 = subprocess.run(
            ["pdftotext", "-f", "1", "-l", "1", tmp.name, "-"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        p2 = subprocess.run(
            ["pdftotext", "-f", "2", "-l", "2", tmp.name, "-"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        p4 = subprocess.run(
            ["pdftotext", "-f", "4", "-l", "4", tmp.name, "-"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout

        # Page 1 TOC resolves target-text(), leader(.), and target-counter(page=3)
        assert "First Chapter" in p1
        assert "." in p1
        assert "3" in p1
        assert "target-text(" not in p1
        assert "leader(" not in p1

        # Page 2 is blank verso inserted by break-after: right (@page :blank hides headers)
        assert p2.strip() == ""

        # Page 4 overflows out of clean chapter-start page 3 back into default running headers
        assert "First Chapter" in p4
        assert "4" in p4


def test_custom_css_counters_and_target_counter_named() -> None:
    """counter-reset/increment, counter(name), and target-counter(id, name) resolve."""
    html_str = """<!doctype html>
    <html>
      <head>
        <style>
          html { counter-reset: ch; }
          h2 { counter-increment: ch; }
          h2::before { content: "Chapter " counter(ch) ": "; display: block; }
          .toc a::before {
            content: target-counter(attr(href), ch) ". " target-text(attr(href));
          }
        </style>
      </head>
      <body>
        <div class="toc">
          <p><a href="#c1"></a></p>
          <p><a href="#c2"></a></p>
        </div>
        <h2 id="c1">Alpha</h2>
        <h2 id="c2">Beta</h2>
      </body>
    </html>
    """
    with tempfile.NamedTemporaryFile(suffix=".pdf") as tmp:
        HTML(string=html_str).write_pdf(tmp.name)
        text = subprocess.run(
            ["pdftotext", tmp.name, "-"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        assert "1. Alpha" in text
        assert "2. Beta" in text
        assert "Chapter 1:" in text
        assert "Chapter 2:" in text
        assert "counter(" not in text
        assert "target-counter(" not in text


def test_border_radius_elliptical_parsing_and_cover_rect() -> None:
    """parse_border_radius handles elliptical slash syntax and compute_cover_rect scales."""
    from pypdfpatra.rendering.clipping import compute_cover_rect, parse_border_radius

    radii = parse_border_radius("0 0 50% 50% / 0 0 20pt 20pt", box_w=200.0, box_h=100.0)
    assert radii is not None
    assert radii[0] == (0.0, 0.0)
    assert radii[1] == (0.0, 0.0)
    assert radii[2] == (100.0, 20.0)
    assert radii[3] == (100.0, 20.0)

    dx, dy, dw, dh = compute_cover_rect(0.0, 0.0, 100.0, 200.0, 200.0, 200.0)
    assert (dw, dh) == (200.0, 200.0)
    assert (dx, dy) == (-50.0, 0.0)


def test_absolute_position_anchors_to_current_page_when_icb() -> None:
    """Out-of-flow absolute child on page 2+ anchors to its own page, not page 1."""
    html_str = """<!doctype html>
    <html>
      <head>
        <style>
          @page { size: 100mm 100mm; margin: 0; }
          section { page-break-after: always; }
          .cover { position: absolute; left: 0; bottom: 0; width: 100mm; height: 20mm; }
        </style>
      </head>
      <body>
        <section><div class="cover">Front Cover</div></section>
        <section><div class="cover">Back Cover</div></section>
      </body>
    </html>
    """
    with tempfile.NamedTemporaryFile(suffix=".pdf") as tmp:
        HTML(string=html_str).write_pdf(tmp.name)
        p1 = subprocess.run(
            ["pdftotext", "-f", "1", "-l", "1", tmp.name, "-"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        p2 = subprocess.run(
            ["pdftotext", "-f", "2", "-l", "2", tmp.name, "-"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        assert "Front Cover" in p1
        assert "Back Cover" not in p1
        assert "Back Cover" in p2


def test_compound_selectors_match_tag_class_id_and_attr() -> None:
    """Compound selectors (div.chapter, a[href], .a.b, tag#id.cls[attr]) match."""
    from pypdfpatra.api import build_tree
    from pypdfpatra.engine import apply_styles, parse_stylesheets, resolve_styles

    html_str = """<!doctype html>
    <html>
      <head>
        <style>
          div.chapter { page-break-before: always; margin-top: 4em; }
          p.intro.lead { font-weight: bold; }
          a[href] { text-decoration: underline; }
          div#main.box[data-role="hero:1"]:first-child { color: red; }
        </style>
      </head>
      <body>
        <div id="main" class="box" data-role="hero:1">
          <div class="chapter"><p class="intro lead"><a href="#x">Link</a></p></div>
          <span class="chapter">Not a div</span>
        </div>
      </body>
    </html>
    """
    root = build_tree(html_str)
    css = parse_stylesheets(root, "")
    apply_styles(root, css["qualified_rules"])
    resolve_styles(root)

    by_id_or_tag = {}
    stack = [root]
    while stack:
        n = stack.pop()
        if n.props.get("id") == "main":
            by_id_or_tag["main"] = n
        elif n.tag == "div" and n.props.get("class") == "chapter":
            by_id_or_tag["div_chapter"] = n
        elif n.tag == "span" and n.props.get("class") == "chapter":
            by_id_or_tag["span_chapter"] = n
        elif n.tag == "p":
            by_id_or_tag["p"] = n
        elif n.tag == "a":
            by_id_or_tag["a"] = n
        stack.extend(n.children)

    assert by_id_or_tag["div_chapter"].style.get("page-break-before") == "always"
    assert by_id_or_tag["span_chapter"].style.get("page-break-before") is None
    assert by_id_or_tag["p"].style.get("font-weight") == "bold"
    assert by_id_or_tag["a"].style.get("text-decoration") == "underline"
    assert by_id_or_tag["main"].style.get("color") == "red"


