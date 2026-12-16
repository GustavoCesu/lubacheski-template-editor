import { useState } from 'react';
import type { TemplateState } from '../lib/types';
import { fileToDataUrl, loadHtmlImage } from '../lib/types';
import { convertTemplateViaPython } from '../lib/removebgApi';

export const DEFAULT_TEMPLATE: TemplateState = {
  url: '/template-default.png',
  name: 'template-padrao.png',
  naturalW: 1080,
  naturalH: 1032,
  fit: 'cover',
};
export const DEFAULT_TOP_INSET = 129;
export const DEFAULT_BOTTOM_INSET = 151;

interface Props {
  template: TemplateState | null;
  setTemplate: (t: TemplateState | null) => void;
  setTopInset: (n: number) => void;
  setBottomInset: (n: number) => void;
  status: (s: string) => void;
}

export default function TemplatePanel(p: Props) {
  const [busy, setBusy] = useState(false);

  async function pick(f: File | undefined) {
    if (!f) return;
    setBusy(true);
    try {
      let url: string;
      const name = f.name;
      if (/\.psd$/i.test(f.name)) {
        const converted = await convertTemplateViaPython(f);
        url = converted.dataUrl;
        if (converted.topInset > 0 || converted.bottomInset > 0) {
          p.setTopInset(converted.topInset);
          p.setBottomInset(converted.bottomInset);
        }
      } else {
        url = await fileToDataUrl(f);
        p.setTopInset(0);
        p.setBottomInset(0);
      }
      const img = await loadHtmlImage(url);
      p.setTemplate({
        url, name,
        naturalW: img.naturalWidth, naturalH: img.naturalHeight,
        fit: p.template?.fit ?? 'cover',
      });
      p.status(`Modelo carregado: ${name} (${img.naturalWidth}×${img.naturalHeight})`);
    } catch (e) {
      p.status(`Erro ao carregar modelo: ${String(e)}`);
    } finally {
      setBusy(false);
    }
  }

  function restoreDefault() {
    p.setTemplate(DEFAULT_TEMPLATE);
    p.setTopInset(DEFAULT_TOP_INSET);
    p.setBottomInset(DEFAULT_BOTTOM_INSET);
    p.status('Modelo padrão restaurado.');
  }

  return (
    <div>
      <h2>1 · Modelo</h2>
      <div className="card">
        <label className="btn" style={{ textAlign: 'center', display: 'block' }}>
          {busy ? 'Carregando…' : 'Trocar modelo… (PNG/JPG/PSD)'}
          <input
            type="file" accept="image/*,.psd" hidden data-testid="template-input"
            onChange={(e) => { void pick(e.target.files?.[0]); e.target.value = ''; }}
          />
        </label>
        <div className="file-name" data-testid="template-name" style={{ marginTop: 6 }}>
          {p.template ? `${p.template.name} (${p.template.naturalW}×${p.template.naturalH})` : 'Sem modelo'}
        </div>
        {p.template?.url !== DEFAULT_TEMPLATE.url && (
          <button className="secondary small" style={{ marginTop: 8 }} onClick={restoreDefault}>
            Restaurar modelo padrão
          </button>
        )}
      </div>
    </div>
  );
}
