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
    assert expand_shorthand_properties({"background": "center / cover"}) == {}
    assert expand_shorthand_properties({"background": "#dde url(a.png) no-repeat"}) == {
        "background-color": "#dde"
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
