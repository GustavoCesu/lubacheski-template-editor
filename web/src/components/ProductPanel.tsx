import { useState } from 'react';
import type { ProductState } from '../lib/types';
import { fileToDataUrl, loadHtmlImage } from '../lib/types';
import { removeBackgroundViaPython } from '../lib/removebgApi';
import { whiteRemoveFallback } from '../lib/whiteRemove';

interface Props {
  product: ProductState | null;
  setProduct: (p: ProductState | null) => void;
  patchProduct: (p: Partial<ProductState>) => void;
  geomW: number; geomH: number; contentY: number; contentH: number;
  status: (s: string) => void;
}

export default function ProductPanel(p: Props) {
  const [threshold, setThreshold] = useState(240);
  const [busy, setBusy] = useState(false);

  async function runCutout(originalUrl: string, thresh: number) {
    setBusy(true);
    try {
      let cutoutUrl: string;
      let engineLabel = 'navegador';
      try {
        const res = await removeBackgroundViaPython(originalUrl, { threshold: thresh, feather: 8 });
        cutoutUrl = res.dataUrl;
        engineLabel = res.engine;
      } catch {
        cutoutUrl = await whiteRemoveFallback(originalUrl, thresh, 8);
      }
      const img = await loadHtmlImage(cutoutUrl);
      const fitScale = Math.min(p.geomW / img.naturalWidth, p.contentH / img.naturalHeight) * 0.85;
      p.setProduct({
        originalUrl,
        cutoutUrl,
        bgRemoved: true,
        busy: false,
        naturalW: img.naturalWidth,
        naturalH: img.naturalHeight,
        scale: fitScale,
        x: p.geomW / 2,
        y: p.contentY + p.contentH / 2,
        rotation: 0,
      });
      p.status(`Fundo removido (${engineLabel}) — arraste ou redimensione na tela.`);
    } finally {
      setBusy(false);
    }
  }

  async function pick(f: File | undefined) {
    if (!f) return;
    const url = await fileToDataUrl(f);
    p.status('Removendo fundo da imagem…');
    await runCutout(url, threshold);
  }

  return (
    <div>
      <h2>2 · Produto</h2>
      <div className="card">
        <label className="btn" style={{ textAlign: 'center', display: 'block' }}>
          {busy ? 'Processando…' : 'Selecionar imagem do produto…'}
          <input
            type="file" accept="image/*" hidden data-testid="product-input"
            onChange={(e) => { void pick(e.target.files?.[0]); e.target.value = ''; }}
          />
        </label>
        <div className="file-name" style={{ marginTop: 6 }}>
          {p.product
            ? `${p.product.naturalW}×${p.product.naturalH} · fundo removido ✓`
            : 'Nenhuma imagem selecionada'}
        </div>
        <label className="lbl">Sensibilidade do recorte: {threshold}</label>
        <input
          type="range" min={200} max={255} value={threshold}
          onChange={(e) => setThreshold(Number(e.target.value))}
        />
        <div className="row" style={{ marginTop: 8 }}>
          <button
            disabled={!p.product || busy}
            data-testid="removebg-btn"
            onClick={() => p.product && void runCutout(p.product.originalUrl, threshold)}
          >
            {busy ? 'Removendo…' : 'Reaplicar recorte'}
          </button>
        </div>
        <p className="hint">Arraste o produto na tela para mover ou use os cantos para redimensionar.</p>
        <div className="row">
          <button
            className="secondary small" disabled={!p.product}
            onClick={() => p.product && p.patchProduct({ x: p.geomW / 2, y: p.contentY + p.contentH / 2, rotation: 0 })}
          >
            Centralizar
          </button>
          <button className="secondary small" disabled={!p.product} onClick={() => p.setProduct(null)}>Limpar</button>
        </div>
      </div>
    </div>
  );
}
