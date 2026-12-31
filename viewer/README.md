# viewer/ — the design page

`design_page.py` puts these into one HTML document, served on 127.0.0.1 by the
page's own server or saved as one file under `build/page/`:

- `page.html`, `page.css` — the layout and style, light and dark.
- `viewer.js` — the view: turning (as the Mac app's did), the joints
  (dragged on the parts themselves, or by the handle each moving part carries), the
  collisions, picking and drawing, Run (plays what was simulated), the body list, the cut and the measure tool. Z is
  up; every length is in mm. `window.intuitionPage` is a small hook for scripts.
- `three-viewer.min.js` — three.js r171 (`three@0.171.0`) bundled as one IIFE
  that sets `THREE`. **MIT**, `LICENSE-three.txt`. Only the names in
  `three-entry.js` are exported, so it is about 0.5 MB, not the whole library.

## Rebuilding the three.js bundle

```bash
mkdir /tmp/three && cd /tmp/three && npm init -y && npm install three@0.171.0 esbuild@0.24.0
cp <checkout>/viewer/three-entry.js entry.js
npx esbuild entry.js --bundle --minify --format=iife --global-name=THREE --legal-comments=inline --outfile=out.js
```

Then put the one-line licence header back on top (see the current file's first
line). A new export the viewer uses must be added to `three-entry.js` first.
