# tests/test_drawings.py

"""
Diagrams, formulas and images: each is drawn or told about, once,
and what is drawn is kept where the environment says.
`mmdc`, Node and the network are stood in for, so nothing here waits for them.
"""

import json, os, re, subprocess
from unittest import mock
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
import pytest
from PIL import Image
from conftest import needs_pymupdf, photo, upright
from pdfmarq import legal
from pdfmarq.md import mathjax, md_images, mermaid
from pdfmarq.md.cache import keep
from pdfmarq.paper import md_to_pdf, PaperStyle
from pdfmarq.warn import measuring, reset_warnings, warn_user

DIAGRAM = "flowchart LR\n  A --> B"
WRONG = "flowchart LR\n  A[ --> B"
TEXT = "\n\nLorem ipsum dolor sit amet, consectetur adipiscing elit sed do. " * 12
SHAPES = ("![Alt]({})\n", "Words ![Alt]({}) end.\n", "| a |\n|---|\n| ![Alt]({}) |\n",
  "![Alt]({}) ![Alt]({})\n")
BOX = ('<svg viewBox="0 -750 1000 1000" xmlns="http://www.w3.org/2000/svg">'
  '<desc>{}</desc><path d="M0 0h1000v-700h-1000z"/></svg>')

@pytest.fixture(autouse=True)
def fresh(monkeypatch, tmp_path):
  """Nothing drawn, failed or warned of by another test, and nothing kept in the real home."""
  monkeypatch.setenv("MARQ_CACHE_DIR", str(tmp_path / "cache"))
  monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
  mermaid._FAILED.clear()
  mathjax._WRONG.clear()
  reset_warnings()

@pytest.fixture
def mmdc(monkeypatch):
  """An installed `mmdc` drawing a blank picture, or refusing `WRONG`. `wait()` holds it back."""
  def run(cmd, **_):
    source = Path(cmd[cmd.index("-i") + 1]).read_text(encoding="utf-8")
    if source == WRONG:
      return SimpleNamespace(returncode=1, stderr="Error: Parse error on line 2:\n...A[ --> B")
    stand_in.wait()
    Image.new("RGB", (60, 30)).save(cmd[cmd.index("-o") + 1])
    return SimpleNamespace(returncode=0, stderr="")
  stand_in = SimpleNamespace(wait=lambda: None)
  monkeypatch.setattr(mermaid, "shutil", SimpleNamespace(which=lambda name: name))
  monkeypatch.setattr(mermaid, "subprocess",
    SimpleNamespace(run=run, TimeoutExpired=subprocess.TimeoutExpired))
  return stand_in

@pytest.fixture
def sent(monkeypatch):
  """Every address asked for, by a network that answers nothing."""
  asked = []
  def urlopen(request, timeout=None):
    asked.append(request.full_url)
    raise OSError("no network")
  monkeypatch.setattr(mermaid.urllib.request, "urlopen", urlopen)
  return asked

@pytest.fixture
def node(monkeypatch):
  """MathJax drawing every formula as a box and knowing no `\\wrong`: the formulas of each run."""
  runs = []
  def run(cmd, input, **_):
    runs.append([job["tex"] for job in json.loads(input)])
    said = [{"error": "Undefined control sequence"} if "wrong" in tex else {"svg": BOX.format(tex)}
      for tex in runs[-1]]
    return SimpleNamespace(stdout=json.dumps(said, ensure_ascii=False)) # as Node writes it
  monkeypatch.setattr(mathjax, "available", lambda: True)
  monkeypatch.setattr(mathjax, "installed_fonts", lambda: (mathjax.DEFAULT_FONT,))
  monkeypatch.setattr(mathjax, "node_modules_root", lambda: "node_modules")
  monkeypatch.setattr(mathjax, "subprocess", SimpleNamespace(run=run))
  return runs

#----------------------------------------------------------------------------------------- Diagrams

def a_refused_diagram_says_why_and_stays_here(mmdc, sent, tmp_path):
  with pytest.warns(RuntimeWarning, match=r"A\[ --> B` left as code: Parse error on line 2$"):
    md_to_pdf(f"```mermaid\n{WRONG}\n```\n", str(tmp_path / "a.pdf"))
  assert not sent

def a_diagram_leaves_the_machine_only_without_mmdc_and_when_let(monkeypatch, sent):
  monkeypatch.setattr(mermaid, "shutil", SimpleNamespace(which=lambda name: None))
  with pytest.warns(RuntimeWarning, match="left as code: `mmdc` is not installed"):
    assert mermaid.render_mermaid(DIAGRAM, remote=False) is None
  assert not sent
  with pytest.warns(RuntimeWarning, match="left as code: mermaid.ink did not answer, no network"):
    assert mermaid.render_mermaid(DIAGRAM) is None
  assert len(sent) == 1

