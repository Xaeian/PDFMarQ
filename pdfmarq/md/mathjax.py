# pdfmarq/md/mathjax.py

"""
Math rendering through MathJax: TeX → SVG → reportlab vector `Drawing`.

All of the LaTeX math MathJax supports, which is far more than matplotlib's mathtext:
`\\underbrace` with its label, `\\substack`, `\\begin{cases}`, stretchable delimiters.
Formulas read the way a LaTeX document reads and stay vector all the way into the PDF.

The SVG passes through `svgflat` first.
MathJax assembles a stretchy brace inside nested `<svg>` viewports,
svglib does not reproduce that coordinate system,
and the brace arrives in pieces scattered over its label.
Flattening the geometry to absolute coordinates removes the question.

Needs Node and global npm packages, as the mermaid backend does:
MathJax itself and one package per typeface.

  npm install -g mathjax @mathjax/mathjax-newcm-font

`available()` says whether that is in place and `installed_fonts()` which typefaces it can offer;
`md.math` falls back to matplotlib when it is not.
"""

__extras__ = ("mathjax", [])

import functools, hashlib, io, json, os, re, shutil, subprocess
from pathlib import Path
from svglib.svglib import svg2rlg
from ..warn import warn_once
from .cache import cache_file, keep
from .svgflat import flatten

#-------------------------------------------------------------------------------------------- Cache

_WRONG: dict = {} # formula → what MathJax finds wrong with it, for this process
_DRIVER = Path(__file__).with_name("tex2svg.mjs")
_TIMEOUT_S = 180

# MathJax lays out in thousandths of an em, with y=0 on the text baseline.
_UNITS_PER_EM = 1000.0

# New Computer Modern has a smaller x-height than a sans text face,
# 0.453em against 0.516em of IBM Plex Sans,
# so a formula set at the body's nominal size reads a step too small beside it.
# Matching x-heights make the two look like one typeface decision.
OPTICAL_SCALE = 0.516 / 0.453

# Font packages MathJax ships, best symbol coverage first, the order a picker offers them in.
# Two are left out for lacking glyphs a technical document reaches for:
# `tex` has no stretchable brace, so `\underbrace` comes out broken,
# and Fira Math misses twenty-one symbols.
FONTS = ("newcm", "stix2", "modern", "termes", "pagella", "dejavu")
DEFAULT_FONT = "newcm"

def _component(font:str) -> str:
  """MathJax component name for a font: `newcm` to `mathjax-newcm`."""
  return f"mathjax-{font}"

def _package(font:str) -> str:
  """npm package holding a font: `newcm` to `@mathjax/mathjax-newcm-font`."""
  return f"@mathjax/mathjax-{font}-font"

@functools.cache
def _driver_key() -> str:
  """
  Fingerprint of the render driver.

  Part of every cache key, because the driver decides the shape of what the cache holds:
  editing it has to retire the entries it wrote.
  """
  try:
    return hashlib.sha1(_DRIVER.read_bytes()).hexdigest()[:8]
  except OSError:
    return "0"

def _cache_path(tex:str, display:bool, font:str) -> Path:
  """
  Cache file for one formula.
  Font size is not part of the key:
  the SVG is measured in em-relative units and scaled when it is drawn.
  The typeface is, since it decides the glyphs.
  """
  payload = f"{_driver_key()}\x00{font}\x00{display}\x00{tex}".encode("utf-8")
  key = hashlib.sha1(payload).hexdigest()[:16]
  return cache_file("mathjax", f"{key}.svg")

#------------------------------------------------------------------------------------- Availability

_ROOT: str|None = None
_CHECKED = False

def node_modules_root() -> str|None:
  """
  Directory holding the global `mathjax` package, or `None`.

  `PDFMARQ_NODE_MODULES` wins when set.
  Asking npm costs about a second, so a deployment that already knows the path can say so.
  """
  global _ROOT, _CHECKED
  if _CHECKED: return _ROOT
  _CHECKED = True
  override = os.environ.get("PDFMARQ_NODE_MODULES")
  if override and (Path(override) / "mathjax").is_dir():
    _ROOT = override
    return _ROOT
  if not shutil.which("node"): return None
  try:
    result = subprocess.run(
      ["npm", "root", "-g"], capture_output=True, text=True, timeout=30,
      shell=os.name == "nt", # npm is a shell script on Windows
    )
    root = (result.stdout or "").strip()
  except Exception:
    return None
  if root and (Path(root) / "mathjax").is_dir():
    _ROOT = root
  return _ROOT

def available() -> bool:
  """True when Node and the MathJax packages can render a formula."""
  return node_modules_root() is not None and _DRIVER.is_file()

def installed_fonts() -> tuple[str, ...]:
  """
  Fonts from `FONTS` whose npm package is actually present.

  What a service can offer: a name outside this list renders in the default
  instead of the typeface that was asked for.
  """
  root = node_modules_root()
  if root is None: return ()
  return tuple(f for f in FONTS if (Path(root) / _package(f)).is_dir())

def resolve_font(font:str|None) -> str:
  """
  The font to render with: the one asked for when its package is there.

  An unknown name or a package that is not installed falls back to the default and warns once:
  a formula silently set in the wrong typeface is the kind of thing nobody notices until print.
  """
  font = (font or DEFAULT_FONT).strip()
  fonts = installed_fonts()
  if not fonts: return DEFAULT_FONT
  if font in fonts: return font
  detail = (f"install it with: npm install -g {_package(font)}" if font in FONTS
    else f"not one of {', '.join(FONTS)}")
  warn_once(("math_font", font),
    f"math_font={font!r} unavailable, formulas use {DEFAULT_FONT!r}: {detail}")
  return DEFAULT_FONT

