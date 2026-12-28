# pdfmarq/md/md_table.py

"""
Markdown table rendering with HTML-style auto-layout column widths.

Column widths come from `measure_extent`: the widest word and the unwrapped width.
Content that fits gets natural widths.
Content that doesn't gets each column between `col_min` and `col_max`.
Minimums wider than the page cap the widest columns, so short cells stay whole.

A table longer than a page splits, repeating the header on each continuation page.
The header needs at least 2 body rows beside it, or it moves to a new page first,
and a heading above the table keeps that much room under it, so the two move together.
"""
import warnings
from typing import NamedTuple
from markdown_it.token import Token
from ..inline import RichSegment, RichText, render_rich, measure_rich, measure_extent
from ..constants import Align, MM_TO_PT
from ..utils import smaller_size
from ..warn import caller_level
from .md_images import (
  load_image_info, size_cell, cell_intrinsic_w_mm, ImageInfo,
)

_DOUBLE_RULE_GAP = 0.5 # mm between the two lines of a double rule
_SQUEEZE_SLACK_MM = 0.5 # a table this much narrower than its longest words still holds them
_MIN_ROWS = 2 # body rows the header needs beside it in a frame

class _Laid(NamedTuple):
  """A table set in its frame: cells in their columns, every row measured (mm)."""
  header: list[dict]
  header_h: float
  header_cell_h: list[float]
  body: list[list[dict]]
  body_h: list[float]
  body_cell_h: list[list[float]]
  col_widths: list[float]
  text_width_mm: list[float]
  x_start: float
  total_w: float
  h_pad: float
  v_pad: float
  double: float # a double rule's room outside the rows

  @property
  def lead(self) -> float:
    """Room the table needs to start in a frame: its header with the first rows beside it."""
    return self.header_h + 2 * self.double + sum(self.body_h[:_MIN_ROWS])

#------------------------------------------------------------------------------------------ Helpers

def _fit_columns(
  col_min:list[float], col_max:list[float],
  total:float, grow:list[int],
) -> list[float]:
  """
  HTML-style auto layout: widths that sum to `total`, each column between its min and max.

  Room to spare goes in equal shares to the `grow` columns, or to all when none may grow.
  A squeeze shrinks each column toward its min, in proportion to its `max - min`.
  Minimums wider than `total` go to `_cap_widths`.
  """
  if not col_max: return []
  if sum(col_max) <= total:
    grow = grow or list(range(len(col_max)))
    share = (total - sum(col_max)) / len(grow)
    return [w + share if i in grow else w for i, w in enumerate(col_max)]
  if sum(col_min) >= total: return _cap_widths(col_min, total)
  gaps = [hi - lo for lo, hi in zip(col_min, col_max)]
  scale = (total - sum(col_min)) / sum(gaps)
  return [lo + gap * scale for lo, gap in zip(col_min, gaps)]

def _cap_widths(widths:list[float], total:float) -> list[float]:
  """
  Cut the widest of `widths` down to one shared cap, so they sum to `total`.

  For column minimums that overflow the page.
  Scaling them all would break a short code like `PP-1` as hard as the URL behind the squeeze.
  A cap keeps every narrower column whole: only words too long to fit anyway get broken.
  """
  remaining = total
  left = len(widths)
  for w in sorted(widths):
    cap = remaining / left
    if w >= cap: return [min(x, cap) for x in widths]
    remaining -= w
    left -= 1
  return list(widths)

#------------------------------------------------------------------------------------ Column layout

class _Cell(NamedTuple):
  """
  What one cell asks of its column, in mm of content:
  `low` the narrowest it fits in, `high` the widest it would use.
  An image cell sets `image`, and `aspect`, its height over width, where it is known.
  """
  low: float
  high: float
  image: bool = False
  aspect: float|None = None

