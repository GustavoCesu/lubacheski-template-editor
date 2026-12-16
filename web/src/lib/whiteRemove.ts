// Remoção de fundo branco no navegador com flood-fill conectado às bordas
// (preserva detalhes brancos internos do produto) + despill + recorte justo.

export async function whiteRemoveFallback(
  src: string,
  threshold = 240,
  feather = 8,
): Promise<string> {
  const img = await new Promise<HTMLImageElement>((res, rej) => {
    const el = new Image();
    el.onload = () => res(el);
    el.onerror = rej;
    el.src = src;
  });
  const w = img.naturalWidth;
  const h = img.naturalHeight;
  const canvas = document.createElement('canvas');
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext('2d', { willReadFrequently: true })!;
  ctx.drawImage(img, 0, 0);
  const data = ctx.getImageData(0, 0, w, h);
  const px = data.data;
  const limit = Math.max(0, threshold - feather);

  // BFS a partir das 4 bordas para marcar apenas o branco conectado ao fundo
  const n = w * h;
  const bgMask = new Uint8Array(n);
  const queue = new Int32Array(n);
  let head = 0;
  let tail = 0;

  const isCandidate = (idx: number) => {
    const p = idx * 4;
    return Math.min(px[p], px[p + 1], px[p + 2]) >= limit;
  };
  const tryPush = (idx: number) => {
    if (!bgMask[idx] && isCandidate(idx)) {
      bgMask[idx] = 1;
      queue[tail++] = idx;
    }
  };

  for (let x = 0; x < w; x++) {
    tryPush(x);
    tryPush((h - 1) * w + x);
  }
  for (let y = 1; y < h - 1; y++) {
    tryPush(y * w);
    tryPush(y * w + (w - 1));
  }

  while (head < tail) {
    const idx = queue[head++];
    const x = idx % w;
    const y = (idx - x) / w;
    if (x > 0) tryPush(idx - 1);
    if (x < w - 1) tryPush(idx + 1);
    if (y > 0) tryPush(idx - w);
    if (y < h - 1) tryPush(idx + w);
  }

  let minX = w, minY = h, maxX = -1, maxY = -1;
  for (let idx = 0; idx < n; idx++) {
    const p = idx * 4;
    if (bgMask[idx]) {
      const white = Math.min(px[p], px[p + 1], px[p + 2]);
      const alpha = feather <= 0
        ? (white < threshold ? 255 : 0)
        : Math.min(Math.max((threshold - white) / feather, 0), 1) * 255;
      if (alpha > 0) {
        const excess = Math.max(0, white - limit);
        px[p] = Math.max(0, px[p] - excess);
        px[p + 1] = Math.max(0, px[p + 1] - excess);
        px[p + 2] = Math.max(0, px[p + 2] - excess);
      }
      px[p + 3] = Math.round(alpha);
    }
    if (px[p + 3] > 8) {
      const x = idx % w;
      const y = (idx - x) / w;
      if (x < minX) minX = x;
      if (x > maxX) maxX = x;
      if (y < minY) minY = y;
      if (y > maxY) maxY = y;
    }
  }
  ctx.putImageData(data, 0, 0);

  if (maxX >= minX && maxY >= minY) {
    const cw = maxX - minX + 1;
    const ch = maxY - minY + 1;
    const trimmed = document.createElement('canvas');
    trimmed.width = cw;
    trimmed.height = ch;
    trimmed.getContext('2d')!.drawImage(canvas, minX, minY, cw, ch, 0, 0, cw, ch);
    return trimmed.toDataURL('image/png');
  }
  return canvas.toDataURL('image/png');
}