def one_diagram_drawn_twice_at_once_reaches_both(mmdc):
  mmdc.wait = Barrier(2, timeout=60).wait # each starts drawing before the other is done
  def drawn(source:str) -> tuple:
    path = mermaid.render_mermaid(source)[0]
    with Image.open(path) as im: return path, im.size # read at once, as a document does
  with ThreadPoolExecutor(2) as pool:
    for k in range(20): # a file replaced under its reader fails now and then
      one, other = pool.map(drawn, [f"{DIAGRAM}{k}"] * 2)
      assert one == other

def a_drawing_kept_stays_where_a_file_cannot_be_replaced_under_its_reader(tmp_path):
  path = tmp_path / "a.png"
  for data in (b"first", b"second"): keep(path, data)
  assert path.read_bytes() == (b"first" if os.name == "nt" else b"second")
  assert os.listdir(tmp_path) == ["a.png"] # and nothing beside it

def the_second_to_draw_waits_until_the_first_can_be_opened(tmp_path, monkeypatch):
  # On Windows a file being moved in is there a moment before it opens
  path = tmp_path / "a.png"
  path.write_bytes(b"first")
  opened = mock.Mock(side_effect=[PermissionError, PermissionError, mock.DEFAULT])
  monkeypatch.setattr(os, "rename", mock.Mock(side_effect=FileExistsError))
  monkeypatch.setattr(Path, "open", opened)
  keep(path, b"second")
  assert opened.call_count == 3

def a_half_written_drawing_is_drawn_again(mmdc):
  path, *size = mermaid.render_mermaid(DIAGRAM)
  Path(path).write_bytes(b"\x89PNG\r\n\x1a\n truncated")
  assert mermaid.render_mermaid(DIAGRAM) == (path, *size)
  assert Image.open(path).size == (60, 30)

def a_diagram_too_large_to_open_is_code(mmdc, monkeypatch):
  monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 100) # raises over twice as many
  with pytest.warns(RuntimeWarning, match="left as code: Image size"):
    assert mermaid.render_mermaid(DIAGRAM) is None

#----------------------------------------------------------------------------------------- Pictures

@needs_pymupdf
@pytest.mark.parametrize("turn", range(1, 9))
def a_photo_stands_as_the_camera_was_held(tmp_path, turn):
  import pymupdf
  photo(tmp_path / "a.jpg", turn)
  for shape in SHAPES:
    md_to_pdf(shape.replace("{}", "a.jpg"), str(tmp_path / "a.pdf"), base_dir=str(tmp_path))
    page = pymupdf.open(tmp_path / "a.pdf")[0]
    box = pymupdf.Rect(page.get_image_info()[0]["bbox"])
    assert box.width / box.height == pytest.approx(2, rel=.01), shape
    seen = page.get_pixmap(clip=box, dpi=300)
    assert upright(lambda x, y: seen.pixel(int(seen.width * x), int(seen.height * y))), shape

