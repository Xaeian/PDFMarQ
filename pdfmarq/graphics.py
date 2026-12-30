# pdfmarq/graphics.py

"""Shapes, images and SVG."""
import os
from contextlib import contextmanager, suppress
from PIL import Image as PILImage
from reportlab.lib.utils import ImageReader
from svglib.svglib import svg2rlg, load_svg_file, SvgRenderer
from reportlab.graphics import renderPDF
from . import svgmarkers

#------------------------------------------------------------------------------------------- Shapes

@contextmanager
def _dashed(canvas, dash:tuple|None):
  """Strokes inside the block dashed `(on, off)` pt, or solid for `None`, and solid after it."""
  if dash: canvas.setDash(dash[0], dash[1])
  else: canvas.setDash()
  try:
    yield
  finally:
    if dash: canvas.setDash()

def draw_line(
  canvas,
  x1:float, y1:float,
  x2:float, y2:float,
  width:float = 1,
  dash:tuple|None = None,
):
  """Draw line on canvas (coordinates in pt)."""
  canvas.setLineWidth(width)
  with _dashed(canvas, dash):
    canvas.line(x1, y1, x2, y2)

def draw_rect(
  canvas,
  x:float, y:float,
  width:float, height:float,
  stroke_width:float = 0,
  dash:tuple|None = None,
  fill:bool = True,
):
  """Draw rectangle on canvas (coordinates in pt)."""
  canvas.setLineWidth(stroke_width)
  with _dashed(canvas, dash if stroke_width > 0 else None):
    canvas.rect(x, y, width, height, stroke=1 if stroke_width else 0, fill=1 if fill else 0)

def draw_round_rect(
  canvas,
  x:float, y:float,
  width:float, height:float,
  radius:float,
  stroke_width:float = 0,
  dash:tuple|None = None,
  fill:bool = True,
):
  """Draw rectangle with rounded corners (coordinates in pt)."""
  canvas.setLineWidth(stroke_width)
  with _dashed(canvas, dash if stroke_width > 0 else None):
    canvas.roundRect(x, y, width, height, radius,
      stroke=1 if stroke_width else 0, fill=1 if fill else 0)

def draw_circle(
  canvas,
  x:float, y:float,
  radius:float,
  stroke_width:float = 0,
  fill:bool = True,
):
  """Draw circle on canvas (x, y = center, coordinates in pt)."""
  canvas.setLineWidth(stroke_width)
  canvas.setDash()
  canvas.circle(x, y, radius, stroke=1 if stroke_width else 0, fill=1 if fill else 0)

def draw_path(
  canvas,
  points:list[tuple[float, float]],
  close:bool = False,
  stroke_width:float = 1,
  fill:bool = False,
):
  """Draw path through points (coordinates in pt)."""
  if len(points) < 2: return
  canvas.setLineWidth(stroke_width)
  canvas.setDash()
  p = canvas.beginPath()
  p.moveTo(points[0][0], points[0][1])
  for pt in points[1:]:
    p.lineTo(pt[0], pt[1])
  if close:
    p.close()
  canvas.drawPath(p, stroke=1 if stroke_width else 0, fill=1 if fill else 0)

#------------------------------------------------------------------------------------------- Images

# The matrix turning the unit square of a photo upright, by what `exif_turn` says of it
_UPRIGHT = {
  2: (-1, 0, 0, 1, 1, 0),
  3: (-1, 0, 0, -1, 1, 1),
  4: (1, 0, 0, -1, 0, 1),
  5: (0, -1, -1, 0, 1, 1),
  6: (0, -1, 1, 0, 0, 1),
  7: (0, 1, 1, 0, 0, 0),
  8: (0, 1, -1, 0, 1, 0),
}

def exif_turn(im) -> int:
  """
  How EXIF says to turn the picture `im`, just opened, to see it upright:
  `1` for not at all, `2` to `8` as in its table, the sides swapping from `5` on.
  """
  try:
    turn = im.getexif().get(0x0112) if "exif" in im.info else 1 # a TIFF Pillow turns itself
  except Exception: return 1 # EXIF that does not read turns nothing
  return turn if turn in range(2, 9) else 1

def seen_size(im) -> tuple[int, int]:
  """Pixels across and down of the picture `im`, just opened, once a photo is turned upright."""
  return im.size if exif_turn(im) < 5 else im.size[::-1]