def _layout_columns(
  rows:list[list[_Cell]], ncols:int, total:float, pad:float,
  line_h:float, bias:float,
) -> tuple[list[float], list[float]]:
  """
  HTML-style auto layout of the cells of `rows`, `pad` a side: `(col_widths, text_widths)` in mm.

  Text and image contributions are tracked separately per column,
  so an image-only row cannot pin the column max below what the text rows need.
  Spare room goes to text columns only: growing an image column inflates its images.
  A squeeze shrinks image columns too, and their `low` floors them at icon scale.
  `_balance_image_cols` then trades width between a pure image column and a text one,
  `line_h` being a text line's height and `bias` how much smaller than the text an image stays.
  """
  col_min_text = [0.0] * ncols
  col_max_text = [0.0] * ncols
  col_min_img = [0.0] * ncols
  col_max_img = [0.0] * ncols
  has_text = [False] * ncols
  has_image = [False] * ncols
  for cells in rows:
    for i, cell in enumerate(cells[:ncols]):
      if cell.image:
        if cell.low > col_min_img[i]: col_min_img[i] = cell.low
        if cell.high > col_max_img[i]: col_max_img[i] = cell.high
        has_image[i] = True
      else:
        if cell.low > col_min_text[i]: col_min_text[i] = cell.low
        if cell.high > col_max_text[i]: col_max_text[i] = cell.high
        has_text[i] = True
  col_min: list[float] = []
  col_max: list[float] = []
  for i in range(ncols):
    cmin = max(col_min_img[i], col_min_text[i])
    if has_text[i]:
      cmax = max(col_max_text[i], col_min_img[i]) # text width, floored at image min
    else:
      cmax = col_max_img[i]
    col_min.append(cmin)
    col_max.append(cmax)
  col_min = [m + 2 * pad for m in col_min]
  col_max = [m + 2 * pad for m in col_max]
  text_cols = [i for i in range(ncols) if not has_image[i]]
  col_widths = _fit_columns(col_min, col_max, total, text_cols)
  text_widths = [max(1.0, cw - 2 * pad) for cw in col_widths]
  return _balance_image_cols(col_widths, text_widths, rows, has_image, has_text,
    ncols, pad, col_min, line_h, bias)

def _balance_image_cols(
  col_widths:list[float],
  text_width_mm:list[float],
  rows:list[list[_Cell]],
  is_image_col:list[bool],
  has_text:list[bool],
  ncols:int,
  h_pad:float,
  col_min:list[float],
  line_h_mm:float,
  bias:float,
) -> tuple[list[float], list[float]]:
  """
  Reflow widths so a pure-image col's height matches its widest text-col partner.
  A column of both images and text is skipped: its text needs the full width.

  Per image col `i` paired with text col `j`:
    image_h(w_i) = w_text_i × aspect_mean
    text_h(w_j)  ≈ K / w_text_j  (K = total_text_w × line_h)
  Budget constraint: w_i + w_j = const.
  Equating heights yields a quadratic in w_i.
  """
  if not any(is_image_col) or ncols < 2: return col_widths, text_width_mm
  for ic in range(ncols):
    if not is_image_col[ic]: continue
    if has_text[ic]: continue # mixed col: text rows need full width
    aspects = [row[ic].aspect for row in rows
      if ic < len(row) and row[ic].image and row[ic].aspect is not None]
    if not aspects: continue
    aspect = sum(aspects) / len(aspects)
    # Partner: widest non-image col (donor for width redistribution)
    partners = [j for j in range(ncols) if j != ic and not is_image_col[j]]
    if not partners: continue
    tc = max(partners, key=lambda j: col_widths[j])
    # K = text char-area of the widest row (total_text_w × line_h)
    K = 0.0
    for row in rows:
      if tc >= len(row) or row[tc].image: continue
      k = row[tc].high * line_h_mm
      if k > K: K = k
    if K <= 0: continue
    # A `bias` under 1 aims at `image_h = text_h × bias`, a smaller image beside short text,
    # which is `K` inflated by `1/bias²`.
    K = K / (bias ** 2)
    budget = col_widths[ic] + col_widths[tc]
    pad2 = 2 * h_pad
    # Work in text widths directly: budget_text = (w_i + w_j) − 4·h_pad
    budget_text = budget - 2 * pad2
    if budget_text <= 0: continue
    # Solves `aspect·w_i² − aspect·budget_text·w_i + K = 0`
    a = aspect
    b = -aspect * budget_text
    c = K
    disc = b*b - 4*a*c
    if disc < 0:
      # Text dominates, so the image takes its minimum width.
      w_i_text = max(col_min[ic] - pad2, 1.0)
    else:
      w_i_text = (-b - disc**0.5) / (2 * a) # smaller root keeps image narrower
    img_min_text = col_min[ic] - pad2
    img_max_text = col_widths[ic] - pad2 # don't exceed linear-solver result
    img_max_text = max(img_max_text, budget_text * 0.45) # allow growth for heavy text
    w_i_text = max(img_min_text, min(w_i_text, img_max_text))
    w_j_text = budget_text - w_i_text
    partner_min_text = col_min[tc] - pad2 # partner must not shrink below its min
    if w_j_text < partner_min_text:
      w_j_text = partner_min_text
      w_i_text = budget_text - w_j_text
    col_widths[ic] = w_i_text + pad2
    col_widths[tc] = w_j_text + pad2
    text_width_mm[ic] = max(1.0, w_i_text)
    text_width_mm[tc] = max(1.0, w_j_text)
  return col_widths, text_width_mm

