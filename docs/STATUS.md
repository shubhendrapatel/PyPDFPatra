# PyPDFPatra — Project Status

Legend: ✅ Done · 🔄 In Progress · ⬜ Not Started

---

### Phase 3: Visual Styling & Forms (✅ Done)
- **Border and Padding**: Render borders (solid, dashed, dotted, double) and padding correctly in `render.py`. (✅)
- **Forms**: Implement replaced element layout for `<input>`, `<textarea>`, `<button>`. (✅)

### Phase 4: Complex Layout Contexts (✅ Done)
- **Lists**: Generate `MarkerBox` for bullets and numbers (`<li>`). (✅)
- **Table Formatting**: Implement W3C Table Formatting Context (`display: table`, `table-row`, `table-cell`, `colspan`, `rowspan`). (✅)

### Phase 5: External Assets & Media (✅ Done)
- **Images**: Download and measure `<img>` elements for replaced layout and PDF rendering. (✅)
- **Fonts**: Map `font-family` to `.ttf`/`.otf` files and embed them into the PDF engine. (✅)

### Phase 6: Print Pagination & Page Breaks (✅ Done)
- **Pagination**: Implement W3C Paged Media logic for page boundaries with `PageGeometryTracker` ($O(\log P)$ per-page geometry & mixed portrait/landscape `@page` sizes). (✅)
- **Layout-Time Fragmentation (`PageBox` Tree)**: `paginate_box_tree()` produces `list[PageBox]` in page-local coordinates with in-place single-page reuse, open split borders, repeating `<thead>` materialization, per-page `fixed_children`, and sequential `draw_pages()` rendering. (✅)
- **Table Fragmentation**: Non-destructive row shifting and repeating `<thead>` materialized directly in continuation `PageBox` trees. (✅)

