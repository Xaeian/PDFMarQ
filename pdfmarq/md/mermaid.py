# pdfmarq/md/mermaid.py

"""
Mermaid diagrams, drawn by the first backend at hand:

  1. `mmdc` of mermaid-cli, a local program: best quality, fully offline.
  2. `mermaid.ink`, a public HTTP service, only where `mmdc` is not installed.
     **It sends the diagram source to a third party**, and warns once per process.
     `MarkdownStyle(mermaid_remote=False)` or `render_mermaid(remote=False)` turns it off.

A diagram that cannot be drawn warns with the reason and gives `None`:
the caller falls back to a plain code block.

Drawings are kept in `MARQ_CACHE_DIR`, `~/.cache/marq` by default, as `mermaid/{hash}.png`,
keyed on everything that affects the pixels (source, theme, background, scale, font, cli),
so a diagram is rendered once per distinct look.
A cached PNG that fails to decode is re-rendered.

Usage:
  >>> from pdfmarq.md.mermaid import render_mermaid
  >>> path, w_pt, h_pt = render_mermaid("flowchart LR\\nA-->B")
  >>> # path: PNG file path, dimensions in points
"""

__extras__ = ("mermaid", [])

import base64, hashlib, io, json, os, shutil, subprocess, tempfile, time, zlib
import urllib.error, urllib.parse, urllib.request
from pathlib import Path
from PIL import Image
from ..warn import warn_user, warn_once
from .cache import cache_file, keep, png_size

#-------------------------------------------------------------------------------------------- Cache

_FAILED: dict = {} # diagram → `time.monotonic()` of its failure, and the reason
# Failures expire so a transient network error costs one diagram for a minute,
# not for the life of the process.
# Matters for long-running servers: connectivity returns, and the diagram has to return with it.
_FAIL_TTL_S = 60.0

def _raise_if_failed_lately(diagram:tuple) -> None:
  """Fail as `diagram` did within the last minute: a layout asks for it many times over."""
  failed_at, why = _FAILED.get(diagram, (0, ""))
  if not why: return
  if time.monotonic() - failed_at < _FAIL_TTL_S: raise RuntimeError(why)
  _FAILED.pop(diagram, None)

def _cache_key(
  code:str, theme:str, background:str, scale:float,
  ttf:Path|None, cli:str,
) -> str:
  """
  SHA-1 over every input that affects rendering.
  Different theme, bg, scale, font file or cli must produce a different cache file.

  docmarq builds this payload identically so both packages share entries;
  the field order is part of that contract.
  """
  payload = f"{code}\x00{theme}\x00{background}\x00{scale}\x00{ttf or ''}\x00{cli}"
  return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:16]

def _scale_sidecar(path:Path) -> Path:
  """
  File beside a cached PNG with the scale it was drawn at, which the pt-per-pixel math needs:
  mermaid.ink ignores the one asked for,
  and a later process reads the cache without knowing the backend.
  """
  return path.with_suffix(".scale")

def _read_scale(out_path:Path, default:float) -> float:
  try:
    return float(_scale_sidecar(out_path).read_text(encoding="utf-8").strip())
  except Exception:
    return default

#----------------------------------------------------------------------------------------- Font CSS

def _resolve_font_ttf(font_dir:str, family:str) -> Path|None:
  """Find `<family>-Regular.ttf` under `font_dir` (mirrors `FontManager`)."""
  base = Path(font_dir)
  for sub in (family.lower(), family):
    p = base / sub / f"{family}-Regular.ttf"
    if p.exists(): return p
  p = base / f"{family}-Regular.ttf"
  if p.exists(): return p
  return None

def _mmdc_css_with_font(ttf_path:Path, family:str) -> str:
  """CSS for mmdc: @font-face from local TTF + apply to all SVG text."""
  return (
    f"@font-face {{\n"
    f"  font-family: '{family}';\n"
    f"  src: url('file:///{ttf_path.as_posix()}');\n"
    f"}}\n"
    f"* {{ font-family: '{family}', sans-serif !important; }}\n"
  )

def _puppeteer_config() -> str|None:
  """Path to a puppeteer config for mmdc, from `PDFMARQ_MMDC_PUPPETEER_CONFIG`."""
  val = os.environ.get("PDFMARQ_MMDC_PUPPETEER_CONFIG")
  return val if val and Path(val).exists() else None

#----------------------------------------------------------------------------- Backend: mermaid-cli

_TIMEOUT_S = 60

