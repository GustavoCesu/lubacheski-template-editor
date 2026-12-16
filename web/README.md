# Template Pipeline — Web Editor

Same workflow as the desktop app (`app.py`), rebuilt as a website.
**TypeScript does everything** (canvas editor, crop/resize, presets, export).
**Python is used only for background removal** (+ PSD → PNG template conversion).

Framework choice (researched): **React + Vite + TypeScript + Konva
(`react-konva`)** — Konva is the standard object-model canvas framework for
design editors (drag/resize/rotate handles via `Transformer`, layered scene
graph, lossless `toDataURL` export, official React bindings, MIT). Alternative
considered: Fabric.js (better at SVG import/export, weaker React story) —
Konva won for the React integration and Transformer UX.

## Layout

- `web/` — Vite + React + TypeScript editor (Konva canvas).
- `server/` — FastAPI microservice: background removal only.
  - `rembg` AI model when installed, else the same numpy white-cut as
    `pipeline.py` (threshold + feather + despill).
  - Converts uploaded `.psd` templates to PNG (browsers can't parse PSD).

## Run

Terminal 1 — Python (background removal only):

```bat
cd server
pip install -r requirements.txt
uvicorn main:app --port 8001
```

Optional AI cutouts: `pip install "rembg[cpu]" opencv-python-headless`
(without it, the numpy white-cut is used — same as the desktop app).

Terminal 2 — website:

```bat
cd web
npm install
npm run dev
```

Open http://localhost:5173. The dev server proxies `/api/*` to Python.

## E2E tests (Playwright)

`tests/e2e/editor.spec.ts` runs the whole workflow with the real example
files from the project folder (`template limpo.psd` + the 3 WhatsApp photos):

1. Template from the actual `.psd` (via Python conversion),
2. product background removal (via Python),
3. two backgrounds behind the product — verified on **real canvas pixels**:
   left/right cells differ (split layout, both visible), both changed vs the
   template-only baseline, and the center still shows the product,
4. exports parsed from the PNG IHDR: 1080×1350 for Portrait 4:5, 1080×1080
   after switching preset (full-res, no distortion).

```bat
npm run test:e2e
```

Playwright boots both servers itself (Vite + `uvicorn`); no manual setup.

## Workflow (mirrors the desktop flow)

1. **Template** — set it up first (`PNG/JPG/PSD`; PSD is converted by Python).
   `cover` fills the size by cropping edges, `contain` fits it whole — never
   stretched. Top/bottom insets protect header/footer: backgrounds clip to the
   content box.
2. **Product** — select image → *Remove background (Python)* → centered on the
   template. Falls back to in-browser white-cut if Python is offline.
3. **Backgrounds ×2** — sit together in a split layout (side/stack + split %),
   each clipped to its own cell, always *under* the product. Drag to move,
   corner handles to resize/rotate, **Crop…** for a lossless relative crop.
   Originals are never mutated → no quality loss.
4. **Export** — Instagram presets (1:1, 4:5, 9:16, landscape) + custom size.
   The stage renders at full preset pixels and exports 1:1 (`pixelRatio`
   upscale from display scale), so nothing is upscaled from a thumbnail and
   nothing is distorted.
