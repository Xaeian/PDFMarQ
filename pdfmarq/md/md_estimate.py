# pdfmarq/md/md_estimate.py

"""
Block height estimation for heading keep-with-next lookahead.

`_estimate_next_block` returns an approximate minimum height (mm) for the block after a heading,
so `_render_heading` can reserve enough space to keep them on the same page.
"""

from markdown_it.token import Token
from ..constants import MM_TO_PT
from ..inline import RichText, measure_rich
from .md_images import parse_image_dsl

#------------------------------------------------------------------------------------ EstimateMixin

class EstimateMixin:
  """
  Block height estimation used by the heading-lookahead page-break logic
  to avoid widowed headings. Mixed into `MarkdownRenderer`.
  """
  def _estimate_next_block(self, tokens:list[Token], start:int) -> float:
    """Least height in mm the next block needs, for the heading before it."""
    if start >= len(tokens): return 0
    s = self.style
    body_line_mm = s.line_mm(s.body_size)
    t = tokens[start]
    ttype = t.type
    if ttype == "paragraph_open":
      # Measure actual wrapped height so long paragraphs don't under-reserve.
      if start + 1 < len(tokens) and tokens[start+1].type == "inline":
        inline = tokens[start+1]
        try:
          segs = self.segments(inline, self._body_base())
          width = self.pdf.content_width - self._indent_mm
          page_avail = self.pdf.content_height
          text = RichText(segs, width, self._para_align(), s.line_height, self._first_indent())
          h = measure_rich(self.pdf, text)
          # Capped: a paragraph that splits anyway must not force a heading break.
          return max(min(h, page_avail * 0.9), body_line_mm * 2)
        except Exception:
          pass
      return body_line_mm * 2
    if ttype in ("bullet_list_open", "ordered_list_open"):
      close_type = "bullet_list_close" if "bullet" in ttype else "ordered_list_close"
      end = self._find_close(tokens, start, ttype, close_type)
      list_h = self._estimate_list_height(tokens, start, end)
      page_avail = self.pdf.content_height
      # Giant lists split anyway, so they must not force a heading break.
      if list_h <= page_avail * 0.9: return list_h
      return body_line_mm * 3
    if ttype == "table_open":
      end = self._find_close(tokens, start, "table_open", "table_close")
      n_rows = sum(1 for j in range(start, end) if tokens[j].type == "tr_open")
      # A table begins only with its header and first rows in the frame, tall rows too:
      # short of that room it moves on and would leave its heading behind.
      # docmarq has no twin of this: Word keeps a heading with the table under it by itself
      lead = min(self._table_lead(tokens, start), self.pdf.content_height * 0.9)
      return max(min(n_rows, 5) * 8, lead)
    if ttype in ("fence", "code_block"):
      parts = (t.info or "").strip().split(maxsplit=1)
      lang = parts[0] if parts else ""
      info_rest = parts[1] if len(parts) > 1 else ""
      if lang == "mermaid":
        if info_rest: # DSL `h` / `max_h` override, else `image_max_h`
          dsl = parse_image_dsl(info_rest)
          if dsl.is_dsl:
            if dsl.exact_h_mm is not None: return dsl.exact_h_mm
            if dsl.max_h_mm is not None: return dsl.max_h_mm
        return s.image_max_h
      lines = (t.content or "").count("\n") + 1
      pad = s.code_block_pad * 2
      return min(lines, 6) * s.line_mm(s.code_block_size) + pad
    if ttype == "math_block": return s.body_size * 2 / MM_TO_PT
    if ttype == "blockquote_open":
      end = self._find_close(tokens, start, "blockquote_open", "blockquote_close")
      n_inline = sum(
        1 for j in range(start, end + 1) if tokens[j].type == "inline"
      )
      return max(body_line_mm * (n_inline + 1) * 1.1, body_line_mm * 3) # +1 for callout title
    if ttype == "dl_open": return body_line_mm * 2
    if ttype == "hr": return 3
    return body_line_mm * 2

  def _estimate_list_height(self, tokens:list[Token], start:int, end:int) -> float:
    """
    Sum estimated height of each list item for heading-lookahead break planning.
    First paragraph per item is measured via `measure_rich`;
    nested blocks fall back to a 2-line approximation.
    """
    s = self.style
    body_line_mm = s.line_mm(s.body_size)
    width = self.pdf.content_width - self._indent_mm - s.list_indent
    base = self._body_base()
    total = 0.0
    j = start + 1
    while j < end:
      if tokens[j].type == "list_item_open":
        item_h = body_line_mm # the first inline drives the estimate, one line without it
        for k in range(j + 1, min(j + 6, end)):
          if tokens[k].type == "inline":
            try:
              segs = self.segments(tokens[k], base)
              h = measure_rich(self.pdf, RichText(segs, width, self._para_align(), s.line_height))
              item_h = max(h, body_line_mm)
            except Exception:
              pass
            break
          if tokens[k].type == "list_item_close": break
        total += item_h + s.list_gap
      j += 1
    return total + s.para_gap
