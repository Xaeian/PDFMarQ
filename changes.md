# Changes `pdfmarq`

## `0.7.3` Pictures

- A diagram, formula or picture left out warns with the reason
- `MARQ_CACHE_DIR` names the folder drawn diagrams and formulas stay in
- Documents with many formulas set several times faster
- Fix: phone photos stand upright
- Fix: a diagram `mmdc` refuses is no longer sent to mermaid.ink
- Fix: a missing picture no longer shows its path in the document

## `0.7.2` Cover, tables

- `legal.md_into` writes a letter or contract after your own pages, such as a cover
- Fix: a heading no longer stays alone at the foot of a page when the table under it moves on
- Fix: a formula over several lines in a quote no longer shows the `>` marks of its lines
- Fix: the page stays A4 under any `unit=`

## `0.7.1` Columns & floats

- Two columns in any document, the last page balanced, `<!-- group wide -->` across the page
- Pictures and tables float to the next column instead of leaving a gap
- A table too narrow for its words says so
- Tables in a face of their own, equation numbers on the left: `font_table`, `math_number_left`
- Printing on both sides, even pages mirrored for binding: `two_sided`
- A code line too long goes on indented
- Fixes across hyphenation, links, formulas, bibliography and page breaks

## `0.7.0` Slides & articles

- Slides: 16:9 pages, boxes laid out as pages
- Kerned text with the `[kerning]` extra
- Articles: indented paragraphs, ruled and double-ruled tables, columns of their own heights, drop caps
- No line ends with a lone `w` or `i`, and no unit leaves its number
- Authors with ORCID and e-mail
- Titled bibliography
- Portuguese preset
- Text a package sets itself, flowing across columns and pages
- Fix: text sat high in lines, cells and callouts
- Fixes across `text()`, code blocks, dashes and metadata

## `0.6.1` Mail merge

- `pdfmarq.merge`: templates filled from one record or a table
- `PDF` margins, `column_index` and `fonts.register_file`
- Messages only through `warnings`
- Fix: mermaid diagrams failed to render
- Fix: long tables and listings split from their group
- Fix: Polish letters, frontmatter and titles

## `0.6.0` Legal documents

- Breaking: `md_to_pdf` and the banner moved to `pdfmarq.paper`
- Breaking: the markdown engine works in mm only
- `pdfmarq.legal`: letters, contracts, language versions side by side
- `pdfmarq.paper.md_into` writes after a cover
- Columns, justified and hyphenated text, small capitals
- Fixes across lists, links, metadata and SVG

## `0.5.4` Wrapping and arrows

- Fix: SVG arrowheads missing
- Fix: text overflowing its box or split mid-word
- Fix: short table columns squeezed
- Fix: repeated emoji drawn once

## `0.5.3` SVG fonts

- SVG text uses document fonts, `register_fonts` adds more

## `0.5.2` Math input

- LaTeX math delimiters `\[...\]` and `\(...\)` accepted
- `\tag{...}` labels the equation instead of reaching the engine
- Block equations sit at body size with even spacing, matching inline math

## `0.5.1` Image sizing

- Block images fill text width down to `image_min_dpi`
- Images alone in a paragraph become a row of figures, wrapping into a grid
- Mermaid diagrams size like any other figure
- `inline_image_max_h` applies, scaled off surrounding font
- Fix: `max_h` ignored for block SVG

## `0.5.0` Vector math

- MathJax engine: formulas stay vector, with `\underbrace`, `cases`, `substack` and stretchable delimiters
- `math_font` picks typeface, `math_engine` backend
- Lines and columns size themselves to the formula they hold
- Fix: outline destinations, formulas holding `<`, leading `---`

## `0.4.2` Naming

- Style fields renamed: `font_body`, `banner`, `banner_compact`, `sign`
- Sign scenarios from `sign_labels`
- Dropped `margin_lr` and attr image sizing

## `0.4.1` Deps cleanup

- `Pygments` naming unified across extras

## `0.4.0` Caller-owned styling

- Breaking: `render:` block dropped, `page=A4` replaces `width` / `height` / `landscape`
- Breaking: `compress()` removed
- Fixes across fonts, heading anchors and mermaid

## `0.3.3` List numbering

- Ordered lists follow author's numbering
- Fix: two-digit markers `10.` split across lines
- Fix: `^sup^` / `~sub~` baseline
- Fix: nested lists indented 4+ spaces flattened

## `0.3.2` Gutter

- `render:` keys `gutter`, `header`
- Fix: PDF generation without markdown

## `0.3.1` Fonts & mermaid

- Font mode fallback, `heavy_mode` in headings
- Frontmatter `logo:` via `base_dir`
- Mermaid: info-string DSL, `font_body` labels
- Fix: unicode glyphs like **Ω**

## `0.3.0` Directives & image DSL

- Directives `<!-- pagebreak -->`, `<!-- group -->`
- Image title DSL: `max_w max_h w h scale align`
- Frontmatter `render:` block
- Auto-derived table + footnote font sizes

## `0.2.0` HTML, tables & languages

- Basic HTML tags: `<b>`, `<i>`, `<code>`, `<br>`, `<hr>`
- Headerless tables _(single-row card layout)_
- Callout labels, language presets `en` `pl` `de` `fr` `es` `it` `cs` `sk`
- Improved image handling in tables

## `0.1.1` Names

- Shorter variable names and metadata

## `0.1.0` Initial release

Fluent, cursor-based PDF generation.
The `[md]` extra renders markdown with banner headers, syntax highlighting, math, mermaid and footnotes.