### Phase 7: PDF Navigation (✅ Done)
- **Hyperlink Annotations**: Clickable links (External URLs and Internal #anchors). (✅)
- **PDF Outlines**: Table of Contents / Bookmarks for Headings. (✅)

### Phase 8: Advanced Selectors & Pseudo-Elements (✅ Done)
- **Complex Selectors**: Descendant ( `div p`), Child (`div > p`), Sibling (`+`, `~`), and Attribute selectors. (✅)
- **Pseudo-Elements**: `::before` and `::after` with `content` support. (✅)
- **Pseudo-Classes**: `:first-of-type`, `:last-of-type`, `:nth-child`, `:nth-of-type`. (✅)
- **Cascade & Specificity**: Full implementation of W3C specificity algorithm and `!important` support. (✅)

### Phase 9: Positioning & Stacking (✅ Done)
- **Relative Positioning**: Offset boxes without affecting flow. (✅)
- **Absolute Positioning**: Remove from flow and position relative to containers (including outer dimension logic). (✅)
- **Fixed Positioning**: Anchor boxes to page coordinates (e.g., footers). (✅ with explicit height requirement for paged media)
- **Z-Index**: Control overlapping paint order. (✅)
- **Note**: Fixed-position elements in paged media (headers/footers) must have explicit `height` CSS property for proper space reservation.

### Phase 9b: CSS Transforms (✅ Done)
- **Transform Functions**: `translate()`, `scale()`, `rotate()`, `skew()`, `matrix()`. (✅)
- **Transform Composition**: Multiple transforms on same element combined into single affine matrix. (✅)
- **Units Support**: Pixel, em, rem, degree, radian for transform arguments. (✅)
- **Visual-Only**: Transforms applied during rendering only, do not affect layout or document flow. (✅)
- **PDF Integration**: Transforms computed as 2D affine matrices and applied via PDF transformation context. (✅)
- **Flex Container**: `display: flex`. (✅ Support for row and column flow)
- **Flex Directions**: `row`, `column`. (✅ Robust axis management)
- **Distribution**: `justify-content` (flex-start, flex-end, center, space-between) and `align-items` (stretch, flex-start, flex-end, center). (✅)
- **Intrinsic Sizing**: Support for "fit-content" behavior on `width: auto` children. (✅)

### Phase 11: Professional Paged Media (✅ Done)
- **Margin Boxes**: Support for `@top-left`, `@bottom-right`, etc. (✅)
- **Page Counters**: Automatic page numbering (`content: counter(page)`). (✅)
- **Running Elements**: Repeating headers/footers via `position: running()`. (✅ Partial)
- **Named Strings**: `string-set` and `string()` for dynamic headers. (✅)
- **Cross-References**: `target-counter()` and `target-text()` for TOCs. (✅)

### Phase 12: Advanced Typography (✅ Done)
- **Text Transform**: `uppercase`, `lowercase`, `capitalize`. (✅)
- **Font Variants**: `small-caps` simulation. (✅)

### Phase 13: Professional Hyphenation & Spacing (✅ Done)
- **Hyphenation**: Automatic line breaking for long words using `pyphen`. (✅)
- **Letter Spacing**: `letter-spacing` (pts/em). (✅)

### Phase 14: CSS 2.1 Floats & Clearance (⬜ Next Up)
- **Floats**: `float: left / right`. Requires complex IFC integration for text flow wrapping.
- **Clearance**: `clear: left / right / both` support to break out of floating contexts.

### Phase 15: CSS3 Backgrounds & Visual Effects (🔄 In Progress)
- **Inline Element Backgrounds**: `background-color` on `display: inline` elements (`<span>`, `<a>`, `<strong>`, etc.). (🔄 In Progress)
  - Workaround: Use `display: inline-block` with padding for backgrounds on inline elements
  - Full `display: inline` background support requires careful integration with fixed positioning without side effects
  - Initial implementation was too invasive and caused fixed element positioning regression
  - Planned re-implementation: Calculate inline bounds as a separate pass after layout, with stricter guards for fixed elements
- **SVG Rendering**: Integration of an SVG engine (e.g., `svglib` or raw paths). (⬜)
- **Borders**: `border-radius` (Rounded corners). (⬜)
- **Transparency**: `opacity` support for text and boxes. (⬜)
- **Backgrounds**: Linear gradients (`linear-gradient`) and `background-size: cover/contain`. (⬜)

### Phase 16: CSS 2.1 Layout Polish (⬜ Planned)
- **Min/Max Dimensions**: `min-width`, `max-width`, `min-height`, `max-height`.
- **Vertical Alignment**: Full `vertical-align` support (top, middle, bottom, etc.) in IFC and Tables.
- **Overflow & Clipping**: `overflow: hidden / clip` support for box boundaries.
- **Horizontal Margin Clipping**: Enforce Left/Right margins in `render.py` for all in-flow elements to prevent overlap with side margin boxes. (⬜ Deferred)
- **Text & Lists**: `text-indent`, `word-spacing`, and `list-style-position`.
- **Table Polish**: `caption-side: bottom` and `visibility: collapse`.

### Phase 17: Multi-Column Layout (⬜ Not Started)
- **CSS Multi-col**: `columns`, `column-gap`, `column-rule`.

### Phase 18: Modern CSS4 Selectors & Logic (⬜ Not Started)
- **Functional Pseudo-classes**: Support for `:is()`, `:where()`, and complex `:not()`.
- **Relational Pseudo-class**: Support for the `:has()` "parent" selector (requires selector engine refactor).
- **Advanced Colors**: Implementation of `color-mix()` and wide-gamut colors logic.

### Phase 19: CSS Grid Layout (⬜ Not Started)
- **Grid Container**: `display: grid`.
- **Grid Tracks**: `grid-template-columns`, `grid-template-rows`.
- **Grid Items**: `grid-column`, `grid-row` placement.
- **Grid Gaps**: `column-gap`, `row-gap`.

### Phase 20: Interactive PDF Forms (⬜ Not Started)
- **AcroForms**: Fillable text inputs, checkboxes, and radio buttons.
- **Form Actions**: Basic submit/reset behavior inside PDF.

### Phase 21: Next-Gen Logical CSS (⬜ Future)
- **Smart Theming**: `light-dark()` and `color-mix()` for automatic PDF styling.
- **Layout Logic**: `calc-size()` and `@layer` support for robust document architectures.
- **Conditional Styles**: Basic implementation of `if()` for template logic.
- **Container Queries**: Support for `@container` to allow components to resize gracefully within columns.

---

## Modules

### ✅ Created & Working

| File | Purpose |
|---|---|
| `src/pypdfpatra/html.py` | Public `HTML(string=/filename=).write_pdf(target=)` API (file path, `PathLike`, `BytesIO`, or `bytes` when `target=None`), W3C pipeline orchestration |
| `src/pypdfpatra/api.py` | HTML → DOM `Node` tree (void elements, HTML5 optional-closing & matched end-tag stack recovery) |
| `src/pypdfpatra/exceptions.py` | Custom `PyPDFPatraError` exception hierarchy (`InvalidInputError`, `HTMLParseError`, `CSSParseError`, `FontLoadError`, `LayoutError`, `RenderError`) |
| `src/pypdfpatra/render.py` | Rendering orchestrator (`draw_boxes`) and backwards-compatible facade |
| `src/pypdfpatra/rendering/backend.py` | FPDF2 page switching (`ensure_page`), state invalidation, and margin lookup |
| `src/pypdfpatra/rendering/backgrounds.py` | Block and inline background painters |
| `src/pypdfpatra/rendering/borders.py` | CSS border painter (solid, dashed, dotted, double, 3D styles) |
| `src/pypdfpatra/rendering/text.py` | Inline text, vector markers, letter-spacing, small-caps, and text-decoration painter |
| `src/pypdfpatra/rendering/images.py` | Image and alt-text fallback painter |
| `src/pypdfpatra/rendering/page_chrome.py` | `@page` backgrounds/borders, margin boxes, anchors, and fixed-box collection |
| `src/pypdfpatra/defaults.py` | **Global Config** — A4 dimensions, standard margins, and content area constants |
| `src/pypdfpatra/colors.py` | Named colors registry and cached CSS color parsing |
| `src/pypdfpatra/logger.py` | Library logger using `NullHandler` (host app controls logging) |
| `src/pypdfpatra/engine/__init__.py` | Exports the engine's public surface (`resolve_styles`, `generate_box_tree`, etc.) |
| `src/pypdfpatra/engine/constants.py` | Integer `BOX_TYPE_*` dispatch flags for Cython `Box` subclasses |
| `src/pypdfpatra/engine/context.py` | Per-render `DocumentContext` (`contextvars`) for thread-safe `FontMetrics` and page dimensions |
| `src/pypdfpatra/engine/tree.pxd` | Cython header — `Node` and `Box` hierarchy declarations |
| `src/pypdfpatra/engine/tree.pyx` | Cython `Node` and `Box` subclasses (`BlockBox`, `InlineBox`, `TextBox`, etc.) |
| `src/pypdfpatra/engine/font_metrics.py` | Font registration, per-PDF font state tracking, and bounded text width cache |
| `src/pypdfpatra/engine/image.py` | Fetch and measure `<img>` elements on the PDF canvas |
| `src/pypdfpatra/engine/page.py` | Page size, `@page` CSS rules, margin resolution, and page-break handling |
| `src/pypdfpatra/engine/styling/css_parser.py` | Parse `<style>` blocks and external `.css` files via `tinycss2` |
| `src/pypdfpatra/engine/styling/matcher.py` | Indexed CSS selector matching (`PreprocessedRule`), specificity, and `!important` |
| `src/pypdfpatra/engine/styling/resolve.py` | **CSSOM** — UA defaults, CSS inheritance, shorthand fast-path, final style resolution |
| `src/pypdfpatra/engine/styling/shorthand.py` | Expand `margin`, `padding`, `border`, `font`, `flex`, `background` shorthands |
| `src/pypdfpatra/engine/styling/user_agent.py` | Default W3C browser styles for HTML elements |
| `src/pypdfpatra/engine/styling/utils.py` | Canonical CSS length (`parse_css_length`, `parse_length`) and `parse_font_size` utilities |
| `src/pypdfpatra/engine/styling/transform_parser.py` | Parses CSS `transform` property values into structured format |
| `src/pypdfpatra/engine/styling/transform_matrix.py` | Converts transform functions to PDF affine matrices and composes them |
| `src/pypdfpatra/engine/layout/box_generator.py` | **Render Tree** — converts DOM `Node` tree → W3C `Box` subclasses via `display` |
| `src/pypdfpatra/engine/layout/block.py` | **Block Formatting Context (BFC)** — vertical stacking, W3C width/height math, margin collapsing |
| `src/pypdfpatra/engine/layout/floats.py` | **Float & Clearance Manager** — active float tracking and IFC line-geometry narrowing |
| `src/pypdfpatra/engine/layout/positioning.py` | **Positioned Layout** — `position: absolute` and `position: fixed` placement |
| `src/pypdfpatra/engine/layout/inline.py` | **Inline Formatting Context (IFC)** — horizontal text flow, line boxes, cached hyphenation |
| `src/pypdfpatra/engine/layout/table.py` | **Table Formatting Context (TFC)** — dynamic column widths, cell alignment, repeating `<thead>` |
| `src/pypdfpatra/engine/layout/flex.py` | **Flex Formatting Context** — row/column flow, `justify-content`, `align-items` |
| `src/pypdfpatra/engine/layout/pagination.py` | **Layout-Time Page Fragmenter** — `PageBox` model & `paginate_box_tree()` producing page-local trees |

### ⬜ Still Needs to be Created

| File | Purpose | Priority |
|---|---|---|
| `engine/font_resolver.py` | Resolve `font-family` → actual font file, load into `fpdf2` | 🟡 Medium |

---

## CSS W3C Spec Compliance

### Box Model (CSS2.1 §8)

| Property | Status |
|---|---|
| `width`, `height` — `<length>`, `auto` | ✅ |
| `min-width`, `max-width`, `min-height`, `max-height` | 🔄 (Phase 16) |
| `box-sizing: content-box / border-box` | ✅ |
| `margin-top/right/bottom/left` | ✅ |
| `padding-top/right/bottom/left` | ✅ |
| `margin: <shorthand>`, `padding: <shorthand>` | ✅ |
| `border-width / border-style / border-color` | ✅ |
| Margin collapsing (§8.3.1) | ✅ |

### Visual Formatting / Display (CSS2.1 §9)

| Property | Status |
|---|---|
| `display: block` | ✅ |
| `display: none` | ✅ |
| `display: inline` | ✅ |
| `display: list-item` | ✅ |
| `display: inline-block` | ✅ |
| `display: table`, `table-row`, `table-cell` | ✅ |
| `position: static` (normal flow) | ✅ |
| `position: relative / absolute / fixed` | ✅ |
| `z-index` | ✅ |
| `transform: translate() / scale() / rotate() / skew() / matrix()` | ✅ (Phase 9b) |
| `float: left / right` | 🔄 (Phase 14) |
| `display: flex` | ✅ |
| `display: grid` | ⬜ (Phase 19) |
| `overflow` | 🔄 (Phase 16) |

### Typography (CSS2.1 §15–16)

| Property | Status |
|---|---|
| `font-size` — UA defaults (`2em`, `1.5em`) | ✅ |
| `color` | ✅ |
| `font-family` | ✅ |
| `font-weight: bold` | ✅ |
| `font-style: italic` | ✅ |
| `text-decoration: underline / line-through` | ✅ |
| `vertical-align: top / middle / bottom / baseline` | 🔄 (Phase 16) |
| `line-height` | ✅ |
| `text-align: left/center/right/justify` | ✅ |
| `hyphens: auto` | partial (pyphen) |
| `text-transform: uppercase / lowercase / capitalize` | ✅ |
| `letter-spacing` | ✅ |
| `font-variant: small-caps` | ✅ |
| Inline text line-wrapping (IFC) | ✅ |

### Backgrounds & Colors (CSS2.1 §14)

| Property | Status |
|---|---|
| `background-color` — hex (`#rrggbb`) | ✅ |
| `background-color` — named colors, `rgb()` | ✅ |
| `background-image` | ✅ |
| `background-size: cover / contain` | 🔄 (Phase 15) |
| `opacity` | 🔄 (Phase 15) |
| `border-collapse: collapse` | ⬜ |

### CSS Length Units

| Unit | Status |
|---|---|
| `px`, `%`, `auto`, `inherit`, `currentColor` | ✅ |
| `em` | ✅ |
| `rem` | ✅ |
| `pt`, `cm`, `mm`, `in` | ✅ |

---

## Pipeline Stages

| Stage | Spec | Status |
|---|---|---|
| HTML Parsing → DOM | WHATWG HTML | ✅ |
| CSSOM — Cascade + Inheritance | CSS2.1 §6 | ✅ |
| User-Agent Default Styles | WebKit / HTML5 | ✅ |
| Render Tree (Box Tree) generation | CSS2.1 §9.1 | ✅ |
| Block Formatting Context (BFC) | CSS2.1 §9.4.1 | ✅ |
| Inline Formatting Context (IFC) | CSS2.1 §9.4.2 | ✅ |
| Painting / Z-order | CSS2.1 App. E | ✅ |
| Stylesheet parsing (`<style>` / `.css`) | CSS2.1 §2 | ✅ |
| Page model / `@page` rules | CSS Paged Media | ✅ Done |
| Margin boxes / Page numbering | CSS Paged Media | ✅ Done |
| Floats & Clearance | CSS2.1 §9.5 | 🔄 (Phase 14) |
| CSS3 Visuals (Borders/Gradients) | Various CSS3 Modules | 🔄 (Phase 15) |
| Layout Polish (Min/Max, Align) | CSS2.1 / Misc | 🔄 (Phase 16) |
| Multi-column Layout | CSS Multi-col | ⬜ (Phase 17) |
