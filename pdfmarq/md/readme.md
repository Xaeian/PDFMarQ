# `pdfmarq.md`

Markdown engine: content drawn into the current frame of a `PDF`.
Requires `pip install pdfmarq[md]`.

The engine draws content only.
The page around it (banner, header, footer, signing lines) belongs to document packages:

- [`pdfmarq.paper`](../paper/readme.md): documentation with frontmatter banner, `md_to_pdf` and `md_into`
- [`pdfmarq.legal`](../legal/readme.md): letters, statements, contracts, parallel versions, `md_to_pdf` and `md_parallel_to_pdf`

## Engine API

```py
from pdfmarq import PDF
from pdfmarq.md import MarkdownRenderer, MarkdownStyle

pdf = PDF("out.pdf")
renderer = MarkdownRenderer(pdf, MarkdownStyle(), base_dir=".")
renderer.render(text) # parse + index + render_tokens, frontmatter dropped
pdf.save()
```

`render()` draws a whole document at once.
Packages that lay out pages themselves work in steps:

- `renderer.parse(text)` returns tokens, frontmatter dropped
- `renderer.index(tokens)` registers heading slugs that `[text](#slug)` links resolve to and draws all formulas, once per document before any part is drawn;
  `index(tokens, prefix="v2-")` keeps anchors of several documents in one file apart
- `renderer.draw_formulas(tokens)` draws formulas alone, all in one run of Node, which takes a second to start
- `renderer.render_tokens(tokens[a:b])` draws any slice into the current frame
- `renderer.render_tokens(part, style)` sets that part in its own style; heading slugs and equation numbers run on across parts
- `renderer.render_tokens(part, below=mm)` keeps `mm` free under the last page of a part in columns, for signing lines; each call opens and balances its own columns
- `MarkdownRenderer.off_page(width, style, base_dir, font_dir)` is the engine on an off-page sheet, measuring parts before they are drawn
- `renderer.segments(inline, base)` gives `RichSegment`s of an inline token grown from `base`, for text a package draws itself, such as captions
- `renderer.resolve_path(src)` resolves paths against `base_dir`
- `renderer.frontmatter_file(fm, key)` gives the file that `key` names in frontmatter, warning when it is missing;
  `renderer.frontmatter_picture(fm, key)` warns of a picture that does not open as well

Functions of `pdfmarq.md` go with them:

- `top_blocks(tokens)` gives `(start, end)` of each top-level block, `<!-- group -->` counting as one
- `first_section(tokens)` gives where the first `##` starts, and `closing_breaks(tokens)` where closing page breaks start, for a file ending there to leave them out
- `group_options(content)` gives `["wide"]` for `<!-- group wide -->`, the one option of groups, which spans the page between runs of columns
- `split_frontmatter(text)`, `metadata_from_frontmatter(fm)` and `pdf_metadata(fm, overrides)` read frontmatter, which the engine itself never draws
- `people(value)` reads `author`-like values as persons, each a mapping with `name` first, ORCID or e-mail after a name joining it, and `byline(value)` gives their names on one line

Inside `pdf.columns(...)` content width, margins and page breaks follow the current column, so every block (tables, lists, images, formulas) flows through columns unchanged.

## Flowing text

```py
MarkdownStyle(justify=True, hyphenate="pl", keep_together=False, h2_size=None)
```

- `justify` sets paragraphs flush to both edges.
  Lines may tighten their spaces to three quarters of their width to take one more word, as page layout programs do.
  The last line and lines ended by a hard break stay left.
- `hyphenate` names the language whose `pyphen` patterns split words at line ends of paragraphs.
  Headings and table cells keep their words whole.
- `kerning=True` kerns letter pairs of TrueType text, as `AV` and `Ty` want, through `PDF.kerning`.
  It needs `uharfbuzz`, the `[kerning]` extra.
