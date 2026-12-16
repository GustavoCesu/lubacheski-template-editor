import type { PresetKey } from '../lib/types';
import { PRESETS } from '../lib/presets';

interface Props {
  preset: PresetKey;
  setPreset: (k: PresetKey) => void;
  format: 'png' | 'jpg';
  setFormat: (f: 'png' | 'jpg') => void;
  onExport: () => void;
  exporting: boolean;
  status: string;
}

export default function ExportPanel(p: Props) {
  return (
    <div>
      <h2>4 · Baixar para Instagram</h2>
      <div className="card">
        {(Object.keys(PRESETS) as PresetKey[]).map((k) => (
          <label key={k} style={{ display: 'block', fontSize: 13, margin: '4px 0' }}>
            <input type="radio" data-testid={`preset-${k}`} checked={p.preset === k} onChange={() => p.setPreset(k)} />{' '}
            {PRESETS[k].label}
          </label>
        ))}
        <label className="lbl" style={{ marginTop: 10 }}>Formato</label>
        <div className="row">
          <button className={p.format === 'png' ? '' : 'secondary'} onClick={() => p.setFormat('png')}>PNG</button>
          <button className={p.format === 'jpg' ? '' : 'secondary'} onClick={() => p.setFormat('jpg')}>JPG</button>
        </div>
        <div className="row" style={{ marginTop: 10 }}>
          <button className="success" data-testid="export-btn" disabled={p.exporting} onClick={p.onExport}>
            {p.exporting ? 'Gerando…' : 'Baixar imagem'}
          </button>
        </div>
        <div className="status" data-testid="status">{p.status}</div>
      </div>
    </div>
  );
}
