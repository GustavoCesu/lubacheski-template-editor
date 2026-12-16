import { useEffect, useMemo, useRef, useState } from 'react';
import type Konva from 'konva';
import CanvasStage, { computeGeometry } from './components/CanvasStage';
import TemplatePanel, {
  DEFAULT_BOTTOM_INSET,
  DEFAULT_TEMPLATE,
  DEFAULT_TOP_INSET,
} from './components/TemplatePanel';
import ProductPanel from './components/ProductPanel';
import BackgroundsPanel from './components/BackgroundsPanel';
import ExportPanel from './components/ExportPanel';
import CropDialog from './components/CropDialog';
import type { BgLayerState, PresetKey, ProductState, TemplateState } from './lib/types';
import { FULL_CROP, fileToDataUrl, loadHtmlImage } from './lib/types';
import { presetSize } from './lib/presets';

function emptyBg(id: 'bg1' | 'bg2'): BgLayerState {
  return {
    id, url: '', name: '', naturalW: 0, naturalH: 0,
    crop: { ...FULL_CROP }, x: 0, y: 0, scaleX: 1, scaleY: 1,
    rotation: 0, opacity: 1, enabled: true, fit: 'fill',
  };
}

function fitBgToCell(
  b: BgLayerState,
  cell: { x: number; y: number; w: number; h: number },
): BgLayerState {
  const cw = (b.crop.x1 - b.crop.x0) * b.naturalW || b.naturalW;
  const ch = (b.crop.y1 - b.crop.y0) * b.naturalH || b.naturalH;
  if (!cw || !ch) return { ...b, x: cell.x, y: cell.y };
  const s = b.fit === 'fit'
    ? Math.min(cell.w / cw, cell.h / ch)
    : Math.max(cell.w / cw, cell.h / ch);
  const dw = cw * s, dh = ch * s;
  return {
    ...b,
    x: cell.x + (cell.w - dw) / 2,
    y: cell.y + (cell.h - dh) / 2,
    scaleX: s,
    scaleY: s,
    rotation: 0,
  };
}

function refitBgs(
  list: BgLayerState[],
  w: number, h: number, topInset: number, bottomInset: number,
  layout: 'side' | 'stack',
): BgLayerState[] {
  const activeCount = Math.max(1, list.filter((b) => b.enabled && b.url).length);
  const g = computeGeometry(w, h, topInset, bottomInset, layout, 0.5, activeCount);
  let activeIdx = 0;
  return list.map((b) => {
    if (!b.enabled || !b.url) return b;
    const cell = g.cells[Math.min(activeIdx, g.cells.length - 1)];
    activeIdx += 1;
    return fitBgToCell(b, cell);
  });
}

