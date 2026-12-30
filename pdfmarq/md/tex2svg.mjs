// pdfmarq/md/tex2svg.mjs
//
// TeX → SVG through MathJax 4, all formulas of a document in one run:
// node startup dominates a single render.
//
// usage: node tex2svg.mjs <node_modules-root> [font]
//   font  : MathJax font component, e.g. `mathjax-newcm` (the default)
//   stdin : JSON list of formulas, {"tex": "...", "display": true} each
//   stdout: JSON list of answers in their order, {"svg": "..."} or {"error": "..."} each
import { pathToFileURL } from "node:url";
import { json } from "node:stream/consumers";

const root = process.argv[2].split("\\").join("/").replace(/\/+$/, "");
const font = process.argv[3] || "mathjax-newcm";

// MathJax asks for its own components by absolute path and for the font
// package by bare specifier; both have to become file:// URLs under `root`.
const resolve = (name) => {
  if (/^\w+:\/\//.test(name)) return name;
  const path = /^([a-zA-Z]:|\/)/.test(name) ? name : root + "/" + name;
  return pathToFileURL(path).href;
};

const mod = await import(resolve(root + "/mathjax/node-main.mjs"));
const init = mod.init || (mod.default && mod.default.init);

const MathJax = await init({
  loader: {
    load: ["input/tex", "output/svg"],
    require: (name) => import(resolve(name)),
  },
  // A wrong formula comes back as an error, not set as a message in its own place.
  tex: {
    packages: { "[-]": ["noundefined"] },
    formatError: (_, err) => { throw err; },
  },
  // Inline paths rather than a glyph cache: no ids that could collide when
  // several formulas end up in one document.
  //
  // Line breaking off: MathJax 4 would split an inline formula into several
  // `<svg>` chunks joined by `<mjx-break>`, and pdfmarq lays out its own
  // lines - it needs one drawing per formula, whole.
  svg: { fontCache: "none", font: font, linebreaks: { inline: false } },
});

const out = [];
for (const { tex, display } of await json(process.stdin)) {
  // Each formula gets an input of its own, as its drawing is kept by its text alone:
  // no macro, label, color or extension of another may reach it.
  MathJax.startup.input = MathJax.startup.getInputJax();
  MathJax.startup.document = MathJax.startup.getDocument();
  try {
    const node = await MathJax.tex2svgPromise(tex, { display });
    // The whole container ships: it also holds an assistive-MathML sibling,
    // and picking the SVG out by child order gets a nested viewport for some
    // formulas. `svgflat` selects the right element with a parser.
    //
    // XML, not HTML: MathJax records the source TeX in `data-latex`, and HTML
    // rules leave a `<` there raw - `x < 0` alone is enough to make the
    // fragment unparsable. Only `serializeXML` escapes it.
    out.push({ svg: MathJax.startup.adaptor.serializeXML(node) });
  } catch (err) {
    out.push({ error: err.message || String(err) });
  }
}
process.stdout.write(JSON.stringify(out));
