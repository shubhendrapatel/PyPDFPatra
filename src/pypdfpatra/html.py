"""
pypdfpatra.html
~~~~~~~~~~~~~~~
The public WeasyPrint-style API for PyPDFPatra.
"""

from __future__ import annotations

import os
from typing import BinaryIO

import fpdf

from pypdfpatra.api import build_tree
from pypdfpatra.engine import (
    apply_styles,
    generate_box_tree,
    layout_block_context,
    parse_stylesheets,
    resolve_styles,
)
from pypdfpatra.engine.context import DocumentContext
from pypdfpatra.engine.page import get_resolved_margins, get_resolved_page_size
from pypdfpatra.exceptions import InvalidInputError
from pypdfpatra.logger import logger
from pypdfpatra.render import (
    _ensure_page,
    draw_boxes,
    draw_page_margin_boxes,
    register_anchors,
)


class HTML:
    """
    The main entry point for generating PDFs from HTML.
    Follows the API conventions of WeasyPrint.
    """

    def __init__(
        self, string: str = None, filename: str = None, base_url: str = None, **kwargs
    ):
        """
        Initializes the document configuration.
        """
        self.base_url = base_url or ""
        # Maintain WeasyPrint API compatability
        if len(kwargs) == 0 and string is not None and filename is None:
            # If passed purely as positional, guess if it's a file or string
            if string.endswith(".html") or string.endswith(".htm"):
                filename = string
                string = None

        if filename is not None:
            filename_str = os.fspath(filename)
            if not self.base_url:
                self.base_url = os.path.dirname(os.path.abspath(filename_str))
            with open(filename_str, encoding="utf-8") as f:
                self.html_string = f.read()
        elif string is not None:
            self.html_string = string
            if not self.base_url:
                self.base_url = os.getcwd()
        else:
            raise InvalidInputError(
                "HTML requires either a 'string' or 'filename' argument."
            )

    def write_pdf(
        self, target: str | os.PathLike[str] | BinaryIO | None = None
    ) -> bytes | None:
        """
        Executes the entire layout and rendering pipeline and outputs a PDF.

        Args:
            target: Output file path (str or PathLike), a writable binary
                file-like object (e.g. ``io.BytesIO``), or ``None`` to return
                the generated PDF as ``bytes``.

        Returns:
            PDF bytes if ``target`` is ``None``; otherwise ``None``.
        """
        with DocumentContext(base_url=self.base_url) as ctx:
            # 1. Parsing Phase (Python HTML Parser -> Cython DOM)
            logger.info("[1/5] Parsing HTML...")
            root_node = build_tree(self.html_string)

            # 2. CSS Matching & W3C Style Resolution (CSSOM Phase)
            logger.info("[2/5] Resolving W3C Cascading Styles...")
            css_data = parse_stylesheets(root_node, self.base_url)
            qualified_rules = css_data["qualified_rules"]
            page_rules = css_data["page_rules"]
            ctx.page_rules = page_rules
            ctx.page_width, ctx.page_height = get_resolved_page_size(
                page_rules, 0, "default"
            )

            apply_styles(root_node, qualified_rules)
            resolve_styles(root_node)

            # 3. W3C Render Tree Generation
            logger.info("[3/5] Generating W3C Box Tree...")
            root_box = generate_box_tree(root_node, self.base_url)

            # 4. W3C Block Formatting Context Layout
            logger.info("[4/5] Calculating Layout Geometry...")
            page_map = ctx.page_map
            if root_box is not None:
                # Resolve page 0 @page margins so layout respects @page { margin: ... }
                mt, _mb, ml, mr = get_resolved_margins(page_rules, 0, "default")
                initial_content_width = ctx.page_width - ml - mr
                layout_block_context(
                    root_box,
                    ml,
                    mt,
                    initial_content_width,
                    page_map=page_map,
                    page_rules=page_rules,
                    is_root=True,
                )

            # 5. Rendering Phase
            logger.info("[5/5] Rendering Graphics Context...")

            pdf = fpdf.FPDF(unit="pt", format=(ctx.page_width, ctx.page_height))
            pdf.set_auto_page_break(False)

            # Load custom fonts registered in this document's isolated FontMetrics
            fm = ctx.font_metrics
            if hasattr(fm, "_registered_fonts_data"):
                for _font_key, font_args in fm._registered_fonts_data.items():
                    try:
                        pdf.add_font(
                            font_args["family"],
                            style=font_args["style"],
                            fname=font_args["path"],
                        )
                    except Exception as e:
                        logger.warning(f"Failed to add font to PDF: {e}")

            if root_box is not None:
                # Ensure the first page is created and decorated
                _ensure_page(pdf, 0, page_rules=page_rules, page_names=page_map)

                # 5a. Anchor Registration (Phase 7 Internal Links)
                anchor_map = register_anchors(
                    pdf, [root_box], page_rules=page_rules, page_names=page_map
                )
                # 5b. Main Content (Skip fixed elements for now)
                string_map = {}
                draw_boxes(
                    pdf,
                    [root_box],
                    anchor_map=anchor_map,
                    skip_fixed=True,
                    string_map=string_map,
                    page_rules=page_rules,
                    page_names=page_map,
                )

                # 5c. Global Fixed Elements (Repeat on every page)
                from pypdfpatra.render import collect_fixed_boxes

                fixed_boxes = collect_fixed_boxes([root_box])
                if fixed_boxes:
                    total_pages = len(pdf.pages)
                    pdf._suppress_page_jump = True
                    for page_idx in range(total_pages):
                        pdf.page = page_idx + 1
                        # FPDF caches state per page-insertion but often misses manual
                        # page switching. Invalidate trackers to force re-emission.
                        pdf.font_family = None
                        if hasattr(pdf, "_patra_font_state"):
                            pdf._patra_font_state["family"] = None
                        pdf.draw_color = None
                        pdf.fill_color = None
                        pdf.text_color = None
                        pdf.line_width = -1.0

                        draw_boxes(
                            pdf,
                            fixed_boxes,
                            anchor_map=anchor_map,
                            page_rules=page_rules,
                            page_names=page_map,
                        )
                    pdf._suppress_page_jump = False

                # 5d. Page Margin Boxes (@top-left, etc.)
                total_pages = len(pdf.pages)
                draw_page_margin_boxes(
                    pdf,
                    page_rules,
                    total_pages,
                    anchor_map=anchor_map,
                    string_map=string_map,
                    page_names=page_map,
                )

            # 5. Output Phase
            if target is None:
                logger.info("[5/5] Returning PDF bytes...")
                pdf_bytes = bytes(pdf.output())
                logger.info("Done!")
                return pdf_bytes

            if hasattr(target, "write"):
                logger.info("[5/5] Writing PDF to stream...")
                target.write(bytes(pdf.output()))
                logger.info("Done!")
                return None

            target_path = os.fspath(target)
            logger.info(f"[5/5] Saving to {target_path}...")
            pdf.output(target_path)
            logger.info("Done!")
            return None