#------------------------------------------------------------------------------------- Render batch

# A glyph the chosen font has no outline for arrives as a `<text>` element in a system face,
# which reportlab then draws as an empty box, since it has no such font either.
_GAP_RE = re.compile(r"<text\b")

def _render(jobs:list[tuple[str, bool]], font:str) -> dict[tuple[str, bool], str]:
  """
  One Node process for the whole list: startup costs more than the formulas do.
  Results are cached on disk as they arrive, and what MathJax finds wrong goes to `_WRONG`.
  """
  root = node_modules_root()
  if root is None: return {}
  asked = json.dumps([{"tex": tex, "display": display} for tex, display in jobs])
  try:
    result = subprocess.run(
      ["node", str(_DRIVER), root, _component(font)],
      input=asked, capture_output=True, text=True, encoding="utf-8",
      timeout=_TIMEOUT_S,
    )
    answers = json.loads(result.stdout)
  except Exception:
    return {}
  out: dict[tuple[str, bool], str] = {}
  for job, answer in zip(jobs, answers):
    if "svg" not in answer:
      _WRONG[job] = answer["error"]
      continue
    out[job] = answer["svg"]
    try:
      keep(_cache_path(*job, font), out[job].encode("utf-8"))
    except OSError:
      pass # a cache that cannot be written just costs the next render
  return out

def render_batch(
  jobs:list[tuple[str, bool]],
  font:str|None = None,
) -> dict[tuple[str, bool], str]:
  """
  Render `(tex, display)` pairs to SVG, returning what succeeded.

  A formula holding a character the chosen font lacks is rendered again in the default,
  which covers the whole range:
  one formula in a second typeface reads as a choice,
  an empty box in the middle of a line does not.
  """
  font = resolve_font(font)
  out: dict[tuple[str, bool], str] = {}
  missing: list[tuple[str, bool]] = []
  for job in dict.fromkeys(jobs):
    if job in _WRONG: continue
    try:
      out[job] = _cache_path(*job, font).read_text(encoding="utf-8")
    except OSError:
      missing.append(job)
  if missing:
    out.update(_render(missing, font))
  if font == DEFAULT_FONT: return out
  gaps = [job for job, svg in out.items() if _GAP_RE.search(svg)]
  if not gaps: return out
  warn_once(("math_gap", font), f"math_font={font!r} has no glyph for {len(gaps)} formula(s); "
    f"those are set in {DEFAULT_FONT!r}")
  out.update(render_batch(gaps, DEFAULT_FONT))
  return out

def render(tex:str, display:bool=False, font:str|None=None) -> str|None:
  """
  SVG for one formula, `None` when MathJax gave no answer.
  One it finds wrong raises `ValueError` with its words.
  """
  job = (tex, display)
  svg = render_batch([job], font).get(job)
  if job in _WRONG: raise ValueError(_WRONG[job])
  return svg

#----------------------------------------------------------------------------------------- Geometry

_VIEWBOX_RE = re.compile(
  r'viewBox="\s*([-\d.]+)[ ,]+([-\d.]+)[ ,]+([-\d.]+)[ ,]+([-\d.]+)')

def geometry(svg:str, fontsize:float) -> tuple[float, float, float]|None:
  """
  `(width_pt, height_pt, baseline_from_bottom_pt)` for `svg` at `fontsize`.

  The depth below the baseline is `minY + height`:
  both are layout units and the baseline sits at y=0 between them.
  """
  # The first viewBox in the fragment is the outermost SVG's;
  # a nested one would describe a glyph assembly, not the formula.
  match = _VIEWBOX_RE.search(svg)
  if not match: return None
  _, min_y, width, height = (float(v) for v in match.groups())
  scale = fontsize / _UNITS_PER_EM
  return width * scale, height * scale, (min_y + height) * scale

def _hex(color:tuple) -> str:
  """`#rrggbb` from an RGB triple in 0-1."""
  r, g, b = (max(0, min(255, round(c * 255))) for c in color[:3])
  return f"#{r:02x}{g:02x}{b:02x}"

def to_drawing(svg:str, fontsize:float, color:tuple=(0, 0, 0)):
  """
  Turn MathJax SVG into `(drawing, baseline_from_bottom_pt)`.

  The root's `ex`-based width and height become points,
  because svglib has no notion of `ex` and would guess.
  `currentColor` becomes a literal colour for the same reason:
  there is no cascade here to inherit from.
  """
  measured = geometry(svg, fontsize)
  if measured is None: return None, 0
  width_pt, height_pt, baseline_pt = measured
  svg = flatten(svg) or svg
  svg = re.sub(r'(<svg\b[^>]*?)\swidth="[^"]*"', r"\1", svg, count=1)
  svg = re.sub(r'(<svg\b[^>]*?)\sheight="[^"]*"', r"\1", svg, count=1)
  svg = re.sub(
    r"<svg\b",
    f'<svg width="{width_pt:.4f}pt" height="{height_pt:.4f}pt"', svg, count=1)
  svg = svg.replace("currentColor", _hex(color))
  try:
    drawing = svg2rlg(io.BytesIO(svg.encode("utf-8")))
  except Exception:
    return None, 0
  if drawing is None: return None, 0
  return drawing, baseline_pt