- `bind_single_letters="aiouwz"` names one-letter words that keep to the next word, so no line ends with `w` or `i`, as Polish typesetting asks.
  Capitals bind only where a sentence or clause opens, after a stop, colon or bracket, or among capitals, as in titles, so `Table I` and Roman `V` stay free.
  Letters opening a bracket or quote bind too, as `(w` or `„w`.
  Numbers keep to their units, `5 V`, by a space that justifying never stretches, and a unit after a number pulls no word along.
  It holds in paragraphs, lists, quotes, headings, table cells and titles of `paper` and `legal`.
  `lang_style` sets it for `pl`, `cs` and `sk`.
  Text copies out with its plain spaces.
- `keep_together=False` lets text flow, so columns end evenly.
  Paragraphs split with at least two lines on each side, and lists go item by item.
  Headings reserve room for themselves, as drawn, and three lines of text after them.
  Before a table, code block, image or formula they reserve its first rows or lines, as with `keep_together` on.
  Quotes, callouts and groups always stay whole.
- Heading size `None` follows `body_size`.
- `first_indent` sets first lines of body paragraphs in by that many mm, as books and journals do.
  Paragraphs of lists, quotes and footnotes keep flush,
  and so do those opening in lowercase right under a formula, going on with its sentence: `where x is ...`.
- Ordered lists keep their delimiter, `1.` or `1)`, and the author's numbers when they increase.

Defaults (`justify=False`, `hyphenate=None`, `keep_together=None`, sizes 20/16/13/11) give classic documentation look.
`keep_together=None` keeps paragraphs and lists whole in one column and lets them flow in columns.

`columns=2` sets text in two columns `column_gap` mm apart, the last page balanced.
With `floats`, pictures, tables and groups setting them under captions, without headings, wait for the top of the next column when they miss the rest of this one, while text fills it, one block at each column's top.
Groups of text, and whatever stands in lists, quotes or definitions, stay where written.
Wide groups, and tables whose words no column holds, stand across the page where written when that page holds them, under balanced text before them, and otherwise wait for the top of the next one.
Those no page holds stand where written.
Blocks keep their order, and those still waiting where a run of columns ends stand right after it, as without `floats`.
A run ends at a page break, `#` with `h1_page_break` included.
Blocks still waiting as the bibliography begins take the top of a column or page among its entries.
Where its entries end before such a frame opens, a narrow block stands right before them instead, with entries beside or under it.
Bibliography parts from its text where waiting blocks fit under that text, or a wide one would follow its last entry.
Wide blocks then stand across the page between them, and one narrow figure or group behind them opens its columns, while tables, which part by rows, or two blocks keep their own columns.
Text before the first `##` spans the page, and without `floats`, `<!-- group wide -->` sets its blocks across it between runs of columns.

## Math

Two engines draw `$x^2$` and `$$...$$`, both to vector paths:

| `math_engine` | Renderer | Covers | Needs |
| ------------- | -------- | ------ | ----- |
| `auto` _(default)_ | MathJax, else mathtext | whichever is installed | - |
| `mathjax` | MathJax 4 | LaTeX math: `\underbrace` with its label, `\begin{cases}`, `\substack`, stretchable delimiters | Node + two npm packages |
| `mathtext` | matplotlib mathtext | subset: no brace accents, no cases | `matplotlib` only |

```sh
npm install -g mathjax @mathjax/mathjax-newcm-font
```

`math_font` picks typeface, from font packages MathJax ships.
Each was measured against 230 TeX symbols technical documents reach for: Greek, operators, relations, arrows, set and logic notation, blackboard, script and fraktur alphabets, stretchable delimiters, accents, `cases`, `substack`, matrices, and Polish and German diacritics inside `\text{}`.

| `math_font` | Face | Coverage |
| ----------- | ---- | -------- |
| `newcm` _(default)_ | New Computer Modern | complete, modern LaTeX look |
| `stix2` | STIX Two | complete, Times-like |
| `modern` | MathJax Modern | complete, Computer Modern lineage |
| `termes` | TeX Gyre Termes | Times-like, no `\square` |
| `pagella` | TeX Gyre Pagella | Palatino-like, no `\square` |
| `dejavu` | DejaVu Math | sans, no `\square` |

Two of MathJax's packages are left out.
`tex` has no stretchable brace, so `\underbrace` comes out broken.
Fira Math misses 21 symbols, among them `\setminus` `\bigcup` `\bigcap` `\top` `\bot` `\vdots`: sans documents are better served by `dejavu`.

