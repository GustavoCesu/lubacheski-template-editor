// Shared editor model. All transforms are non-destructive: the original
// File/dataURL is always kept, and crop is stored in relative (0..1)
// coordinates. Konva renders from the full-res HTMLImageElement, so
// resize / crop / rotate never degrade the source (no generational loss).

export interface RelCrop {
  x0: number; y0: number; x1: number; y1: number;
}

export const FULL_CROP: RelCrop = { x0: 0, y0: 0, x1: 1, y1: 1 };

export interface TemplateState {
  url: string;       // object URL / data URL of template (PNG/JPG, or PSD converted by Python)
  name: string;
  naturalW: number;
  naturalH: number;
  fit: 'cover' | 'contain'; // cover = crop to fill (no distortion), contain = fit whole
}

export interface ProductState {
  originalUrl: string;
  cutoutUrl: string; // after removebg (or original if not yet removed)
  bgRemoved: boolean;
  busy: boolean;
  naturalW: number;
  naturalH: number;
  scale: number;     // uniform scale relative to auto-fit
  x: number;         // stage coords center offset handled by Konva drag
  y: number;
  rotation: number;
}

export interface BgLayerState {
  id: 'bg1' | 'bg2';
  url: string;
  name: string;
  naturalW: number;
  naturalH: number;
  crop: RelCrop;     // relative crop applied losslessly at render
  x: number; y: number;
  scaleX: number; scaleY: number;
  rotation: number;
  opacity: number;    // 0..1
  enabled: boolean;
  fit: 'fill' | 'fit'; // fill = cover cell, fit = whole image visible
}

export type PresetKey = 'portrait_4x5' | 'post_1x1' | 'reels_9x16_full';

export function clampCrop(c: RelCrop): RelCrop {
  const x0 = Math.min(Math.max(c.x0, 0), 0.98);
  const y0 = Math.min(Math.max(c.y0, 0), 0.98);
  const x1 = Math.min(Math.max(c.x1, 0.02), 1);
  const y1 = Math.min(Math.max(c.y1, 0.02), 1);
  return { x0: Math.min(x0, x1 - 0.02), y0: Math.min(y0, y1 - 0.02), x1: Math.max(x1, x0 + 0.02), y1: Math.max(y1, y0 + 0.02) };
}

export function loadHtmlImage(src: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.crossOrigin = 'anonymous';
    img.onload = () => resolve(img);
    img.onerror = reject;
    img.src = src;
  });
}

export function fileToDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result));
    r.onerror = reject;
    r.readAsDataURL(file);
  });
}
