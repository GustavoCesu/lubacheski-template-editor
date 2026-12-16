import { expect, test, type Page } from '@playwright/test';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..', '..');
const TEMPLATE_PSD = path.join(ROOT, 'template limpo.psd');
const PRODUCT_IMG = path.join(ROOT, 'WhatsApp Image 2026-09-19 at 16.36.10.jpeg');
const BG1_IMG = path.join(ROOT, 'WhatsApp Image 2026-09-19 at 16.36.11.jpeg');
const BG2_IMG = path.join(ROOT, 'WhatsApp Image 2026-09-19 at 16.36.121.jpeg');

for (const f of [TEMPLATE_PSD, PRODUCT_IMG, BG1_IMG, BG2_IMG]) {
  if (!fs.existsSync(f)) throw new Error(`fixture missing: ${f}`);
}

interface Stats {
  W: number; H: number;
  center: number[]; bgLeft: number[]; bgRight: number[]; header: number[];
}

async function stageStats(page: Page): Promise<Stats> {
  return page.evaluate(async (): Promise<Stats> => {
    const hook = (window as unknown as {
      __getStage?: () => { toDataURL: (o: Record<string, unknown>) => string } | null;
    }).__getStage;
    const stage = hook?.();
    if (!stage) throw new Error('stage not ready');
    const url = stage.toDataURL({ mimeType: 'image/png', pixelRatio: 1 });
    const img = new Image();
    await new Promise<void>((res, rej) => {
      img.onload = () => res();
      img.onerror = rej;
      img.src = url;
    });
    const c = document.createElement('canvas');
    c.width = img.naturalWidth;
    c.height = img.naturalHeight;
    const ctx = c.getContext('2d', { willReadFrequently: true })!;
    ctx.drawImage(img, 0, 0);
    const px = (x: number, y: number): number[] => {
      const cx = Math.min(c.width - 1, Math.max(0, Math.floor(x)));
      const cy = Math.min(c.height - 1, Math.max(0, Math.floor(y)));
      const d = ctx.getImageData(cx, cy, 1, 1).data;
      return [d[0], d[1], d[2], d[3]];
    };
    const patchMean = (x0: number, y0: number, pw: number, ph: number): number[] => {
      const sx = Math.max(0, Math.floor(x0));
      const sy = Math.max(0, Math.floor(y0));
      const sw = Math.min(c.width - sx, Math.max(1, Math.floor(pw)));
      const sh = Math.min(c.height - sy, Math.max(1, Math.floor(ph)));
      const d = ctx.getImageData(sx, sy, sw, sh).data;
      let r = 0, g = 0, b = 0, a = 0;
      const count = d.length / 4;
      for (let i = 0; i < d.length; i += 4) {
        r += d[i]; g += d[i + 1]; b += d[i + 2]; a += d[i + 3];
      }
      return [r / count, g / count, b / count, a / count];
    };
    const W = c.width;
    const H = c.height;
    return {
      W, H,
      center: px(W / 2, H / 2),
      bgLeft: patchMean(W * 0.04, H * 0.25, W * 0.16, H * 0.25),
      bgRight: patchMean(W * 0.80, H * 0.25, W * 0.16, H * 0.25),
      header: px(W * 0.5, 20),
    };
  });
}

async function pollStats(page: Page, pred: (s: Stats) => boolean, timeout = 30_000): Promise<Stats> {
  const start = Date.now();
  let last!: Stats;
  for (;;) {
    last = await stageStats(page);
    if (pred(last)) return last;
    if (Date.now() - start > timeout) {
      throw new Error(`canvas condition not met: ${JSON.stringify(last)}`);
    }
    await page.waitForTimeout(400);
  }
}

function dist(a: number[], b: number[]): number {
  return Math.sqrt(a.slice(0, 3).reduce((s, v, i) => s + (v - b[i]) ** 2, 0));
}

function pngSize(buf: Buffer): { w: number; h: number } {
  expect(buf.readUInt32BE(12)).toBe(0x49484452); // 'IHDR'
  return { w: buf.readUInt32BE(16), h: buf.readUInt32BE(20) };
}

test('loads the default template in Portuguese without page errors', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(String(e)));
  await page.goto('/');
  await expect(page.getByTestId('canvas-size')).toContainText('1080×1350');
  await expect(page.getByTestId('template-name')).toContainText('template-padrao.png');
  expect(errors).toEqual([]);
});

test('full workflow with default template and Instagram presets', { timeout: 240_000 }, async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(String(e)));
  await page.goto('/');

  // Default template is already loaded; wait for header to render.
  const baseline = await pollStats(page, (s) => dist(s.header, [255, 255, 255]) > 40);

  // 1 · Product — auto-removes background on upload.
  await test.step('product auto background removal', async () => {
    await page.getByTestId('product-input').setInputFiles(PRODUCT_IMG);
    await expect(page.getByTestId('status')).toContainText('Fundo removido', { timeout: 90_000 });
  });
  const withProduct = await pollStats(page, (s) => dist(s.center, baseline.center) > 40);
  expect(withProduct.center[3]).toBe(255);
  const productCenter = withProduct.center;

  // 2 · Two backgrounds behind the product.
  await test.step('backgrounds behind product', async () => {
    await page.getByTestId('bg1-input').setInputFiles(BG1_IMG);
    await expect(page.getByTestId('bg1-name')).toContainText('16.36.11');
    await page.getByTestId('bg2-input').setInputFiles(BG2_IMG);
    await expect(page.getByTestId('bg2-name')).toContainText('16.36.121');
  });

  const final = await pollStats(
    page,
    (s) =>
      dist(s.bgLeft, s.bgRight) > 3 &&
      dist(s.bgLeft, baseline.bgLeft) > 10 &&
      dist(s.bgRight, baseline.bgRight) > 10 &&
      dist(s.center, productCenter) < 30 &&
      dist(s.header, baseline.header) < 5,
  );
  expect(final.center[3]).toBe(255);

  // 3 · Export all 3 Instagram presets in browser.
  await test.step('export portrait 4:5', async () => {
    const dl = page.waitForEvent('download');
    await page.getByTestId('export-btn').click();
    const pathName = await (await dl).path();
    expect(pngSize(fs.readFileSync(pathName!))).toEqual({ w: 1080, h: 1350 });
  });

  await test.step('export square 1:1', async () => {
    await page.getByTestId('preset-post_1x1').check();
    await expect(page.getByTestId('canvas-size')).toContainText('1080×1080');
    const dl = page.waitForEvent('download');
    await page.getByTestId('export-btn').click();
    const pathName = await (await dl).path();
    expect(pngSize(fs.readFileSync(pathName!))).toEqual({ w: 1080, h: 1080 });
  });

  await test.step('export stories/reels 9:16', async () => {
    await page.getByTestId('preset-reels_9x16_full').check();
    await expect(page.getByTestId('canvas-size')).toContainText('1080×1920');
    const dl = page.waitForEvent('download');
    await page.getByTestId('export-btn').click();
    const pathName = await (await dl).path();
    expect(pngSize(fs.readFileSync(pathName!))).toEqual({ w: 1080, h: 1920 });
  });

  expect(errors).toEqual([]);
});
