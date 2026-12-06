// Build bins with the plugin's own geometry code (gridfinity_bin.html) and write STLs.
//   node js_export.js cases.json outdir     cases = { name: {param overrides}, ... }
const fs = require("fs"), path = require("path");
const html = fs.readFileSync(path.join(__dirname, "..", "gridfinity_bin.html"), "utf8");
const js = html.split("<script>")[1].split("</script>")[0];
const cut = js.indexOf('if (typeof module');           // geometry only, no DOM/GL
const end = js.indexOf("\n", cut);
const mod = { exports: {} };
new Function("module", js.slice(0, end + 1))(mod);
const lib = mod.exports;
const SEG = { corner: 44, comp: 18, hole: 48 };       // = RENDER_SEG in the page
const cases = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const out = process.argv[3];
fs.mkdirSync(out, { recursive: true });
for (const [name, c] of Object.entries(cases)) {
  const P = Object.assign({}, lib.DEFAULTS, c);
  const r = lib.buildBin(P, SEG);
  if (!r.derived.valid) { console.error("invalid: " + name); process.exit(2); }
  fs.writeFileSync(path.join(out, name + ".stl"), Buffer.from(lib.toSTL(r.mesh)));
}