def as_seen(
  path:str|ImageReader,
  x:float, y:float,
  width:float, height:float,
) -> tuple:
  """
  `(picture, matrix)` to draw the raster at `path` as it is seen,
  in a box of `width` × `height` with its corner at `x`, `y`.
  The picture is `path`, or a Pillow image for 16 bits of gray, which reportlab clips to white.
  The matrix turns the unit square of a photo upright, `None` where it stands so already.
  """
  picture, turn = path, 1
  # A file that does not open fails where it is drawn
  with suppress(Exception), PILImage.open(path) as im:
    turn = exif_turn(im)
    if im.mode.startswith("I"): picture = im.convert("I").point(lambda v: v / 256).convert("L")
  if turn == 1: return picture, None
  a, b, c, d, e, f = _UPRIGHT[turn]
  return picture, (a * width, b * height, c * width, d * height, x + e * width, y + f * height)

def draw_image(
  canvas,
  path:str|ImageReader,
  x:float, y:float,
  width:float, height:float,
):
  """Draw image on canvas (coordinates in pt), a photo upright as the camera was held."""
  picture, matrix = as_seen(path, x, y, width, height)
  if picture is not path: picture = ImageReader(picture)
  if matrix is None:
    canvas.drawImage(picture, x, y, width=width, height=height, mask="auto")
    return
  canvas.saveState()
  canvas.transform(*matrix)
  canvas.drawImage(picture, 0, 0, width=1, height=1, mask="auto")
  canvas.restoreState()

def image_aspect(path:str|os.PathLike) -> float:
  """Width over height of an SVG or raster image as it is drawn, `1.0` when it cannot be read."""
  path = os.fspath(path)
  try:
    if path.lower().endswith((".svg", ".svgz")):
      drawing = load_svg(path)
      if drawing is None: return 1.0
      width, height = _svg_size(drawing, (1.0, 1.0))
    else:
      with PILImage.open(path) as im: width, height = seen_size(im)
  except Exception:
    return 1.0
  return width / height if height else 1.0

def load_svg(path:str|os.PathLike):
  """
  svglib `Drawing` of the SVG file at `path`, arrowheads included, or `None`.

  svglib drops `<marker>` without a word, so markers are expanded into plain shapes first.
  A `Path` becomes a `str`: svglib resolves a relative `<image>` only against a `str`.
  `.svgz` goes to `svg2rlg` as it is, its markers still dropped.
  """
  if isinstance(path, os.PathLike): path = os.fspath(path)
  if isinstance(path, str) and path.lower().endswith(".svgz"): return svg2rlg(path)
  root = load_svg_file(path)
  if root is None: return None
  svgmarkers.expand(root)
  return SvgRenderer(path).render(root)

def _svg_size(drawing, fallback:tuple[float, float]) -> tuple[float, float]:
  """
  Natural `(width, height)` of an SVG `Drawing` in pt.
  A side it does not declare comes from its bounds, or from `fallback` when it has none.
  """
  width, height = float(drawing.width or 0), float(drawing.height or 0)
  if width > 0 and height > 0: return width, height
  try:
    x0, y0, x1, y1 = drawing.getBounds()
    bounds = (max(x1 - x0, 1.0), max(y1 - y0, 1.0))
  except Exception:
    bounds = fallback
  return (width if width > 0 else bounds[0]), (height if height > 0 else bounds[1])

def draw_svg(
  canvas,
  path:str,
  x:float, y:float,
  width:float, height:float,
):
  """
  Draw SVG on canvas (coordinates in pt).
  Uses canvas-level transform (`saveState`/`translate`/`scale`/`restoreState`)
  so target size is deterministic on every platform/svglib version.
  Internal `Drawing` attributes like `transform` and `scale` are inconsistent across versions,
  especially on Python 3.13 + Windows.
  Falls back to the union bounding box when intrinsic dims are missing.
  """
  drawing = load_svg(path)
  if drawing is None: raise ValueError(f"Could not load SVG: {path}")
  nat_w, nat_h = _svg_size(drawing, (width, height))
  s = min(width / nat_w, height / nat_h)
  canvas.saveState()
  canvas.translate(x, y)
  canvas.scale(s, s)
  renderPDF.draw(drawing, canvas, 0, 0)
  canvas.restoreState()