@needs_pymupdf
def a_gray_picture_of_16_bits_keeps_its_shades(tmp_path):
  import pymupdf
  Image.new("I;16", (60, 30), 128 * 256).save(tmp_path / "a.png")
  for shape in SHAPES:
    md_to_pdf(shape.replace("{}", "a.png"), str(tmp_path / "a.pdf"), base_dir=str(tmp_path))
    page = pymupdf.open(tmp_path / "a.pdf")[0]
    seen = page.get_pixmap(clip=page.get_image_info()[0]["bbox"], dpi=300)
    assert set(seen.pixel(seen.width // 2, seen.height // 2)) == {128}, shape

@pytest.mark.parametrize("name", ("a.png", "a.jpg", "a.gif", "a.bmp"))
def a_picture_cut_short_is_left_out_and_told(tmp_path, name):
  Image.effect_noise((300, 200), 60).convert("RGB").save(tmp_path / name)
  (tmp_path / name).write_bytes((tmp_path / name).read_bytes()[:-2000])
  for shape in SHAPES:
    with pytest.warns(RuntimeWarning, match=f"^image `{name}` left out: not an image that opens"):
      md_to_pdf(shape.replace("{}", name), str(tmp_path / "a.pdf"), base_dir=str(tmp_path))

def an_svg_with_nothing_to_draw_is_left_out_and_told(tmp_path):
  (tmp_path / "a.svg").write_text("<svg", encoding="utf-8")
  for shape in (*SHAPES, "---\ntitle: T\nlogo: {}\n---\n\nBody.\n"):
    with pytest.warns(RuntimeWarning, match="^image `a.svg` left out: not an image that opens"):
      md_to_pdf(shape.replace("{}", "a.svg"), str(tmp_path / "a.pdf"), base_dir=str(tmp_path))

def a_logo_that_does_not_open_is_left_out_and_told(tmp_path):
  (tmp_path / "logo.png").write_bytes(b"no picture")
  for to_pdf in (md_to_pdf, legal.md_to_pdf):
    with pytest.warns(RuntimeWarning, match="^image `logo.png` left out: not an image that opens"):
      to_pdf("---\ntitle: T\nlogo: logo.png\n---\n\nBody.\n", str(tmp_path / "a.pdf"),
        base_dir=str(tmp_path))

def a_picture_is_read_anew_only_once_its_file_changed(tmp_path):
  path = tmp_path / "a.png"
  Image.new("RGB", (60, 30)).save(path)
  read = mock.Mock(wraps=md_images._load_raster_dims)
  with mock.patch.object(md_images, "_load_raster_dims", read):
    for _ in range(3): assert md_images.load_image_info(str(path)).nat_w_mm < 20
    Image.effect_noise((900, 300), 60).save(path)
    assert md_images.load_image_info(str(path)).nat_w_mm > 200
  assert read.call_count == 2

#----------------------------------------------------------------------------------------- Formulas

def formulas_of_a_document_take_one_node_process(node, tmp_path):
  md = "Text $a$ and $b$.\n\n$$\nc\n$$\n\n| t |\n|---|\n| $d$ |\n"
  for _ in range(2): # the second document finds them kept
    md_to_pdf(md, str(tmp_path / "a.pdf"))
  assert node == [["a", "b", "c", "d"]]

def each_formula_gets_its_own_drawing(node):
  # Past a line end JSON leaves as it is, and past a wrong formula, which has no drawing
  drawn = mathjax.render_batch([(tex, False) for tex in ("a\u2028b", "\\wrong", "c", "d")])
  assert drawn == {(tex, False): BOX.format(tex) for tex in ("a\u2028b", "c", "d")}

def a_formula_mathjax_finds_wrong_is_code_with_its_words(node, tmp_path):
  with pytest.warns(RuntimeWarning, match=r"^formula `\\wrong` left as code: Undefined control"):
    md_to_pdf("## Head\n\nText $\\wrong$.\n", str(tmp_path / "a.pdf"))
  assert node == [["\\wrong"]] # asked once, however often a layout measures it
  assert not list(tmp_path.rglob("*.svg")) # and asked anew by another process

#------------------------------------------------------------------------------------------- Losses

@pytest.mark.parametrize("columns", (1, 2))
@pytest.mark.parametrize("shape", ("Text {}.", "- Item {}\n- Next", "> Quote {}.",
  "| a | b |\n|---|---|\n| {} | b |", "Text[^1].\n\n[^1]: Note {}."))
def a_loss_is_told_once_however_often_it_is_measured(tmp_path, shape, columns):
  lost = shape.replace("{}", r"$\nosuchcommand{x}$ ![Alt](no.png)")
  with pytest.warns(RuntimeWarning) as told:
    md_to_pdf(f"{TEXT}\n\n## Head\n\n{lost}\n{TEXT}", str(tmp_path / "a.pdf"),
      style=PaperStyle(math_engine="mathtext", columns=columns))
  formula, image = sorted(str(w.message) for w in told)
  assert formula.startswith("formula `\\nosuchcommand{x}` left as code: ")
  assert image == f"image `no.png` left out: no file {Path('no.png').absolute()}"

def a_glyph_missing_in_a_table_under_a_heading_is_told(tmp_path):
  with pytest.warns(RuntimeWarning, match="glyph"):
    md_to_pdf("## Head\n\n| a |\n|---|\n| 漢 |\n", str(tmp_path / "a.pdf"))

def measuring_quiets_its_own_thread_alone():
  with pytest.warns(RuntimeWarning) as told, measuring():
    warn_user("measured here")
    with ThreadPoolExecutor(1) as pool: pool.submit(warn_user, "drawn there").result()
  assert [str(w.message) for w in told] == ["drawn there"]

@needs_pymupdf
def a_lost_image_is_named_as_written_and_its_path_told_in_the_warning(tmp_path):
  import pymupdf
  path, looked = tmp_path / "a.pdf", re.escape(str(tmp_path / "img" / "no.png"))
  with pytest.warns(RuntimeWarning, match=f"^image `img/no.png` left out: no file {looked}$"):
    md_to_pdf("![Alt](img/no.png)\n", str(path), base_dir=str(tmp_path))
  assert "[Image not found: img/no.png]" in pymupdf.open(path)[0].get_text()

#-------------------------------------------------------------------------------------------- Cache

def drawings_are_kept_where_the_environment_says(mmdc, node, monkeypatch, tmp_path):
  md = f"```mermaid\n{DIAGRAM}\n```\n\nText $x^2$.\n"
  md_to_pdf(md, str(tmp_path / "a.pdf"))
  kept = [p.relative_to(tmp_path).parts for p in tmp_path.rglob("*.*g")]
  assert sorted(p[:2] for p in kept) == [("cache", "mathjax"), ("cache", "mermaid")]
  monkeypatch.delenv("MARQ_CACHE_DIR")
  md_to_pdf(md, str(tmp_path / "a.pdf"))
  assert sorted(p.parent.name for p in (tmp_path / "home").rglob("*.*g")) == ["mathjax", "mermaid"]
