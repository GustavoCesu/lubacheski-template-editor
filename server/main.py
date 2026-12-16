"""Python microservice — background removal ONLY.

The website itself is 100% TypeScript (web/). This service exists solely for:
  1. POST /api/remove-background — AI cutout via `rembg` when installed,
     otherwise the same numpy white-cut used by pipeline.py (threshold/feather).
  2. POST /api/convert-template — decode an uploaded .psd to PNG (browsers
     cannot parse PSDs), via Pillow.
  3. GET  /api/health — availability probe used by the web UI.

Run from this directory:
    pip install -r requirements.txt
    uvicorn main:app --reload --port 8001
The Vite dev server proxies /api/* here (see web/vite.config.ts).
"""

from __future__ import annotations

import io
import sys
from pathlib import Path

import numpy as np
from fastapi import FastAPI, File, Form, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from PIL import Image, ImageOps

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    from pipeline import detect_content_rect, remove_white_bg  # reuse desktop-tested helpers
except Exception:  # standalone fallback if pipeline.py is absent
    remove_white_bg = None  # type: ignore[assignment]
    detect_content_rect = None  # type: ignore[assignment]

try:
    from rembg import remove as rembg_remove, new_session  # type: ignore
    _SESSIONS: dict[str, object] = {}

    def _session(model: str):
        if model not in _SESSIONS:
            _SESSIONS[model] = new_session(model)
        return _SESSIONS[model]

    REMBG_AVAILABLE = True
except Exception:
    REMBG_AVAILABLE = False

app = FastAPI(title="template-pipeline removebg service")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Engine", "X-Content-Top", "X-Content-Bottom"],
)


@app.get("/api/health")
def health():
    return {"ok": True, "rembg_available": REMBG_AVAILABLE}


def _open_upload(data: bytes) -> Image.Image:
    img = Image.open(io.BytesIO(data))
    img = ImageOps.exif_transpose(img)
    return img.convert("RGBA")


def _numpy_white_cut(img: Image.Image, threshold: int, feather: int) -> Image.Image:
    if remove_white_bg is not None:
        return remove_white_bg(img, threshold=threshold, feather=feather)
    # Inline mirror of pipeline.remove_white_bg (kept in sync intentionally).
    threshold = int(np.clip(threshold, 0, 255))
    feather = int(np.clip(feather, 0, 64))
    arr = np.asarray(img.convert("RGBA")).astype(np.float32)
    rgb = arr[..., :3]
    white = rgb.min(axis=-1)
    if feather <= 0:
        alpha = np.where(white < threshold, 255.0, 0.0)
    else:
        alpha = np.clip((threshold - white) / feather, 0.0, 1.0) * 255.0
    limit = float(threshold - feather)
    excess = np.clip(white - limit, 0, None)
    rgb = np.clip(rgb - excess[..., None], 0, 255)
    out = np.dstack([rgb, alpha[..., None]]).astype(np.uint8)
    return Image.fromarray(out, "RGBA")


@app.post("/api/remove-background")
async def remove_background(
    file: UploadFile = File(...),
    threshold: int = Form(240),
    feather: int = Form(8),
    model: str = Form("u2net"),
):
    data = await file.read()
    img = _open_upload(data)
    engine = "python-white"
    if REMBG_AVAILABLE:
        try:
            out = rembg_remove(img, session=_session(model or "u2net"))
            if isinstance(out, Image.Image):
                img = out.convert("RGBA")
            else:  # rembg may return bytes
                img = _open_upload(bytes(out))
            engine = f"python-rembg:{model or 'u2net'}"
        except Exception:
            img = _numpy_white_cut(img, threshold, feather)
            engine = "python-white (rembg failed)"
    else:
        img = _numpy_white_cut(img, threshold, feather)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return Response(content=buf.getvalue(), media_type="image/png",
                    headers={"X-Engine": engine})


@app.post("/api/convert-template")
async def convert_template(file: UploadFile = File(...)):
    """Decode any template upload (incl. .psd via Pillow) to PNG bytes."""
    data = await file.read()
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception as exc:
        return JSONResponse(status_code=400, content={"error": f"unreadable image: {exc}"})
    img = ImageOps.exif_transpose(img).convert("RGBA")
    top_inset = 0
    bottom_inset = 0
    if detect_content_rect is not None:
        _x, y, _w, h = detect_content_rect(img)
        top_inset = int(y)
        bottom_inset = max(0, img.height - (y + h))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return Response(
        content=buf.getvalue(),
        media_type="image/png",
        headers={
            "X-Content-Top": str(top_inset),
            "X-Content-Bottom": str(bottom_inset),
        },
    )