#--------------------------------------------------------------------------------------- TableMixin
class TableMixin:
  """
  Markdown table rendering with HTML-like auto-layout and inline image
  support. Mixed into `MarkdownRenderer`.
  """
  def _extract_cell_image(self, inline_token:Token|None) -> ImageInfo|None:
    """
    Return `ImageInfo` when the cell contains exactly one local image.
    Mixed content, multiple images, or remote URLs return `None` and fall
    through to `render_rich` as inline icon-sized images.
    """
    if inline_token is None: return None
    children = inline_token.children or []
    nontrivial = [c for c in children if c.type not in ("softbreak", "hardbreak")]
    if len(nontrivial) != 1 or nontrivial[0].type != "image": return None
    img = nontrivial[0]
    img_attrs = img.attrs if isinstance(img.attrs, dict) else dict(img.attrs or [])
    src = img_attrs.get("src", "")
    if not src or src.startswith(("http://", "https://")): return None
    src = self.resolve_path(src)
    return load_image_info(
      src, attrs=img_attrs, alt=img.content or "",
      default_dpi=self.style.image_dpi,
    )

  def _render_table(self, tokens:list[Token], start:int) -> int:
    header_cells, body_rows, aligns, end = self._table_cells(tokens, start)
    self._reset_stroke()
    self._draw_md_table(header_cells, body_rows, aligns)
    self._reset_stroke()
    self.pdf.enter(self.style.para_gap)
    return end + 1

  def _table_lead(self, tokens:list[Token], start:int) -> float:
    """Room (mm) the table at `start` needs to begin in a frame: its header and first rows."""
    with warnings.catch_warnings():
      warnings.simplefilter("ignore") # the table warns once, when it is drawn
      return self._lay_table(*self._table_cells(tokens, start)[:3]).lead

  def _table_cells(
    self, tokens:list[Token], start:int,
  ) -> tuple[list[Token|None], list[list[Token|None]], list[str], int]:
    """The header's cells, the body's rows, the alignment of the columns, the closing index."""
    end = self._find_close(tokens, start, "table_open", "table_close")
    header_cells: list[Token|None] = []
    body_rows: list[list[Token|None]] = []
    aligns: list[str] = []
    in_header = False
    current_row: list[Token|None] = []
    j = start + 1
    while j < end:
      t = tokens[j]
      if t.type == "thead_open": in_header = True
      elif t.type == "thead_close": in_header = False
      elif t.type == "tr_open": current_row = []
      elif t.type == "tr_close":
        if in_header: header_cells = current_row
        else: body_rows.append(current_row)
      elif t.type in ("th_open", "td_open"):
        if t.type == "th_open":
          style_attr = self._get_attr(t, "style") or ""
          if "center" in style_attr: aligns.append(Align.CENTER)
          elif "right" in style_attr: aligns.append(Align.RIGHT)
          else: aligns.append(Align.LEFT)
        close_type = "th_close" if t.type == "th_open" else "td_close"
        k = j + 1
        cell_inline: Token|None = None
        while k < end and tokens[k].type != close_type:
          if tokens[k].type == "inline": cell_inline = tokens[k]
          k += 1
        current_row.append(cell_inline)
        j = k
      j += 1
    if not aligns:
      ncols = len(header_cells) if header_cells else (
        len(body_rows[0]) if body_rows else 1)
      aligns = [Align.LEFT] * ncols
    # Markdown requires a separator row, so a single-row table is semantically
    # a labeled-row layout, not a real header. Demote to body.
    if header_cells and not body_rows:
      body_rows = [header_cells]
      header_cells = []
    return header_cells, body_rows, aligns, end

  #----------------------------------------------------------------------------------------- Layout

  def _draw_md_table(
    self,
    header:list[Token|None],
    body:list[list[Token|None]],
    aligns:list[str],
  ):
    """
    Draw a markdown table, splitting across pages when needed.
    Header is repeated at the top of each continuation page.
    """
    pdf = self.pdf
    (header_data, header_h, header_cell_h, body_data, body_heights, body_cell_heights,
      col_widths, text_width_mm, x_start, total_w, h_pad, v_pad, double) = self._lay_table(
      header, body, aligns)
    row_idx = 0
    total_body = len(body_data)
    tried_new_page = False # prevents infinite loop when a row exceeds page height

    while row_idx < total_body:
      avail = pdf.content_height - pdf.y

      # How many rows fit on this page?
      needed = header_h + 2 * double
      fit_count = 0
      for i in range(row_idx, total_body):
        needed += body_heights[i]
        if needed > avail: break
        fit_count += 1

      if fit_count >= total_body - row_idx:
        # All remaining rows fit, as the last chunk
        pass
      elif fit_count < _MIN_ROWS and not tried_new_page:
        # Can't fit minimum rows: on to a frame that holds the header with them, past short columns
        pdf.keep(header_h + 2 * double + sum(body_heights[row_idx:row_idx + _MIN_ROWS]))
        tried_new_page = True
        continue
      # Past a fresh page already tried, what fits is drawn

      # Always emit at least 1 row;
      # rows taller than content_height must not loop.
      chunk_count = max(fit_count, 1)
      chunk_count = min(chunk_count, total_body - row_idx)

      chunk_body_data = body_data[row_idx:row_idx + chunk_count]
      chunk_body_heights = body_heights[row_idx:row_idx + chunk_count]
      chunk_body_cell_h = body_cell_heights[row_idx:row_idx + chunk_count]

      self._draw_table_chunk(
        header_data, header_h, header_cell_h,
        chunk_body_data, chunk_body_heights, chunk_body_cell_h,
        aligns, col_widths, text_width_mm,
        x_start, total_w, h_pad, v_pad,
        row_offset=row_idx, # for correct zebra striping
      )

      row_idx += chunk_count
      tried_new_page = False

      if row_idx < total_body: # page break between chunks, not after last
        pdf.next_frame()

    if total_body == 0 and header_data: # header-only table
      self.pdf.keep(header_h + 2 * double)
      self._draw_table_chunk(
        header_data, header_h, header_cell_h,
        [], [], [],
        aligns, col_widths, text_width_mm,
        x_start, total_w, h_pad, v_pad,
        row_offset=0,
      )

  def _lay_table(
    self,
    header:list[Token|None],
    body:list[list[Token|None]],
    aligns:list[str],
  ) -> "_Laid":
    """The table set in the current frame: its cells in their columns and every row measured."""
    s = self.style
    pdf = self.pdf
    x_start = self._indent_mm
    total_w = pdf.content_width - x_start
    ncols = len(header) if header else (len(body[0]) if body else 1)
    h_pad = s.table_h_pad
    v_pad = s.table_pad
    # One typographic ladder step below body keeps table text lighter than prose
    cell_size = s.table_size if s.table_size is not None else smaller_size(s.body_size)
    face = s.font_table or s.font_body

    # Text sits between the pads, its capitals in the middle and descenders hanging below,
    # as `PDF.table` sets it: centring descenders with the capitals lifts a cell of digits
    def drop_mm(mode:str) -> float:
      _, below = pdf.metrics.letter_span(face, mode, cell_size)
      return below / MM_TO_PT / 2

    def cell_data(inline_token:Token|None, bold:bool) -> dict:
      """
      Convert one cell to a render-ready dict.
      Single-image cells get block-style sizing;
      everything else is `text` with its `RichSegment`s and the `drop` (mm) its lines move down by,
      and gets its `RichText` once the widths of the columns are known.
      """
      img = self._extract_cell_image(inline_token)
      if img is not None: return {"type": "image", "info": img}
      mode = s.bold_mode if bold else s.body_mode
      fallback = [RichSegment(
        text=" ", family=face, mode=mode,
        size=cell_size, color=s.body_color,
      )]
      if inline_token is None: return {"type": "text", "segs": fallback, "drop": drop_mm(mode)}
      base = RichSegment(
        text="", family=face, mode=mode,
        size=cell_size, color=s.body_color, bind_single_letters=s.bind_single_letters,
      )
      segs = self.segments(inline_token, base) or fallback
      # Coerce body_size segments to cell_size;
      # inline defaults inherit body_size.
      for seg in segs:
        if seg.math_drawing is None and seg.size == s.body_size:
          seg.size = cell_size
      return {"type": "text", "segs": segs, "drop": drop_mm(mode)}

    # Convert all cells once;
    # dicts are reused across page chunks.
    header_data: list[dict] = []
    if header:
      header_data = [cell_data(c, bold=True) for c in header]
    body_data: list[list[dict]] = [
      [cell_data(c, bold=False) for c in row] for row in body
    ]

    # Widths calculated once from all rows;
    # held constant across page chunks.
    col_widths, text_width_mm = self._compute_col_widths(
      header_data, body_data, ncols, total_w, h_pad)
    # Each text cell set once in its column, so it is measured as it is drawn
    for cells in [header_data, *body_data]:
      for idx, cd in enumerate(cells):
        if cd["type"] == "text":
          cd["text"] = RichText(cd["segs"], text_width_mm[idx], aligns[idx], s.line_height)

    min_row_h = s.line_mm(cell_size) + v_pad * 2
    inline_cap_mm = s.inline_image_max_h

    def cell_height(cd:dict, text_w_mm:float) -> float:
      """Height (mm) of a single cell's content at given column text-width."""
      if cd["type"] == "image":
        _, h = size_cell(
          cd["info"], text_w_mm, s.image_max_h, inline_cap_mm,
          cell_image_max_w_mm=s.cell_image_max_w,
          cell_image_scale=s.cell_image_scale,
        )
        return h
      return measure_rich(pdf, cd["text"])

    def row_height(cells:list[dict]) -> tuple[float, list[float]]:
      per_cell: list[float] = []
      max_h = 0.0
      for idx, cd in enumerate(cells):
        h = cell_height(cd, text_width_mm[idx])
        per_cell.append(h)
        if h > max_h: max_h = h
      return max(max_h + v_pad * 2, min_row_h), per_cell

    header_h = 0.0
    header_cell_h: list[float] = []
    if header_data:
      header_h, header_cell_h = row_height(header_data)

    body_heights: list[float] = []
    body_cell_heights: list[list[float]] = []
    for row in body_data:
      rh, pch = row_height(row)
      body_heights.append(rh)
      body_cell_heights.append(pch)

    double = _DOUBLE_RULE_GAP if s.table_double else 0 # a double rule's room outside the rows
    return _Laid(header_data, header_h, header_cell_h, body_data, body_heights,
      body_cell_heights, col_widths, text_width_mm, x_start, total_w, h_pad, v_pad, double)

  #---------------------------------------------------------------------------------- Column widths

  def _compute_col_widths(
    self,
    header_data:list[dict],
    body_data:list[list[dict]],
    ncols:int,
    total_w:float,
    h_pad:float,
  ) -> tuple[list[float], list[float]]:
    """HTML-style auto layout by `_layout_columns`. Returns `(col_widths, text_width_mm)`."""
    s = self.style
    def ask(cd:dict) -> _Cell:
      """What one cell asks of its column: the extent of its text, or the range of its image."""
      if cd["type"] != "image": return _Cell(*measure_extent(self.pdf, cd["segs"]))
      info = cd["info"]
      low, high = cell_intrinsic_w_mm(info, s.inline_image_max_h, s.cell_image_max_w,
        cell_image_scale=s.cell_image_scale)
      return _Cell(low, high, True, info.nat_h_mm / info.nat_w_mm if info.nat_w_mm > 0 else None)
    every = ([header_data] if header_data else []) + body_data
    rows = [[ask(cd) for cd in cells] for cells in every]
    cell_size = s.table_size if s.table_size is not None else smaller_size(s.body_size)
    line_h = s.line_mm(cell_size)
    words = sum(max((r[i].low for r in rows if i < len(r) and not r[i].image), default=0)
      + 2 * h_pad for i in range(ncols))
    # One text whether measured off the page or drawn, so it reads once
    if words > total_w + _SQUEEZE_SLACK_MM:
      self._squeezed = True
      warnings.warn(f"a table {words:.0f}mm wide at its longest words gets {total_w:.0f}mm, "
        "so words break inside its cells; "
        "in columns `<!-- group wide -->` sets it across the page",
        RuntimeWarning, stacklevel=caller_level())
    return _layout_columns(rows, ncols, total_w, h_pad, line_h, s.cell_image_balance_bias)

  #--------------------------------------------------------------------------------- Chunk renderer

  def _draw_table_chunk(
    self,
    header_data:list[dict],
    header_h:float,
    header_cell_h:list[float],
    body_data:list[list[dict]],
    body_heights:list[float],
    body_cell_heights:list[list[float]],
    aligns:list[str],
    col_widths:list[float],
    text_width_mm:list[float],
    x_start:float,
    total_w:float,
    h_pad:float,
    v_pad:float,
    row_offset:int = 0,
  ):
    """
    Render one chunk of a table: header + a subset of body rows.
    `row_offset` is the global row index of the first body row in this chunk,
    used for correct zebra stripe continuity across pages.
    """
    s = self.style
    pdf = self.pdf
    double = _DOUBLE_RULE_GAP if s.table_double else 0
    y = pdf.y + double # the rows start under the outer line of a double rule
    chunk_body_h = sum(body_heights)
    chunk_h = header_h + chunk_body_h

    if header_data and s.table_header_bg is not None: # header background
      pdf.cursor(x_start, y)
      pdf.color(*s.table_header_bg[:3])
      pdf.rect(total_w, header_h)

    if s.table_zebra: # zebra stripes, `row_offset` continuing them across chunks
      y_zebra = y + header_h
      for idx, rh in enumerate(body_heights):
        global_idx = row_offset + idx
        if global_idx % 2 == 1:
          pdf.cursor(x_start, y_zebra)
          pdf.color(*s.table_zebra_bg[:3])
          pdf.rect(total_w, rh)
        y_zebra += rh
    pdf.color_black()

    pdf.stroke_color(*s.table_border[:3])
    def rule(y_rule:float, thick:float, outward:float=0):
      """A rule across the table at `y_rule`, with its double `outward` mm away from the cells."""
      pdf.cursor(x_start, y_rule)
      pdf.line(total_w, 0, thick)
      if outward:
        pdf.cursor(x_start, y_rule + outward)
        pdf.line(total_w, 0, thick)
    rule(y, s.table_border_thick, -double)
    if header_data: # the bottom rule too, of a table with no body
      rule(y + header_h, s.table_header_thick, 0 if body_heights else double)
    y_running = y + header_h
    for idx, rh in enumerate(body_heights):
      y_running += rh
      if idx == len(body_heights) - 1: rule(y_running, s.table_border_thick, double)
      elif s.table_rules != "head": rule(y_running, s.table_border_thick)

    if s.table_rules == "grid": # vertical lines, out to the outer line of a double rule
      x_cursor = x_start
      pdf.cursor(x_cursor, y - double)
      pdf.line(0, chunk_h + 2 * double, s.table_border_thick)
      for w in col_widths:
        x_cursor += w
        pdf.cursor(x_cursor, y - double)
        pdf.line(0, chunk_h + 2 * double, s.table_border_thick)
    self._reset_stroke()

    if header_data: # header content
      x_cell = x_start
      for idx, cd in enumerate(header_data):
        cw = col_widths[idx]
        align = aligns[idx]
        cell_h = header_cell_h[idx]
        self._draw_cell(
          cd, x_cell, y, cw, header_h, text_width_mm[idx], cell_h, align, h_pad,
        )
        x_cell += cw

    y_row = y + header_h
    for ri, row in enumerate(body_data):
      x_cell = x_start
      row_h = body_heights[ri]
      for idx, cd in enumerate(row):
        cw = col_widths[idx]
        align = aligns[idx]
        cell_h = body_cell_heights[ri][idx]
        self._draw_cell(
          cd, x_cell, y_row, cw, row_h, text_width_mm[idx], cell_h, align, h_pad,
        )
        x_cell += cw
      y_row += row_h

    pdf.cursor(x_start, y + chunk_h + double)

  def _draw_cell(
    self, cd:dict, x_cell:float, y_cell:float, cw:float, row_h:float,
    text_w_mm:float, cell_h:float, align:str, h_pad:float,
  ):
    """
    Render one cell. Dispatches on `cd['type']`: text via render_rich,
    image via pdf.image()/pdf.svg() with column alignment respected.
    """
    s = self.style
    pdf = self.pdf
    if cd["type"] == "image":
      info = cd["info"]
      img_w, img_h = size_cell(
        info, text_w_mm, s.image_max_h, s.inline_image_max_h,
        cell_image_max_w_mm=s.cell_image_max_w,
        cell_image_scale=s.cell_image_scale,
      )
      # Honour column alignment (matches GitHub / VSCode preview behaviour)
      if align == Align.RIGHT:
        x_img = x_cell + cw - img_w - h_pad
      elif align == Align.CENTER:
        x_img = x_cell + (cw - img_w) / 2
      else:
        x_img = x_cell + h_pad
      y_img = y_cell + (row_h - img_h) / 2
      pdf.cursor(x_img, y_img)
      if info.is_svg:
        pdf.svg(info.src, img_w, img_h)
      else:
        pdf.image(info.src, img_w, img_h)
      return
    v_offset = (row_h - cell_h) / 2 + cd["drop"]
    render_rich(pdf, cd["text"], x_cell + h_pad, y_cell + v_offset)