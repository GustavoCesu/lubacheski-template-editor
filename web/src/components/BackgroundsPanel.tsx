import { useState } from 'react';
import type { BgLayerState } from '../lib/types';

interface Props {
  bgs: BgLayerState[];
  upsertBg: (id: 'bg1' | 'bg2', file: File) => Promise<void>;
  onBgChange: (id: 'bg1' | 'bg2', p: Partial<BgLayerState>) => void;
  onClear: (id: 'bg1' | 'bg2') => void;
  onCrop: (id: 'bg1' | 'bg2') => void;
  onSwap: () => void;
  layout: 'side' | 'stack';
  setLayout: (l: 'side' | 'stack') => void;
}

export default function BackgroundsPanel(p: Props) {
  const [busy, setBusy] = useState<string | null>(null);

  async function pick(id: 'bg1' | 'bg2', f: File | undefined) {
    if (!f) return;
    setBusy(id);
    try {
      await p.upsertBg(id, f);
    } finally {
      setBusy(null);
    }
  }

  return (
    <div>
      <h2>3 · Fundos (atrás do produto)</h2>
      <div className="card">
        <label className="lbl">Disposição dos fundos</label>
        <div className="row">
          <button data-testid="layout-side" className={p.layout === 'side' ? '' : 'secondary'} onClick={() => p.setLayout('side')}>↔ Lado a lado</button>
          <button data-testid="layout-stack" className={p.layout === 'stack' ? '' : 'secondary'} onClick={() => p.setLayout('stack')}>↕ Empilhado</button>
        </div>
      </div>
      {p.bgs.map((b, i) => (
        <div className="card" key={b.id}>
          <strong>Fundo {i + 1}</strong>
          <div className="file-name" data-testid={`${b.id}-name`}>{b.name || 'Vazio — nenhuma imagem'}</div>
          <div className="row" style={{ marginTop: 8 }}>
            <label className="btn secondary" style={{ textAlign: 'center' }}>
              {busy === b.id ? 'Carregando…' : 'Selecionar…'}
              <input
                type="file" accept="image/*" hidden data-testid={`${b.id}-input`}
                onChange={(e) => { void pick(b.id, e.target.files?.[0]); e.target.value = ''; }}
              />
            </label>
            <button className="secondary small" disabled={!b.url} onClick={() => p.onCrop(b.id)}>Recortar…</button>
            <button className="secondary small" disabled={!b.url} onClick={() => p.onClear(b.id)}>Limpar</button>
          </div>
          <label className="lbl">Ajuste</label>
          <select value={b.fit} disabled={!b.url} onChange={(e) => p.onBgChange(b.id, { fit: e.target.value as 'fill' | 'fit' })}>
            <option value="fill">Preencher espaço</option>
            <option value="fit">Mostrar imagem inteira</option>
          </select>
        </div>
      ))}
      <button className="secondary" onClick={p.onSwap}>⇅ Trocar ordem dos fundos</button>
    </div>
  );
}
