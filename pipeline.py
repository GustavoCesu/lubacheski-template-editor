"""Core image pipeline: white-bg removal, background layers, composition,
Instagram presets.

GUI-independent so it can be tested headless. All I/O in RGBA;
export functions return new images, never mutate inputs.

Layer order (bottom → top) is structural and cannot be changed by callers:
template → background layer 1 → background layer 2 → product cutout.
Background images are never bg-removed; the product always stays on top.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import numpy as np
from PIL import Image, ImageFilter, ImageOps

try:
    import cv2  # type: ignore
    _CV2_AVAILABLE = True
except Exception:
    _CV2_AVAILABLE = False

# ----------------------------------------------------------------------------
# Constants
# ----------------------------------------------------------------------------

TEMPLATE_SIZE = (1080, 1350)  # native PSD composite (Instagram portrait 4:5)

PRESETS: dict[str, tuple[int, int]] = {
    "post_1x1": (1080, 1080),            # Instagram square post
    "portrait_4x5": (1080, 1350),        # Instagram portrait (native template size)
    "reels_9x16": (1080, 1920),          # Reels / Stories (blurred pad)
    "reels_9x16_full": (1080, 1920),     # Reels / Stories fullscreen (header/footer pinned)
    "landscape": (1080, 566),            # Instagram landscape
}

PRESET_LABELS: dict[str, str] = {
    "post_1x1": "Post 1:1 (1080x1080)",
    "portrait_4x5": "Portrait 4:5 (1080x1350)",
    "reels_9x16": "Reels/Stories 9:16 (1080x1920)",
    "reels_9x16_full": "Reels/Stories 9:16 Fullscreen (1080x1920)",
    "landscape": "Landscape (1080x566)",
}

# Presets that crop to fill vs. pad with blurred background.
_CROP_PRESETS = {"post_1x1", "portrait_4x5", "landscape"}


# ----------------------------------------------------------------------------
# Loading
# ----------------------------------------------------------------------------

def load_image(path: str | Path) -> Image.Image:
    """Load any photo as RGBA, applying EXIF orientation."""
    img = Image.open(path)
    img = ImageOps.exif_transpose(img)
    return img.convert("RGBA")


def load_template(psd_path: str | Path) -> Image.Image:
    """Load the PSD composite flattened as an RGBA background.

    Pillow renders the merged composite of the .psd; internal layers are
    intentionally not parsed (flatten-background strategy).
    """
    img = Image.open(psd_path)
    img.load()  # force composite render now so errors surface early
    bg = img.convert("RGBA")
    if bg.size != TEMPLATE_SIZE:
        # Normalize defensively: templates may be re-exported at other sizes.
        bg = ImageOps.fit(bg, TEMPLATE_SIZE, Image.LANCZOS)
    return bg


# ----------------------------------------------------------------------------
# Step 2: white-background removal
# ----------------------------------------------------------------------------

def remove_white_bg(
    img: Image.Image,
    threshold: int = 240,
    feather: int = 8,
    despill: bool = True,
    flood_fill: bool = True,
) -> Image.Image:
    """Turn near-white background pixels transparent, keeping the product opaque.

    Args:
        img: RGBA image.
        threshold: whiteness level (0-255) where transparency starts.
            Pixels with min(R,G,B) >= threshold are treated as background.
        feather: width of the soft ramp below threshold (0 = hard cut).
        despill: darken near-white edge pixels by their excess over the
            opaque limit, suppressing white halos on the template.
        flood_fill: when True (and OpenCV is available), only remove near-white
            regions connected to the image border so interior white highlights
            or labels on the product stay opaque.

    Returns:
        New RGBA image with computed alpha channel.
    """
    threshold = int(np.clip(threshold, 0, 255))
    feather = int(np.clip(feather, 0, 64))

    rgba = img.convert("RGBA")
    arr = np.asarray(rgba, dtype=np.float32).copy()
    rgb = arr[..., :3]
    orig_alpha = arr[..., 3] / 255.0
    white = rgb.min(axis=-1)  # per-pixel whiteness

    if feather <= 0:
        alpha = np.where(white < threshold, 255.0, 0.0).astype(np.float32)
    else:
        alpha = np.clip((threshold - white) / feather, 0.0, 1.0) * 255.0

    if flood_fill and _CV2_AVAILABLE:
        # Mark candidate background pixels (within feather ramp) and keep only
        # components connected to any image border.
        limit = max(0, threshold - feather)
        candidate = (white >= limit).astype(np.uint8)
        num_labels, labels = cv2.connectedComponents(candidate, connectivity=4)
        if num_labels > 1:
            border_labels = np.unique(np.concatenate([
                labels[0, :], labels[-1, :], labels[:, 0], labels[:, -1],
            ]))
            border_labels = border_labels[border_labels != 0]
            bg_mask = np.isin(labels, border_labels)
            # Restore full opacity for interior white pixels not connected to border.
            alpha = np.where(bg_mask, alpha, 255.0)
            if feather > 0:
                # Dilate bg_mask slightly so despill only affects actual edge pixels.
                edge_mask = bg_mask
            else:
                edge_mask = bg_mask
        else:
            edge_mask = np.zeros_like(white, dtype=bool)
    else:
        edge_mask = white >= (threshold - feather)

    if despill:
        limit = float(threshold - feather)
        excess = np.where(edge_mask, np.clip(white - limit, 0.0, None), 0.0)
        rgb = np.clip(rgb - excess[..., None], 0.0, 255.0)

    arr[..., :3] = rgb
    arr[..., 3] = np.clip(alpha * orig_alpha, 0.0, 255.0)
    return Image.fromarray(arr.astype(np.uint8), "RGBA")


def trim_transparent(img: Image.Image, padding: int = 0) -> Image.Image:
    """Crop an RGBA image tightly to its non-transparent bounding box."""
    rgba = img.convert("RGBA")
    bbox = rgba.getbbox()
    if bbox is None:
        return rgba
    if padding > 0:
        x0, y0, x1, y1 = bbox
        bbox = (
            max(0, x0 - padding),
            max(0, y0 - padding),
            min(rgba.width, x1 + padding),
            min(rgba.height, y1 + padding),
        )
    return rgba.crop(bbox)


# ----------------------------------------------------------------------------
# Step 3: centered composition
# ----------------------------------------------------------------------------

def compose_centered(
    bg: Image.Image,
    fg: Image.Image,
    fill: float = 0.85,
    offset: tuple[int, int] = (0, 0),
    box: tuple[int, int, int, int] | None = None,
    trim: bool = True,
) -> Image.Image:
    """Paste fg centered inside `box`, fitted within box*fill (aspect kept).

    Args:
        bg: background RGBA (expected 1080x1350).
        fg: cutout RGBA (any size).
        fill: fraction of the box width/height the fg may occupy.
        offset: extra (dx, dy) pixel nudge applied after centering
            (driven by mouse-drag on the preview, not sliders).
        box: (x, y, w, h) full-res placement rect; defaults to full canvas.
        trim: crop transparent margins on fg before measuring/fitting so
            `fill` reflects the visible product size rather than padding.

    Returns:
        New RGBA image the size of bg, rendered with LANCZOS.
    """
    out = bg.convert("RGBA").copy()
    fg = fg.convert("RGBA")
    if trim:
        fg = trim_transparent(fg)
    fill = float(np.clip(fill, 0.05, 1.0))
    if box is None:
        box = (0, 0, out.width, out.height)
    bx, by, bw, bh = (int(box[0]), int(box[1]), int(box[2]), int(box[3]))

    max_w, max_h = max(1, int(bw * fill)), max(1, int(bh * fill))
    fg_fitted = ImageOps.contain(fg, (max_w, max_h), Image.LANCZOS)

    x = bx + (bw - fg_fitted.width) // 2 + int(offset[0])
    y = by + (bh - fg_fitted.height) // 2 + int(offset[1])

    # alpha_composite requires non-negative dest and clips source if needed
    sx = max(0, -x)
    sy = max(0, -y)
    dx = max(0, x)
    dy = max(0, y)
    if dx < out.width and dy < out.height and sx < fg_fitted.width and sy < fg_fitted.height:
        cw = min(fg_fitted.width - sx, out.width - dx)
        ch = min(fg_fitted.height - sy, out.height - dy)
        patch = fg_fitted if (sx == 0 and sy == 0 and cw == fg_fitted.width and ch == fg_fitted.height) else fg_fitted.crop((sx, sy, sx + cw, sy + ch))
        out.alpha_composite(patch, (dx, dy))
    return out


# ----------------------------------------------------------------------------
# Template content area + background layers (behind the product)
#
# The template is a header banner + white middle + footer banner. Background
# images live in the white content area between the bands (the "template
# offsets"), never the whole canvas — otherwise they would bury the
# header/footer. BG 1 and BG 2 sit TOGETHER in a split layout (side by
# side, or stacked): each one cover-fills its own cell, so both are fully
# visible instead of one covering the other. A single background fills the
# whole content area.
# ----------------------------------------------------------------------------

def detect_content_rect(
    template: Image.Image,
    white_thresh: int = 250,
    row_tolerance: float = 0.99,
) -> tuple[int, int, int, int]:
    """Find the white content area between header/footer bands.

    Scans rows for mostly-non-white bands: the content starts at the first
    white row after the top band and ends at the last white row before the
    bottom band. Returns (x, y, w, h) in full-res pixels. Falls back to the
    full canvas if no bands are found.
    """
    rgb = template.convert("RGB")
    arr = np.asarray(rgb).astype(np.int32)
    white = arr.min(axis=-1)
    h, w = white.shape
    is_banner = (white >= white_thresh).mean(axis=1) < row_tolerance

    if not is_banner.any():
        return (0, 0, w, h)

    first_dark = int(np.argmax(is_banner))
    white_after = np.flatnonzero(~is_banner[first_dark:])
    top = first_dark + int(white_after[0]) if white_after.size else h

    rev = is_banner[::-1]
    last_dark_rev = int(np.argmax(rev))
    white_before = np.flatnonzero(~rev[last_dark_rev:])
    bottom = h - (last_dark_rev + int(white_before[0])) if white_before.size else 0

    if top >= bottom:
        return (0, 0, w, h)
    return (0, top, w, bottom - top)


@dataclass
class BackgroundLayer:
    """One background image placed between template and product.

    `image` is the FULL-RES original (never mutated, never bg-removed).
    `crop` is stored in relative coordinates (x0, y0, x1, y1 in 0..1) so it
    stays valid regardless of preview scaling, and is always applied to the
    full-res image at render time with LANCZOS — no quality loss from the
    editor. Mouse-dragging a background pans this crop (the rendered sheet
    always keeps its exact layout-cell size).
    """

    image: Image.Image
    crop: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0)
    fit: str = "fill"     # "fill": cover-crop the cell; "fit": shrink whole
                          # image inside the cell (nothing cut off)
    zoom: float = 1.0     # detail magnification inside the cell (1.0–3.0):
                          # enlarges dense drawings so text stays readable;
                          # drag pans the magnified region
    rotate: int = 0       # 0/90/180/270: turn the image horizontal/vertical
                          # to suit its cell (applied full-res, lossless)
    opacity: float = 1.0    # 0..1
    enabled: bool = True
    name: str = ""


def pan_layer_crop(
    crop: tuple[float, float, float, float],
    dx_rel: float,
    dy_rel: float,
) -> tuple[float, float, float, float]:
    """Shift a relative crop box, clamped inside [0, 1] (size preserved)."""
    x0, y0, x1, y1 = crop
    w, h = x1 - x0, y1 - y0
    nx0 = min(max(x0 + dx_rel, 0.0), 1.0 - w)
    ny0 = min(max(y0 + dy_rel, 0.0), 1.0 - h)
    return (nx0, ny0, nx0 + w, ny0 + h)


def crop_fullres(layer: BackgroundLayer) -> Image.Image:
    """Apply the layer's relative crop to its full-res original, then rotate.

    Rotation (0/90/180/270) is applied to the cropped region with
    transpose (lossless, no resampling blur), so turning a drawing
    horizontal costs zero quality.
    """
    img = layer.image.convert("RGBA")
    x0, y0, x1, y1 = layer.crop
    # Clamp + normalize defensively so a bad editor value can't crash renders.
    x0, x1 = sorted((float(np.clip(x0, 0.0, 1.0)), float(np.clip(x1, 0.0, 1.0))))
    y0, y1 = sorted((float(np.clip(y0, 0.0, 1.0)), float(np.clip(y1, 0.0, 1.0))))
    ax0, ay0 = int(x0 * img.width), int(y0 * img.height)
    ax1, ay1 = max(ax0 + 2, int(x1 * img.width)), max(ay0 + 2, int(y1 * img.height))
    cropped = img.crop((ax0, ay0, ax1, ay1))

    angle = int(layer.rotate) % 360
    if angle % 90 != 0:
        raise ValueError(f"rotate must be a multiple of 90°, got {layer.rotate!r}")
    if angle == 90:
        return cropped.transpose(Image.ROTATE_90)
    if angle == 180:
        return cropped.transpose(Image.ROTATE_180)
    if angle == 270:
        return cropped.transpose(Image.ROTATE_270)
    return cropped


def fit_scale(crop_w: float, crop_h: float, rotate: int,
              cell_w: float, cell_h: float) -> float:
    """Fractional scale at which a crop fits inside a cell (contain).

    Accounts for 90°/270° rotation swapping width/height. Used for the
    "fits at N%" readout so users can see whether rotating helps.
    """
    if rotate % 360 in (90, 270):
        crop_w, crop_h = crop_h, crop_w
    return min(cell_w / max(1.0, crop_w), cell_h / max(1.0, crop_h))


def render_cell_patch(
    layer: BackgroundLayer,
    bw: int,
    bh: int,
) -> Image.Image:
    """Render one bg layer as a (bw, bh) RGBA patch (LANCZOS)."""
    bw, bh = max(2, int(bw)), max(2, int(bh))
    cropped = crop_fullres(layer)
    if (layer.fit or "fill").lower() == "fit":
        fitted = ImageOps.contain(cropped, (bw, bh), Image.LANCZOS)
        sheet = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
        sheet.alpha_composite(fitted, ((bw - fitted.width) // 2,
                                       (bh - fitted.height) // 2))
        fitted = sheet
    else:
        fitted = ImageOps.fit(cropped, (bw, bh), Image.LANCZOS)

    zoom = float(min(max(layer.zoom, 1.0), 3.0))
    if zoom > 1.0 + 1e-9:
        big = fitted.resize((max(2, int(round(bw * zoom))),
                             max(2, int(round(bh * zoom)))), Image.LANCZOS)
        left = (big.width - bw) // 2
        top = (big.height - bh) // 2
        fitted = big.crop((left, top, left + bw, top + bh))

    opacity = float(np.clip(layer.opacity, 0.0, 1.0))
    if opacity < 1.0:
        alpha = fitted.split()[3].point(lambda a: int(a * opacity))
        fitted.putalpha(alpha)
    return fitted


def render_background_layer(
    layer: BackgroundLayer,
    box: tuple[int, int, int, int],
    canvas_size: tuple[int, int] = TEMPLATE_SIZE,
) -> Image.Image:
    """Render one bg layer as a canvas-sized RGBA sheet (LANCZOS).

    `box` is the layer's layout cell (x, y, w, h) in full-res pixels.
    `fit="fill"` cover-fills the cell exactly (cropping as needed);
    `fit="fit"` shrinks the whole cropped image inside the cell with
    LANCZOS so oversized drawings fit without anything cut off (the cell
    background shows through the padding, so it never goes over limits).
    Parts outside the cell are never touched: the other background's half
    and the header/footer stay intact.
    """
    blank = Image.new("RGBA", canvas_size, (0, 0, 0, 0))
    if not layer.enabled:
        return blank

    bx, by, bw, bh = (int(box[0]), int(box[1]), max(2, int(box[2])), max(2, int(box[3])))
    fitted = render_cell_patch(layer, bw, bh)
    blank.alpha_composite(fitted, (bx, by))
    return blank


def layout_boxes(
    box: tuple[int, int, int, int],
    count: int,
    mode: str = "side",
    split: float = 0.5,
) -> list[tuple[int, int, int, int]]:
    """Split the content box into one cell per background layer.

    Args:
        box: (x, y, w, h) content rect in full-res pixels.
        count: number of active background layers (1 → whole box).
        mode: "side" (BG 1 left, BG 2 right) or "stack" (BG 1 top, BG 2 bottom).
        split: fraction of the box given to BG 1 (0.2–0.8).

    Returns:
        List of (x, y, w, h) cell rects, one per layer, jointly covering the
        whole box with no overlap — both backgrounds stay visible together.
    """
    x, y, w, h = (int(box[0]), int(box[1]), int(box[2]), int(box[3]))
    if count <= 1:
        return [(x, y, w, h)]
    if mode not in ("side", "stack"):
        raise ValueError(f"Unknown layout mode {mode!r}; use 'side' or 'stack'.")
    split = float(min(max(split, 0.2), 0.8))
    if mode == "side":
        w1 = int(round(w * split))
        return [(x, y, w1, h), (x + w1, y, w - w1, h)]
    h1 = int(round(h * split))
    return [(x, y, w, h1), (x, y + h1, w, h - h1)]


def apply_background_layers(
    template: Image.Image,
    layers: list[BackgroundLayer],
    boxes: list[tuple[int, int, int, int]] | None = None,
) -> Image.Image:
    """Composite bg layers into their layout cells, in list order.

    Args:
        template: RGBA background (the PSD composite).
        layers: active background layers (already filtered for enabled).
        boxes: one (x, y, w, h) cell per layer, e.g. from layout_boxes().
            If omitted, every layer fills the whole canvas (legacy).

    Returns a new RGBA image the size of the template. Only pixels inside
    the cells are affected, so header/footer graphics are never covered.
    The product cutout must be composited AFTER this (via compose_centered),
    which is what guarantees backgrounds can never overlay the product.
    """
    base = template.convert("RGBA").copy()
    if boxes is None:
        boxes = [(0, 0, base.width, base.height)] * max(1, len(layers))
    for i, layer in enumerate(layers):
        if not layer.enabled:
            continue
        bx, by, bw, bh = boxes[min(i, len(boxes) - 1)]
        patch = render_cell_patch(layer, bw, bh)
        base.alpha_composite(patch, (int(bx), int(by)))
    return base


# ----------------------------------------------------------------------------
# Step 4: Instagram-size exports (quality-preserving)
# ----------------------------------------------------------------------------

def _trim_outer_white_rows(img: Image.Image, white_thresh: int = 240, row_tolerance: float = 0.90) -> Image.Image:
    """Trim white/light-shadow top/bottom outer margins so 9:16 padding has no white bars."""
    arr = np.asarray(img.convert("RGB"))
    is_white_row = (arr.min(axis=-1) >= white_thresh).mean(axis=1) >= row_tolerance
    non_white = np.flatnonzero(~is_white_row)
    if non_white.size == 0:
        return img
    top = int(non_white[0])
    bottom = int(non_white[-1]) + 1
    if top == 0 and bottom == img.height:
        return img
    return img.crop((0, top, img.width, bottom))


def adapt_template_fullscreen(
    template: Image.Image,
    target_size: tuple[int, int] = (1080, 1920),
) -> tuple[Image.Image, tuple[int, int, int, int]]:
    """Expand a header+content+footer template to fill `target_size` (e.g. 1080x1920).

    Trims outer white margins, pins the header to the top and footer to the
    bottom without stretching either band, and returns the expanded template
    along with the new full-height content box (x, y, w, h).
    """
    tw, th = target_size
    trimmed = _trim_outer_white_rows(template.convert("RGBA"))
    if trimmed.width != tw:
        trimmed = ImageOps.fit(trimmed, (tw, int(round(trimmed.height * (tw / trimmed.width)))), Image.LANCZOS)

    _x, hy, _w, ch = detect_content_rect(trimmed)
    header_h = hy
    footer_start = hy + ch
    footer_h = max(0, trimmed.height - footer_start)

    canvas = Image.new("RGBA", (tw, th), (255, 255, 255, 255))
    if header_h > 0:
        canvas.alpha_composite(trimmed.crop((0, 0, tw, header_h)), (0, 0))
    if footer_h > 0:
        canvas.alpha_composite(trimmed.crop((0, footer_start, tw, trimmed.height)), (0, th - footer_h))

    new_content_h = max(10, th - header_h - footer_h)
    return canvas, (0, header_h, tw, new_content_h)


def export_preset(composed: Image.Image, preset: str) -> Image.Image:
    """Re-render the full-res composition at an Instagram preset size.

    Must be called on the FULL-RES composed image, never on a GUI
    thumbnail, to avoid generational quality loss.

    - Crop presets (1:1, 4:5, landscape): center-crop fit with LANCZOS.
    - reels_9x16: blurred-background pad (no stretch/distortion),
      trimming any outer white top/bottom template margins first.
    - reels_9x16_full: fullscreen 9:16 with header pinned top, footer pinned
      bottom, and content expanded to fill the screen.
    """
    if preset not in PRESETS:
        raise ValueError(f"Unknown preset {preset!r}. Choose from {sorted(PRESETS)}")
    target = PRESETS[preset]
    src = composed.convert("RGBA")

    if preset in _CROP_PRESETS:
        return ImageOps.fit(src, target, Image.LANCZOS, centering=(0.5, 0.5))

    if preset == "reels_9x16_full":
        if src.size == target:
            return src
        trimmed = _trim_outer_white_rows(src)
        _x, hy, _w, ch = detect_content_rect(trimmed)
        canvas, box = adapt_template_fullscreen(trimmed, target)
        middle = ImageOps.fit(trimmed.crop((0, hy, trimmed.width, hy + ch)), (box[2], box[3]), Image.LANCZOS)
        canvas.alpha_composite(middle, (box[0], box[1]))
        return canvas

    # 9:16 pad: trim outer white margins, then blurred cover background + contained foreground.
    trimmed = _trim_outer_white_rows(src)
    cover = ImageOps.fit(trimmed, target, Image.LANCZOS, centering=(0.5, 0.5))
    cover = cover.filter(ImageFilter.GaussianBlur(30))
    # Darken slightly for contrast with the sharp foreground.
    dark = Image.new("RGBA", target, (0, 0, 0, 90))
    cover = Image.alpha_composite(cover, dark)

    fg = ImageOps.contain(trimmed, target, Image.LANCZOS)
    x = (target[0] - fg.width) // 2
    y = (target[1] - fg.height) // 2
    cover.alpha_composite(fg, (x, y))
    return cover


def for_save(img: Image.Image, fmt: str) -> Image.Image:
    """Prepare image for saving: flatten alpha onto white for JPEG."""
    fmt = fmt.upper()
    if fmt in ("JPG", "JPEG"):
        flat = Image.new("RGB", img.size, (255, 255, 255))
        flat.paste(img.convert("RGBA"), mask=img.convert("RGBA").split()[3])
        return flat
    return img


def suggest_filename(source_name: str, preset: str, ext: str) -> str:
    stem = Path(source_name).stem or "export"
    ext = ext.lower().lstrip(".")
    return f"{stem}_{preset}.{ext}"


# ----------------------------------------------------------------------------
# Step 5: High-level single-edition & automated batch pipeline
# ----------------------------------------------------------------------------

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}


def _as_image(src: Image.Image | str | Path, is_template: bool = False) -> Image.Image:
    if isinstance(src, Image.Image):
        return src
    return load_template(src) if is_template else load_image(src)


def _as_bg_layers(
    backgrounds: Sequence[Image.Image | str | Path | BackgroundLayer],
    bg_fit: str = "fill",
    bg_opacity: float = 1.0,
) -> list[BackgroundLayer]:
    layers: list[BackgroundLayer] = []
    for item in backgrounds[:2]:
        if isinstance(item, BackgroundLayer):
            if item.enabled:
                layers.append(item)
        else:
            img = load_image(item) if not isinstance(item, Image.Image) else item
            name = Path(item).name if isinstance(item, (str, Path)) else ""
            layers.append(BackgroundLayer(
                image=img,
                fit=bg_fit,
                opacity=bg_opacity,
                name=name,
            ))
    return layers


def _resolve_layout(layout: str, preset: str) -> str:
    if layout == "auto":
        return "stack" if preset == "reels_9x16_full" else "side"
    return layout


def compose_edition(
    template: Image.Image | str | Path,
    product: Image.Image | str | Path,
    backgrounds: Sequence[Image.Image | str | Path | BackgroundLayer] = (),
    *,
    preset: str = "portrait_4x5",
    layout: str = "auto",
    split: float = 0.5,
    bg_fit: str = "fill",
    bg_opacity: float = 1.0,
    threshold: int = 240,
    feather: int = 8,
    despill: bool = True,
    flood_fill: bool = True,
    fill: float = 0.85,
    offset: tuple[int, int] = (0, 0),
    trim: bool = True,
    trim_template_margins: bool = True,
    content_box: tuple[int, int, int, int] | None = None,
) -> Image.Image:
    """Run the full composition pipeline for a single edition.

    Layer order (bottom -> top): template -> background(s) -> product cutout.
    """
    if preset not in PRESETS:
        raise ValueError(f"Unknown preset {preset!r}. Choose from {sorted(PRESETS)}")

    tpl_img = _as_image(template, is_template=True)
    prod_img = _as_image(product, is_template=False)

    if trim_template_margins and preset != "reels_9x16":
        tpl_img, auto_box = adapt_template_fullscreen(tpl_img, PRESETS[preset])
        box = content_box if content_box is not None else auto_box
    else:
        box = content_box if content_box is not None else detect_content_rect(tpl_img)

    layers = _as_bg_layers(backgrounds, bg_fit=bg_fit, bg_opacity=bg_opacity)
    if layers:
        boxes = layout_boxes(box, len(layers), mode=_resolve_layout(layout, preset), split=split)
        base = apply_background_layers(tpl_img, layers, boxes)
    else:
        base = tpl_img.convert("RGBA")

    cutout = remove_white_bg(
        prod_img,
        threshold=threshold,
        feather=feather,
        despill=despill,
        flood_fill=flood_fill,
    )
    composed = compose_centered(base, cutout, fill=fill, offset=offset, box=box, trim=trim)
    if preset == "reels_9x16":
        return export_preset(composed, preset)
    if composed.size != PRESETS[preset]:
        return export_preset(composed, preset)
    return composed


def _collect_images(source: str | Path | Sequence[str | Path]) -> list[Path]:
    if isinstance(source, (str, Path)):
        p = Path(source)
        if p.is_dir():
            return sorted(
                f for f in p.iterdir()
                if f.is_file() and f.suffix.lower() in IMAGE_EXTENSIONS
            )
        return [p]
    return [Path(s) for s in source]


def batch_process(
    template: str | Path | Image.Image,
    products: str | Path | Sequence[str | Path],
    output_dir: str | Path = "output",
    backgrounds: Sequence[Image.Image | str | Path | BackgroundLayer] = (),
    presets: Sequence[str] = ("portrait_4x5",),
    fmt: str = "png",
    *,
    layout: str = "auto",
    split: float = 0.5,
    bg_fit: str = "fill",
    bg_opacity: float = 1.0,
    threshold: int = 240,
    feather: int = 8,
    despill: bool = True,
    flood_fill: bool = True,
    fill: float = 0.85,
    trim: bool = True,
) -> list[Path]:
    """Batch-compose multiple product images onto one template + shared backgrounds.

    Loads the template and background layers once, pre-renders the background
    canvas, and exports every product across all requested Instagram presets.
    """
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    tpl_img = _as_image(template, is_template=True)
    layers = _as_bg_layers(backgrounds, bg_fit=bg_fit, bg_opacity=bg_opacity)

    def _build_base(t: Image.Image, b: tuple[int, int, int, int], mode: str) -> Image.Image:
        if layers:
            return apply_background_layers(t, layers, layout_boxes(b, len(layers), mode=mode, split=split))
        return t.convert("RGBA")

    # Pre-render one base canvas per requested preset (header/footer pinned, outer white trimmed).
    prepared: dict[str, tuple[Image.Image, tuple[int, int, int, int]]] = {}
    for preset in presets:
        if preset == "reels_9x16":
            std_box = detect_content_rect(tpl_img)
            prepared[preset] = (_build_base(tpl_img, std_box, _resolve_layout(layout, preset)), std_box)
        else:
            p_tpl, p_box = adapt_template_fullscreen(tpl_img, PRESETS[preset])
            prepared[preset] = (_build_base(p_tpl, p_box, _resolve_layout(layout, preset)), p_box)

    product_files = _collect_images(products)
    saved: list[Path] = []
    ext = fmt.lower().lstrip(".")

    for prod_path in product_files:
        prod_img = load_image(prod_path)
        cutout = remove_white_bg(
            prod_img,
            threshold=threshold,
            feather=feather,
            despill=despill,
            flood_fill=flood_fill,
        )

        for preset in presets:
            base_canvas, box = prepared[preset]
            composed = compose_centered(base_canvas, cutout, fill=fill, box=box, trim=trim)
            rendered = export_preset(composed, preset) if preset == "reels_9x16" else composed
            to_write = for_save(rendered, ext)
            dest = out_dir / suggest_filename(prod_path.name, preset, ext)
            if ext in ("jpg", "jpeg"):
                to_write.save(dest, "JPEG", quality=95, optimize=True)
            else:
                to_write.save(dest, "PNG", optimize=True)
            saved.append(dest)

    return saved


def _main() -> None:
    import argparse

    parser = argparse.ArgumentParser(
        description="Automated PSD template composition & batch processor.",
    )
    parser.add_argument("-t", "--template", default="template limpo.psd", help="Template PSD/PNG/JPG path")
    parser.add_argument("-p", "--products", nargs="+", required=True, help="Product image(s) or folder")
    parser.add_argument("-b", "--backgrounds", nargs="*", default=[], help="0 to 2 background images")
    parser.add_argument("-o", "--output", default="output", help="Output directory")
    parser.add_argument("--presets", nargs="+", default=["portrait_4x5"], choices=sorted(PRESETS))
    parser.add_argument("--format", default="png", choices=["png", "jpg"])
    parser.add_argument("--layout", default="auto", choices=["auto", "side", "stack"])
    parser.add_argument("--split", type=float, default=0.5)
    parser.add_argument("--bg-fit", default="fill", choices=["fill", "fit"])
    parser.add_argument("--threshold", type=int, default=240)
    parser.add_argument("--feather", type=int, default=8)
    parser.add_argument("--fill", type=float, default=0.85)
    parser.add_argument("--no-flood-fill", action="store_true")
    parser.add_argument("--no-trim", action="store_true")
    args = parser.parse_args()

    prod_list: list[Path] = []
    for entry in args.products:
        prod_list.extend(_collect_images(entry))

    saved = batch_process(
        template=args.template,
        products=prod_list,
        output_dir=args.output,
        backgrounds=args.backgrounds,
        presets=args.presets,
        fmt=args.format,
        layout=args.layout,
        split=args.split,
        bg_fit=args.bg_fit,
        threshold=args.threshold,
        feather=args.feather,
        flood_fill=not args.no_flood_fill,
        fill=args.fill,
        trim=not args.no_trim,
    )
    for path in saved:
        print(f"Saved: {path}")


if __name__ == "__main__":
    _main()