export default function App() {
  const stageRef = useRef<Konva.Stage>(null);

  useEffect(() => {
    (window as unknown as { __getStage?: () => Konva.Stage | null }).__getStage =
      () => stageRef.current;
  }, []);

  // 1 · Modelo padrão já carregado (sem margens brancas)
  const [template, setTemplate] = useState<TemplateState | null>(DEFAULT_TEMPLATE);
  const [topInset, setTopInset] = useState(DEFAULT_TOP_INSET);
  const [bottomInset, setBottomInset] = useState(DEFAULT_BOTTOM_INSET);

  // 2 · Produto
  const [product, setProduct] = useState<ProductState | null>(null);

  // 3 · Fundos atrás do produto
  const [bgs, setBgs] = useState<BgLayerState[]>([emptyBg('bg1'), emptyBg('bg2')]);
  const [layout, setLayout] = useState<'side' | 'stack'>('side');

  // 4 · Presets do Instagram
  const [preset, setPreset] = useState<PresetKey>('portrait_4x5');
  const [format, setFormat] = useState<'png' | 'jpg'>('png');
  const [exporting, setExporting] = useState(false);

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [cropId, setCropId] = useState<'bg1' | 'bg2' | null>(null);
  const [status, setStatus] = useState('Modelo padrão pronto. Adicione a foto do produto e os fundos.');

  const size = presetSize(preset);
  const activeBgCount = Math.max(1, bgs.filter((b) => b.enabled && b.url).length);
  const geom = useMemo(
    () => computeGeometry(size.w, size.h, topInset, bottomInset, layout, 0.5, activeBgCount),
    [size.w, size.h, topInset, bottomInset, layout, activeBgCount],
  );

  function handlePresetChange(next: PresetKey) {
    setPreset(next);
    setLayout(next === 'reels_9x16_full' ? 'stack' : 'side');
  }

  function patchProduct(p: Partial<ProductState>) {
    setProduct((prev) => (prev ? { ...prev, ...p } : prev));
  }

  function patchBg(id: 'bg1' | 'bg2', p: Partial<BgLayerState>) {
    setBgs((prev) => {
      const updated = prev.map((b) => (b.id === id ? { ...b, ...p } : b));
      if ('fit' in p) {
        return refitBgs(updated, size.w, size.h, topInset, bottomInset, layout);
      }
      return updated;
    });
  }

  // Reajusta fundos e centraliza produto quando o preset ou layout muda
  useEffect(() => {
    setBgs((prev) => {
      if (!prev.some((b) => b.url)) return prev;
      return refitBgs(prev, size.w, size.h, topInset, bottomInset, layout);
    });
    setProduct((prev) => {
      if (!prev) return prev;
      const fitScale = Math.min(size.w / prev.naturalW, geom.contentH / prev.naturalH) * 0.85;
      return {
        ...prev,
        scale: fitScale,
        x: size.w / 2,
        y: geom.contentY + geom.contentH / 2,
      };
    });
  }, [size.w, size.h, topInset, bottomInset, layout, geom.contentY, geom.contentH]);

  async function upsertBg(id: 'bg1' | 'bg2', file: File) {
    const url = await fileToDataUrl(file);
    const img = await loadHtmlImage(url);
    setBgs((prev) => {
      const updated = prev.map((b) => {
        if (b.id !== id) return b;
        return {
          ...b, url, name: file.name,
          naturalW: img.naturalWidth, naturalH: img.naturalHeight,
          crop: { ...FULL_CROP }, enabled: true, opacity: 1,
        };
      });
      return refitBgs(updated, size.w, size.h, topInset, bottomInset, layout);
    });
    setSelectedId(id);
    setStatus(`${file.name} adicionado atrás do produto.`);
  }

  function swapBgs() {
    setBgs((prev) => {
      const [a, b] = prev;
      const swapped = [
        { ...a, url: b.url, name: b.name, naturalW: b.naturalW, naturalH: b.naturalH, crop: b.crop, opacity: b.opacity, enabled: b.enabled, fit: b.fit },
        { ...b, url: a.url, name: a.name, naturalW: a.naturalW, naturalH: a.naturalH, crop: a.crop, opacity: a.opacity, enabled: a.enabled, fit: a.fit },
      ];
      return refitBgs(swapped, size.w, size.h, topInset, bottomInset, layout);
    });
  }

  async function onExport() {
    const stage = stageRef.current;
    if (!stage) return;
    setExporting(true);
    try {
      const prevSelected = selectedId;
      setSelectedId(null);
      await new Promise((r) => setTimeout(r, 30));
      const pixelRatio = 1 / geom.scale;
      const dataUrl = stage.toDataURL({
        mimeType: format === 'jpg' ? 'image/jpeg' : 'image/png',
        quality: 0.95,
        pixelRatio,
      });
      if (prevSelected) setSelectedId(prevSelected);

      const a = document.createElement('a');
      const base = (product ? 'edicao' : bgs.find((b) => b.url)?.name.replace(/\.[^.]+$/, '')) || 'arte';
      a.href = dataUrl;
      a.download = `${base}_${preset}.${format === 'jpg' ? 'jpg' : 'png'}`;
      a.click();
      setStatus(`Imagem baixada (${size.w}×${size.h} ${format.toUpperCase()}).`);
    } catch (e) {
      setStatus(`Erro ao baixar: ${String(e)}`);
    } finally {
      setExporting(false);
    }
  }

  return (
    <div className="app">
      <aside className="sidebar">
        <div className="steps">
          {['Modelo', 'Produto', 'Fundos', 'Baixar'].map((s, i) => (
            <div className="step active" key={s}>{i + 1} · {s}</div>
          ))}
        </div>
        <TemplatePanel
          template={template} setTemplate={setTemplate}
          setTopInset={setTopInset}
          setBottomInset={setBottomInset}
          status={setStatus}
        />
        <ProductPanel
          product={product} setProduct={(p) => { setProduct(p); if (p) setSelectedId('product'); }}
          patchProduct={patchProduct}
          geomW={size.w} geomH={size.h} contentY={geom.contentY} contentH={geom.contentH}
          status={setStatus}
        />
        <BackgroundsPanel
          bgs={bgs} upsertBg={upsertBg}
          onBgChange={patchBg}
          onClear={(id) => { patchBg(id, { ...emptyBg(id) }); if (selectedId === id) setSelectedId(null); }}
          onCrop={(id) => setCropId(id)}
          onSwap={swapBgs}
          layout={layout} setLayout={setLayout}
        />
        <ExportPanel
          preset={preset} setPreset={handlePresetChange}
          format={format} setFormat={setFormat}
          onExport={() => void onExport()} exporting={exporting} status={status}
        />
      </aside>
      <main className="stage-wrap">
        <div className="stage-toolbar">
          <span className="pill" data-testid="canvas-size">Tamanho: {size.w}×{size.h}px</span>
          <span className="pill">Ordem: Modelo → Fundos → Produto</span>
          <span className="pill">
            {selectedId === 'product'
              ? 'Selecionado: produto'
              : selectedId
                ? `Selecionado: ${selectedId === 'bg1' ? 'Fundo 1' : 'Fundo 2'}`
                : 'Clique em uma imagem para mover ou redimensionar'}
          </span>
        </div>
        <div className="stage-scroll">
          <CanvasStage
            stageRef={stageRef}
            geom={geom}
            template={template}
            product={product}
            bgs={bgs}
            selectedId={selectedId}
            onSelect={setSelectedId}
            onProductChange={patchProduct}
            onBgChange={patchBg}
          />
        </div>
      </main>
      {cropId && (() => {
        const b = bgs.find((x) => x.id === cropId);
        if (!b || !b.url) return null;
        return (
          <CropDialog
            imageUrl={b.url}
            crop={b.crop}
            title={`Fundo ${cropId === 'bg1' ? '1' : '2'}`}
            onApply={(c) => {
              setBgs((prev) => {
                const updated = prev.map((x) => (x.id === cropId ? { ...x, crop: c } : x));
                return refitBgs(updated, size.w, size.h, topInset, bottomInset, layout);
              });
            }}
            onClose={() => setCropId(null)}
          />
        );
      })()}
    </div>
  );
}
