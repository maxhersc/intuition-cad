# viewer/ — the `view` tool's page

`view_page.py` puts these into ONE HTML file, `build/view/<design>.html`, so the
page opens from `file://` with no server and no network:

- `page.html` — the template (layout and style; `__TITLE__`, `__STALE__`,
  `__THREE__`, `__DATA__`, `__APP__` are filled in one pass).
- `viewer.js` — the viewer: orbit, zoom, pan, fit, the body list (show, hide,
  select), the section plane, the measure tool, the edges overlay and the joint
  axes. Z is up; every length is in mm. `window.intuitionView` is a small hook
  for tests and scripts.
- `three-viewer.min.js` — three.js r171 (`three@0.171.0`) and its
  `OrbitControls`, bundled as one IIFE that sets `THREE`. **MIT**,
  `LICENSE-three.txt`. Only the names in `three-entry.js` are exported, so the
  bundle is about 0.5 MB instead of the whole library.

## Rebuilding the three.js bundle

```bash
mkdir /tmp/three && cd /tmp/three && npm init -y && npm install three@0.171.0 esbuild@0.24.0
cp <checkout>/viewer/three-entry.js entry.js
npx esbuild entry.js --bundle --minify --format=iife --global-name=THREE --legal-comments=inline --outfile=out.js
```

Then put the one-line licence header back on top (see the current file's first
line) and replace `three-viewer.min.js`. A new export the viewer uses must be
added to `three-entry.js` first.