Formulas holding a character their font lacks are rendered again in `newcm`, which covers the whole range, with one warning.
One formula in a second typeface reads as a choice.
The alternative is an empty box mid-line, because MathJax would reach for a system face reportlab does not have either.

Each font is a separate npm package: `newcm` needs `@mathjax/mathjax-newcm-font`, `stix2` needs `@mathjax/mathjax-stix2-font`, and so on.
Asking for one that is not installed warns and falls back to `newcm`.

`math_fontset` belongs to mathtext and MathJax ignores it.
MathJax output is scaled so formula x-height matches body text.
Each formula stands alone: `\newcommand`, `\def` or `\label` in one is unknown to the next.
Formulas neither engine can draw stay in the document as code, with a warning naming the reason.

`PDFMARQ_NODE_MODULES` names the global `node_modules` directory when asking `npm root -g` for it is too slow.
Deployments usually know this path.

Spellings mathtext rejects are rewritten to ones it accepts (`\le` to `\leq`, `\underbrace` to `\underline`), and `math_fontset` takes a matplotlib preset _(`stix`, `stixsans`, `cm`, `dejavusans`, `dejavuserif`)_ or a font family from `font_dir`, so formulas can carry document typeface.
Families that cannot be loaded warn and fall back to `stixsans`.

Block formulas wider than the column are scaled to fit, with a warning.
Splitting it across two `$$` blocks reads better than shrinking.

## Internal links

Markdown anchor links work out of the box:

```md
See the [Notify characteristic](#bluetooth-low-energy) section.

## Bluetooth Low Energy
...
```

Each heading auto-registers a GitHub-style slug _(lowercase, spaces → hyphens, unicode preserved)_.
Links to missing slugs keep their look but do nothing, rather than crashing the build.
Footnote refs `[^1]` jump to their definitions the same way.

## Local links

Paths without scheme _(`[x](file.md)`, `[x](folder/doc)`, `[x](/absolute/path)`)_ get link style _(blue + underline)_ but no clickable action by default, since PDF can't follow filesystem links.
Set `link_root` to make them real URLs:

```py
MarkdownStyle(
  link_root="https://docs.company.com",  # root to prepend
  link_base="projects/foo",              # subfolder this doc sits in
)
```

Resolution:
- `[x](file.md)` → `https://docs.company.com/projects/foo/file.md`
- `[x](/abs/path)` → `https://docs.company.com/abs/path` _(absolute ignores base)_

## Style

```py
MarkdownStyle(
  h1_page_break=False, # True for chaptered documents
  h1_size=20, h2_size=16, h3_size=13, h4_size=11, h5_size=11, h6_size=11,
  table_zebra=True, table_zebra_bg=(0.985, 0.99, 0.995),
  table_header_bg=None, # the header row unshaded
  table_rules="grid", # `rows` without vertical rules, `head` above, below and under the header
  table_double=False, # the rules above and below the table drawn double, as IEEE journals do
  font_table=None, # a face of its own for table cells, as a journal's narrower one
  math_number_left=False, # equation numbers at the left edge, as some journals set them
  footnote_label=None, # a rule above the footnotes, True a title in the style's language
)
```

`lang_style("pl"|"de"|...)` builds a `MarkdownStyle` with callout labels and bibliography word of a built-in preset _(`en`, `pl`, `de`, `fr`, `es`, `it`, `cs`, `sk`, `pt`)_.
Document packages layer their own labels on top.

Above footnotes `footnote_label=None` draws a thin rule, which suits notes and short acts.
`footnote_label=True` titles them instead, as a level-2 heading, with the word of its language: `Literatura` in `pl`, `References` in `en`.
Any text titles them with its own word, as `footnote_label="Bibliografia"`.
`pdfmarq.paper` titles them unasked, while the engine and `pdfmarq.legal` keep the rule.
Documents ending with a heading have titled them already: entries follow that heading, with no second title and no rule.

## Features

