import type { RelCrop } from '../lib/types';
import { clampCrop } from '../lib/types';

interface Props {
  imageUrl: string;
  crop: RelCrop;
  title: string;
  onApply: (c: RelCrop) => void;
  onClose: () => void;
}

export default function CropDialog({ imageUrl, crop, title, onApply, onClose }: Props) {
  const c = crop;
  const set = (patch: Partial<RelCrop>) => onApply(clampCrop({ ...c, ...patch }));

  const slider = (label: string, value: number, fn: (v: number) => void) => (
    <label className="lbl" key={label}>
      {label}: {Math.round(value * 100)}%
      <input
        type="range" min={0} max={100} value={Math.round(value * 100)}
        onChange={(e) => fn(Number(e.target.value) / 100)}
      />
    </label>
  );

  return (
    <div className="crop-overlay" data-testid="crop-dialog" onMouseDown={onClose}>
      <div className="crop-box" onMouseDown={(e) => e.stopPropagation()}>
        <h3 style={{ margin: '0 0 8px' }}>{title} — recorte sem perda</h3>
        <p className="hint">
          Ajuste a área visível da imagem. O arquivo original em alta resolução é preservado.
        </p>
        <div style={{ position: 'relative', display: 'inline-block', maxWidth: '100%' }}>
          <img src={imageUrl} alt="recorte" style={{ maxWidth: 780, maxHeight: 420, display: 'block' }} />
          <div
            style={{
              position: 'absolute',
              left: `${c.x0 * 100}%`, top: `${c.y0 * 100}%`,
              width: `${(c.x1 - c.x0) * 100}%`, height: `${(c.y1 - c.y0) * 100}%`,
              border: '2px solid #2ecc71', boxShadow: '0 0 0 9999px rgba(0,0,0,0.45)',
              pointerEvents: 'none',
            }}
          />
        </div>
        {slider('Esquerda', c.x0, (v) => set({ x0: Math.min(v, c.x1 - 0.02) }))}
        {slider('Topo', c.y0, (v) => set({ y0: Math.min(v, c.y1 - 0.02) }))}
        {slider('Direita', c.x1, (v) => set({ x1: Math.max(v, c.x0 + 0.02) }))}
        {slider('Base', c.y1, (v) => set({ y1: Math.max(v, c.y0 + 0.02) }))}
        <div className="row" style={{ marginTop: 10 }}>
          <button className="secondary" onClick={() => onApply({ x0: 0, y0: 0, x1: 1, y1: 1 })}>Imagem inteira</button>
          <button className="secondary" onClick={() => onApply({ x0: 0.1, y0: 0.1, x1: 0.9, y1: 0.9 })}>Centro 80%</button>
          <button className="secondary" onClick={() => onApply({ x0: 0.25, y0: 0, x1: 0.75, y1: 1 })}>Faixa vertical</button>
          <button className="success" data-testid="crop-done" onClick={onClose}>Concluir</button>
        </div>
      </div>
    </div>
  );
}
