# pdfmarq/paper/render.py

"""
`md_to_pdf` and `md_into` for documentation: the page around the markdown content.

`md_to_pdf` makes a new file. `md_into` writes into a `PDF` that already holds pages of its own,
as a cover, and leaves saving to the caller.
"""
from markdown_it.token import Token
from ..core import PDF
from ..constants import PageSize, A4, Defaults
from ..inline import RichSegment
from ..parts import signatures, signatures_height, page_number
from ..md import MarkdownRenderer, split_frontmatter, pdf_metadata, closing_breaks
from .style import PaperStyle
from .banner import Banner

#--------------------------------------------------------------------------------------------- Page

def md_to_pdf(
  md_text:str,
  output_path:str,
  *,
  style:PaperStyle|None = None,
  page:PageSize = A4,
  margin:float|tuple = Defaults.MARGIN,
  gutter:float = 0,
  two_sided:bool = False,
  base_dir:str|None = None,
  font_dir:str|None = None,
  metadata:dict|None = None,
) -> PDF:
  """
  Convert markdown text to a PDF file.

  Presentation comes from the caller, content from the document.
  `style` is used verbatim, so a caller can set any value, a `PaperStyle()` default included.

  Frontmatter is read for content only: `title`, `author`, `subject` and `keywords`
  seed the PDF metadata, which `metadata=` overrides per key, and the rest feeds the banner.

  Keyword-only after `output_path`, so the parameter order cannot drift from `md_to_docx`.

  Args:
    page: `PageSize` in mm. `page_size("a3")` resolves a preset name,
      `A4.landscape()` flips it, `PageSize(200, 250)` is a custom sheet.
    margin: mm, scalar or CSS-order 1-4 sequence.
    gutter: binding margin in mm, added to the left one, since PDF has no native gutter.
    two_sided: printed on both sides of the sheet, even pages mirroring the margins,
      so the left one and the gutter stay at the bound edge.
    base_dir: root for relative image paths. `None` uses cwd.
  """
  style = _checked(style or PaperStyle())
  pdf = PDF(output_path, width=page.width, height=page.height,
    margin=margin, gutter=gutter, two_sided=two_sided, font_dir=font_dir or "./fonts")
  _into(pdf, md_text, style, base_dir, metadata, ends=True)
  pdf.save()
  return pdf

def md_into(
  pdf:PDF,
  md_text:str,
  *,
  style:PaperStyle|None = None,
  base_dir:str|None = None,
  metadata:dict|None = None,
):
  """
  Write markdown into `pdf` from the cursor as `md_to_pdf` writes a new file:
  metadata, banner, compact banner, page number, content and signing lines.

  For a document that opens with pages of its own, as a cover;
  the caller saves it.
  Once per `PDF`: each call adds page furniture of its own.
  The compact banner starts on the page after the one `md_into` starts on,
  and the page number counts every page, the cover's too.
  A page break that ends `md_text` stays, for what the caller sets after it.
  """
  _into(pdf, md_text, style, base_dir, metadata, ends=False)

def _into(
  pdf:PDF, md_text:str, style:PaperStyle|None, base_dir:str|None, metadata:dict|None,
  ends:bool,
):
  """`md_into` once more, and with `ends` the file ends with it: a closing page break goes."""
  style = _checked(style or PaperStyle())
  fm, _ = split_frontmatter(md_text)
  meta = pdf_metadata(fm, metadata)
  if meta: pdf.metadata(**meta)
  renderer = MarkdownRenderer(pdf, style, base_dir)
  # Warns only when the page-1 banner would have shown the logo
  banner = None
  if fm and (style.banner or style.banner_compact):
    banner = Banner(pdf, style, fm, renderer.frontmatter_picture(fm, "logo", warn=style.banner))
  _draw(pdf, renderer, style, md_text, banner, ends)

def _checked(style) -> PaperStyle:
  """`style` when it is a `PaperStyle`. A wrong one fails here, before anything is drawn."""
  if not isinstance(style, PaperStyle):
    raise TypeError("style must be a PaperStyle, build one with pdfmarq.paper.lang_style()")
  return style

def _draw(
  pdf:PDF, renderer:MarkdownRenderer, style:PaperStyle, md_text:str, banner:Banner|None,
  ends:bool,
):
  """Banner, page chrome, content and signing lines, in drawing order."""
  first = pdf.page_num
  if banner and style.banner:
    banner.draw()
  if banner and style.banner_compact:
    def compact(p:PDF, n:int):
      if n > first: banner.draw_compact()
    pdf.on_page(compact)
    pdf.headroom = style.banner_compact_gap # the text of later pages starts under the banner
  if style.page_number_label:
    number_face = RichSegment("", family=style.font_body, mode=style.body_mode,
      size=style.banner_meta_size, color=style.muted_color)
    def footer(p:PDF, n:int, total:int):
      page_number(p, style.page_number_label, n, total, number_face,
        show_total=style.page_number_total)
    pdf.on_final_page(footer)
  tokens = renderer.parse(md_text)
  title = banner.data.get("title") if banner else None
  if style.banner and style.skip_dup_title and title:
    tokens = _skip_matching_h1(tokens, str(title))
  # Indexed after the drop, so a link to the removed title is plain text
  renderer.index(tokens)
  sign_face = RichSegment("", family=style.font_body, mode=style.italic_mode,
    size=style.sign_size, color=style.muted_color)
  labels = style.sign_lines() if style.sign else []
  # In columns the signing lines stay under their last page when they fit there
  below = signatures_height(pdf, labels, sign_face, gap=style.sign_gap, width=style.sign_w)
  if ends and not labels: tokens = tokens[:closing_breaks(tokens)] # nothing follows them
  renderer.render_tokens(tokens, below=below)
  if labels:
    signatures(pdf, labels, sign_face,
      gap=style.sign_gap, width=style.sign_w, thick=style.banner_rule)

#------------------------------------------------------------------------------------------ Helpers

def _skip_matching_h1(tokens:list[Token], title:str) -> list[Token]:
  r"""
  Drop first 3 tokens if they are `# <title>` matching the frontmatter title.
  Written or read alike: `# Sp\. z o\.o\.` and `# **Report**` match `Sp. z o.o.` and `Report`.
  A heading holding more than text, code and emphasis, as a formula, must match as written.
  """
  if len(tokens) < 3: return tokens
  t0, t1, t2 = tokens[0], tokens[1], tokens[2]
  if not (t0.type == "heading_open" and t0.tag == "h1"
      and t1.type == "inline" and t2.type == "heading_close"):
    return tokens
  children = t1.children or []
  kinds = {"text", "code_inline", "softbreak", "em_open", "em_close", "strong_open",
    "strong_close", "s_open", "s_close"}
  text = "".join(c.content for c in children if c.type in ("text", "code_inline"))
  read_alike = all(c.type in kinds for c in children) and text.strip() == title.strip()
  return tokens[3:] if read_alike or (t1.content or "").strip() == title.strip() else tokens