```md
# Headings h1 through h6

**bold** *italic* ***bold italic*** ~~strike~~ `inline code`

- Unordered lists
  - Nested
1. Ordered lists

| GFM | tables |
| --- | -----: |
| A   |  right |

Math inline: $E = mc^2$  Block: $$\int_0^1 x\,dx$$

> Blockquote with left border

> [!NOTE]
> GitHub-style callouts: NOTE / TIP / IMPORTANT / WARNING / CAUTION

Footnotes[^1] and emoji :rocket: :sparkles:
[^1]: Definition at end of doc.
```

Fenced code is coloured by Pygments, and a `mermaid` block draws a diagram.

Paragraphs and tables pre-measure their height, so page breaks never leave a lone first line behind.
With `keep_together` on, blocks that do not fit move on whole; off, paragraphs split with at least two lines on each side.

## HTML support

A small whitelist of raw HTML tags is recognized inside markdown.
Everything else _(`<table>`, `<div>`, `<span>`, `<style>`, attributes)_ is dropped silently.

- `<b>`, `<strong>`: bold
- `<i>`, `<em>`: italic
- `<code>`: inline code _(mono family, code colors)_
- `<br>`: hard line break
- `<hr>`: horizontal rule _(block-level)_

Tag set lives in `pdfmarq/md/md_html.py` if you need to extend it.

### Headerless tables

Markdown tables require a header row per spec, but single-row "card" layouts are a common pattern.
Tables with header but no body render as headerless, useful for label/value blocks and contact cards:

```md
| ![](logo.svg) | Pocket Diagnostics Poland sp. z o.o<br>80-890 Gdańsk<br>Jana Heweliusza 11/811 |
| --- | --- |
```

### Setext-heading-with-image recovery

```md
![diagram](schema.svg)
---
```

CommonMark parses this as a setext h2 with image as heading text.
That would draw the image as a thumbnail, at inline size of the heading.
`pdfmarq` detects image-only setext and renders it as a block image followed by `<hr>`, as the author meant.

## Mixing with core API

```py
from pdfmarq import PDF, RichSegment
from pdfmarq.md import MarkdownRenderer, MarkdownStyle
from pdfmarq.parts import signatures
pdf = PDF("out.pdf", font_dir="./fonts")
# Hand-crafted cover page
pdf.font("Helvetica", 36, "Bold").cursor(0, 80).text("Title", 170, align="C")
pdf.new_page()
# Markdown body
renderer = MarkdownRenderer(pdf, MarkdownStyle())
renderer.render(open("body.md").read())
# Signing lines
label = RichSegment("", family="Helvetica", mode="Oblique", size=9, color=(0.4, 0.4, 0.4))
signatures(pdf, ["Signature"], label, gap=20, width=70, thick=0.3)
pdf.save()
```

## Optional deps for features

Installed by `pip install pdfmarq[md]`:
- `Pygments`: syntax highlighting in code blocks
- `matplotlib`: math formulas (`$x^2$`, `$$...$$`), the fallback engine
- `emoji`: `:shortcode:` emoji
- `pyphen`: hyphenation patterns for `hyphenate`
- `fonttools`: the font's own small capitals for `title_caps`

Installed by `pip install pdfmarq[kerning]`:
- `uharfbuzz`: kerned letter pairs for `kerning`

System tools via npm, **not on PyPI**:
- `mermaid-cli` for ` ```mermaid ` blocks: `npm install -g @mermaid-js/mermaid-cli`.
  Without it diagram source goes to `mermaid.ink` over HTTP, with one warning per process.
  `mermaid_remote=False` keeps it offline and renders a code block instead.
- `mathjax` + its font for math: `npm install -g mathjax @mathjax/mathjax-newcm-font`.
  Without it formulas fall back to matplotlib, see [Math](#math).

Missing dependencies degrade their feature, never the document: code renders without highlighting, and diagrams and formulas come out as their own source, with a warning naming the reason.

## Drawings kept on disk

Drawn diagrams and MathJax formulas stay in `~/.cache/marq`, where the next document finds them, and docmarq reads the same diagrams.
`MARQ_CACHE_DIR` in the environment names another folder.