def _draw_mmdc(
  code:str, *, cli:str, theme:str,
  background:str, scale:float,
  font_family:str|None, ttf:Path|None,
) -> tuple[bytes, float]:
  """
  The PNG local mermaid-cli draws and its scale, or `RuntimeError` with its complaint.
  `ttf`, the file of `font_family`, reaches it as `@font-face` in a temp CSS file.
  """
  with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
    source, png, css = (Path(folder, f"diagram.{kind}") for kind in ("mmd", "png", "css"))
    source.write_text(code, encoding="utf-8")
    cmd = [shutil.which(cli), "-i", str(source), "-o", str(png),
      "-t", theme, "-b", background, "-s", str(scale)]
    pp_config = _puppeteer_config()
    if pp_config:
      cmd += ["-p", pp_config]
    if ttf is not None:
      css.write_text(_mmdc_css_with_font(ttf, font_family), encoding="utf-8")
      cmd += ["--cssFile", str(css)]
    try:
      result = subprocess.run(cmd, capture_output=True, timeout=_TIMEOUT_S,
        encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
      raise RuntimeError(f"`{cli}` took over {_TIMEOUT_S}s") from None
    if result.returncode == 0 and png.exists(): return png.read_bytes(), scale
    # `Error: Parse error on line 2:` opens what it says, the rest shows the place and its code
    said = result.stderr.strip().split("\n")[0] or f"`{cli}` gave no reason"
    raise RuntimeError(said.strip().removeprefix("Error: ").rstrip(":"))

#----------------------------------------------------------------------------- Backend: mermaid.ink

# `mermaid.ink` renders at a fixed oversampling factor whatever the caller asked for,
# so the pt-per-pixel math has to use this number and not the requested `scale`.
_INK_SCALE = 3

def _draw_ink(code:str, *, theme:str, background:str) -> tuple[bytes, float]:
  """
  The PNG the mermaid.ink HTTP service draws and its scale, or `RuntimeError`.
  Internal `scale` is capped at 3 by the API regardless of mmdc setting.
  """
  warn_once("mermaid.ink", "mermaid: `mmdc` is not installed, so the diagram source is sent "
    "to mermaid.ink, a public HTTP service; install mermaid-cli "
    "(npm i -g @mermaid-js/mermaid-cli) to draw here, or pass mermaid_remote=False to stay local")
  payload = json.dumps({"code": code, "mermaid": {"theme": theme}})
  deflated = zlib.compress(payload.encode("utf-8"), 9)
  encoded = base64.urlsafe_b64encode(deflated).decode("ascii").rstrip("=")
  bg = background.lstrip("#")
  if bg.lower() == "transparent": bg_param = "!FFFFFF00"
  elif all(c in "0123456789abcdefABCDEF" for c in bg):
    bg_param = f"!{bg}"
  else:
    bg_param = bg
  # A named color is the user's own text, quoted before it enters the URL
  bg_param = urllib.parse.quote(bg_param, safe="!")
  url = (f"https://mermaid.ink/img/pako:{encoded}"
    f"?type=png&width=800&scale={_INK_SCALE}&bgColor={bg_param}")
  req = urllib.request.Request(url, headers={"User-Agent": "pdfmarq"})
  try:
    with urllib.request.urlopen(req, timeout=15) as resp:
      data = resp.read()
  except urllib.error.HTTPError as e:
    e.close() # an error holds its answer open
    raise RuntimeError(f"mermaid.ink refused it, {e.code} {e.reason}") from None
  except OSError as e:
    raise RuntimeError(f"mermaid.ink did not answer, {e}") from None
  if not data.startswith(b"\x89PNG"): raise RuntimeError("mermaid.ink sent no picture")
  return data, _INK_SCALE

#--------------------------------------------------------------------------------------- Public API

def render_mermaid(
  code:str, *, cli:str = "mmdc", theme:str = "default",
  background:str = "transparent", scale:float = 3,
  font_family:str|None = None, font_dir:str|None = None,
  remote:bool = True,
) -> tuple[str, float, float]|None:
  """
  Render a mermaid diagram to a PNG file.

  Args:
    code: Mermaid source (the content of a ```mermaid fenced block).
    cli: `mermaid-cli` binary name or path. Override if mmdc isn't in PATH.
    theme: `default`, `dark`, `forest` or `neutral`.
    background: `transparent`, hex (`#RRGGBB`) or a named color.
    scale: Oversampling factor for the mmdc backend (mermaid.ink caps at 3).
    font_family: Font family name (matches body).
      Diagram text uses it instead of system default.
      Requires `font_dir` with a matching TTF.
      Ignored by the mermaid.ink HTTP fallback (no custom-font support).
    font_dir: Directory holding `<family>/<family>-Regular.ttf`
      (mirrors `FontManager._resolve_path`).
      Skipped when family TTF isn't found.
    remote: Allow the mermaid.ink HTTP fallback where `mmdc` is not installed.
      `False` keeps the diagram source on this machine:
      without `mmdc` rendering then gives `None`, and the caller emits a code block.

  Returns:
    `(path, width_pt, height_pt)` on success, `None` with a warning when it cannot be drawn.
    Failures are remembered for a minute, then retried.
  """
  code = code.strip()
  if not code: return None
  ttf = _resolve_font_ttf(font_dir, font_family) if font_family and font_dir else None
  key = _cache_key(code, theme, background, scale, ttf, cli)
  try:
    path = cache_file("mermaid", f"{key}.png")
    size = png_size(path)
    if size is None:
      _raise_if_failed_lately((key, remote))
      if shutil.which(cli):
        png, drawn_at = _draw_mmdc(code, cli=cli, theme=theme, background=background,
          scale=scale, font_family=font_family, ttf=ttf)
      elif remote:
        png, drawn_at = _draw_ink(code, theme=theme, background=background)
      else:
        raise RuntimeError(f"`{cli}` is not installed")
      with Image.open(io.BytesIO(png)) as im: size = im.size
      keep(_scale_sidecar(path), str(drawn_at).encode())
      keep(path, png)
  except (OSError, RuntimeError, Image.DecompressionBombError) as e:
    _FAILED.setdefault((key, remote), (time.monotonic(), str(e)))
    warn_user(f"mermaid diagram `{' '.join(code.split())[:60]}` left as code: {e}")
    return None
  # Rendered at 96 DPI times the scale really used,
  # which for `mermaid.ink` is its fixed factor, not the requested one.
  dpi = 96 * _read_scale(path, scale)
  return str(path), size[0] * 72 / dpi, size[1] * 72 / dpi
