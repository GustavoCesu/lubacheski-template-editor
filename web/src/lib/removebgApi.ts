// Calls the Python microservice (server/main.py). Python is used ONLY for
// background removal (+ PSD→PNG template conversion). Everything else is
// TypeScript in the browser.

export interface RemoveBgResult {
  dataUrl: string;
  engine: 'python-rembg' | 'python-white' | 'client-white-fallback';
}

export async function healthCheck(): Promise<boolean> {
  try {
    const r = await fetch('/api/health');
    return r.ok;
  } catch {
    return false;
  }
}

export async function removeBackgroundViaPython(
  fileOrDataUrl: File | string,
  opts: { threshold?: number; feather?: number; model?: string } = {},
): Promise<{ dataUrl: string; engine: string }> {
  const form = new FormData();
  if (typeof fileOrDataUrl === 'string') {
    const res = await fetch(fileOrDataUrl);
    const blob = await res.blob();
    form.append('file', blob, 'product.png');
  } else {
    form.append('file', fileOrDataUrl);
  }
  if (opts.threshold !== undefined) form.append('threshold', String(opts.threshold));
  if (opts.feather !== undefined) form.append('feather', String(opts.feather));
  if (opts.model) form.append('model', opts.model);

  const r = await fetch('/api/remove-background', { method: 'POST', body: form });
  if (!r.ok) throw new Error(`Python removebg failed: ${r.status}`);
  const engine = r.headers.get('X-Engine') ?? 'python';
  const blob = await r.blob();
  const dataUrl = await new Promise<string>((resolve, reject) => {
    const fr = new FileReader();
    fr.onload = () => resolve(String(fr.result));
    fr.onerror = reject;
    fr.readAsDataURL(blob);
  });
  return { dataUrl, engine };
}

export interface ConvertedTemplate {
  dataUrl: string;
  topInset: number;
  bottomInset: number;
}

export async function convertTemplateViaPython(file: File): Promise<ConvertedTemplate> {
  const form = new FormData();
  form.append('file', file);
  const r = await fetch('/api/convert-template', { method: 'POST', body: form });
  if (!r.ok) throw new Error(`Template convert failed: ${r.status}`);
  const topInset = Number(r.headers.get('X-Content-Top') ?? '0') || 0;
  const bottomInset = Number(r.headers.get('X-Content-Bottom') ?? '0') || 0;
  const blob = await r.blob();
  const dataUrl = await new Promise<string>((resolve, reject) => {
    const fr = new FileReader();
    fr.onload = () => resolve(String(fr.result));
    fr.onerror = reject;
    fr.readAsDataURL(blob);
  });
  return { dataUrl, topInset, bottomInset };
}
