# pdfmarq/md/md_footnotes.py

"""
Footnote and definition-list rendering.

Footnotes: end-of-document collection with a short horizontal rule.
Each entry gets a named PDF bookmark so in-body `[^n]` refs navigate to it.

Definition list: `Term` (bold) above `: definition` (indented).
"""

from markdown_it.token import Token
from ..inline import RichSegment, RichText, render_rich, measure_rich, flow_rich
from ..warn import measuring
from ..utils import smaller_size
from .md_blocks import FLOW_MIN_LINES

#----------------------------------------------------------------------------------- FootnotesMixin

class FootnotesMixin:
  """Footnote section rendering and definition lists. Mixed into `MarkdownRenderer`."""
  def _render_footnote_block(self, tokens:list[Token], start:int) -> int:
    """
    Render footnote collection at end of document.

    `style.footnote_label` titles the section with a level-2 heading, drawn as the document's are:
    `True` in the style's language, as `footnote_word` gives it,
    or its own word, as `"Bibliografia"`.
    `None` draws a thin HR instead, the smaller font signalling reference matter on its own.
    Either keeps with the first entry, never alone at the foot of a column or page.
    A document that ends with a heading has titled the section itself,
    so the entries follow that heading as a paragraph would, with no second title and no rule.
    """
    s = self.style
    end = self._find_close(tokens, start, "footnote_block_open", "footnote_block_close")
    # One typographic ladder step below body,
    # so the bibliography reads at the same relative weight in both formats.
    biblio_pt = smaller_size(s.body_size)
    first = next((k for k in range(start + 1, end) if tokens[k].type == "footnote_open"), None)
    with measuring():
      entry = None if first is None else self._entry(tokens, first, end, biblio_pt)[1]
    lead = 0 if entry is None else measure_rich(self.pdf, entry) # the first entry
    if start > 0 and tokens[start - 1].type == "heading_close":
      pass # the author's own title, its level and its word, right above the entries
    elif s.footnote_label:
      title = s.footnote_word if s.footnote_label is True else s.footnote_label
      self._render_heading(2, self._md.parseInline(title)[0], lookahead_mm=lead)
    else:
      rule = 2 * s.para_gap + lead
      if rule <= self.pdf.fresh_height: self.pdf.keep(rule)
      self.pdf.enter(s.para_gap)
      # Full-width HR separator.
      x = self._indent_mm
      w = self.pdf.content_width - x
      self.pdf.cursor(x, self.pdf.y)
      self.pdf.stroke_color(*s.hr_color)
      self.pdf.line(w, 0, s.hr_thick)
      self._reset_stroke()
      self.pdf.enter(s.para_gap)
    i = start + 1
    while i < end:
      t = tokens[i]
      if t.type == "footnote_open":
        label, entry, rest, j = self._entry(tokens, i, end, biblio_pt)
        x = self._indent_mm
        tall = measure_rich(self.pdf, entry)
        if tall <= self.pdf.fresh_height: self.pdf.keep(tall) # kept whole where a frame holds it
        y = self.pdf.y
        self.pdf.cursor(x, y)
        self.pdf.anchor(f"{self._anchors}fn_{label}") # [^label] refs navigate here
        if tall > self.pdf.fresh_height: # taller than any frame: it flows on, a line at a time
          flow_rich(self.pdf, entry, x, min_lines=FLOW_MIN_LINES)
          self.pdf.cursor(x, self.pdf.y + s.list_gap)
        else:
          h = render_rich(self.pdf, entry, x, y)
          self.pdf.cursor(x, y + h + s.list_gap)
        if rest:
          self._render_footnote_rest(rest, biblio_pt)
        i = j
      i += 1
    return end + 1

  def _entry(self, tokens:list[Token], i:int, end:int, size_pt:float) -> tuple:
    """
    The footnote opening at `i` as the bibliography sets it:
    its label, its first paragraph after the `[n]` label as one text in this frame's width,
    the blocks after that paragraph and the index of its close.
    """
    s = self.style
    t = tokens[i]
    label = (t.meta or {}).get("label", "?")
    j = i + 1
    while j < end and tokens[j].type != "footnote_close":
      j += 1
    # `footnote_anchor` is the back-reference marker, nothing to draw.
    body = [tk for tk in tokens[i+1:j] if tk.type != "footnote_anchor"]
    # The first paragraph shares its line with the `[n]` label.
    # Any further blocks (more paragraphs, lists, code) are rendered recursively below it.
    first_inline: Token|None = None
    rest: list[Token] = body
    if (len(body) >= 3 and body[0].type == "paragraph_open"
        and body[1].type == "inline" and body[2].type == "paragraph_close"):
      first_inline = body[1]
      rest = body[3:]
    base = RichSegment(
      text="", family=s.font_body, mode=s.body_mode,
      size=size_pt, color=s.muted_color, hyphenate=s.hyphenate,
      bind_single_letters=s.bind_single_letters,
    )
    prefix = RichSegment(
      text=f"[{label}] ", family=s.font_body, mode=s.bold_mode,
      size=size_pt, color=s.body_color,
    )
    segs: list[RichSegment] = [prefix]
    if first_inline is not None:
      segs.extend(self.segments(first_inline, base))
    width = self.pdf.content_width - self._indent_mm
    return label, RichText(segs, width, self._para_align(), s.line_height), rest, j

  def _render_footnote_rest(self, tokens:list[Token], size_pt:float):
    """
    Render a footnote's continuation blocks, indented under its label.

    Goes through the normal block dispatcher, so lists, code blocks and nested markup keep working.
    Body size and color are dropped to the bibliography scale for the duration,
    so the continuation matches the first line.
    A `finally` restores them,
    so an exception mid-footnote cannot leak the smaller size into the rest of the document.
    """
    s = self.style
    old_indent = self._indent_mm
    old_size, old_color = s.body_size, s.body_color
    self._indent_mm = old_indent + s.list_indent
    s.body_size, s.body_color = size_pt, s.muted_color
    self.pdf.cursor(self._indent_mm, self.pdf.y)
    try:
      self._render_tokens(tokens)
    finally:
      s.body_size, s.body_color = old_size, old_color
      self._indent_mm = old_indent
      self.pdf.cursor(self._indent_mm, self.pdf.y)

  def _render_deflist(self, tokens:list[Token], start:int) -> int:
    """Render a definition list (`Term\\n: def`), its terms in bold and definitions indented."""
    s = self.style
    end = self._find_close(tokens, start, "dl_open", "dl_close")
    i = start + 1
    while i < end:
      t = tokens[i]
      if t.type == "dt_open":
        j = i + 1
        inline_token: Token|None = None
        while j < end and tokens[j].type != "dt_close":
          if tokens[j].type == "inline": inline_token = tokens[j]
          j += 1
        if inline_token is not None:
          base = RichSegment(
            text="", family=s.font_body, mode=s.bold_mode,
            size=s.body_size, color=s.body_color,
          )
          segs = self.segments(inline_token, base)
          x = self._indent_mm
          width = self.pdf.content_width - x
          term = RichText(segs, width, line_gap=s.line_height)
          self.pdf.keep(measure_rich(self.pdf, term)) # drawn at once, so kept whole
          y = self.pdf.y
          h = render_rich(self.pdf, term, x, y)
          self.pdf.cursor(x, y + h + s.list_gap)
        i = j + 1
      elif t.type == "dd_open":
        j = i + 1
        depth_dd = 1
        while j < end and depth_dd > 0:
          if tokens[j].type == "dd_open": depth_dd += 1
          elif tokens[j].type == "dd_close": depth_dd -= 1
          if depth_dd == 0: break
          j += 1
        old_indent = self._indent_mm
        self._indent_mm = old_indent + s.list_indent
        self.pdf.cursor(self._indent_mm, self.pdf.y)
        self._render_tokens(tokens[i+1:j])
        self._indent_mm = old_indent
        self.pdf.cursor(self._indent_mm, self.pdf.y)
        i = j + 1
      else:
        i += 1
    self.pdf.enter(s.para_gap)
    return end + 1
