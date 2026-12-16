import { useEffect, useRef, useState } from 'react';
import { Layer, Stage, Image as KImage, Group, Rect, Transformer } from 'react-konva';
import type Konva from 'konva';
import useImage from 'use-image';
import type { BgLayerState, ProductState, TemplateState } from '../lib/types';

function useHtmlImage(src: string | null) {
  const [img] = useImage(src ?? '', 'anonymous');
  return src ? img : undefined;
}

export interface StageGeometry {
  w: number; h: number;
  scale: number;
  contentY: number; contentH: number;
  cells: Array<{ x: number; y: number; w: number; h: number }>;
}

export function computeGeometry(
  w: number, h: number, topInset: number, bottomInset: number,
  layout: 'side' | 'stack', split: number, bgCount: number,
): StageGeometry {
  const scale = Math.min(1, 560 / h, 720 / w);
  const contentY = Math.min(Math.max(topInset, 0), h - 10);
  const contentBottom = Math.min(Math.max(h - bottomInset, contentY + 10), h);
  const contentH = contentBottom - contentY;
  const box = { x: 0, y: contentY, w, h: contentH };
  let cells: StageGeometry['cells'] = [box];
  if (bgCount > 1) {
    const s = Math.min(Math.max(split, 0.2), 0.8);
    if (layout === 'side') {
      const w1 = Math.round(box.w * s);
      cells = [
        { x: box.x, y: box.y, w: w1, h: box.h },
        { x: box.x + w1, y: box.y, w: box.w - w1, h: box.h },
      ];
    } else {
      const h1 = Math.round(box.h * s);
      cells = [
        { x: box.x, y: box.y, w: box.w, h: h1 },
        { x: box.x, y: box.y + h1, w: box.w, h: box.h - h1 },
      ];
    }
  }
  return { w, h, scale, contentY, contentH, cells };
}

// Cover-fit draw rect for the template (aspect kept, never stretched).
export function coverRect(nw: number, nh: number, w: number, h: number, fit: 'cover' | 'contain') {
  if (!nw || !nh) return { x: 0, y: 0, w, h };
  const s = fit === 'cover' ? Math.max(w / nw, h / nh) : Math.min(w / nw, h / nh);
  const dw = nw * s, dh = nh * s;
  return { x: (w - dw) / 2, y: (h - dh) / 2, w: dw, h: dh };
}

interface Props {
  stageRef: React.RefObject<Konva.Stage>;
  geom: StageGeometry;
  template: TemplateState | null;
  product: ProductState | null;
  bgs: BgLayerState[];
  selectedId: string | null;
  onSelect: (id: string | null) => void;
  onProductChange: (p: Partial<ProductState>) => void;
  onBgChange: (id: 'bg1' | 'bg2', p: Partial<BgLayerState>) => void;
}

export default function CanvasStage(props: Props) {
  const { stageRef, geom, template, product, bgs, selectedId } = props;
  const tplImg = useHtmlImage(template?.url ?? null);
  const prodImg = useHtmlImage(product?.cutoutUrl ?? null);
  const trRef = useRef<Konva.Transformer>(null);
  const nodeRefs = useRef<Record<string, Konva.Image | null>>({});
  const [bgImgs, setBgImgs] = useState<Record<string, HTMLImageElement | undefined>>({});

  useEffect(() => {
    let live = true;
    (async () => {
      const entries = await Promise.all(
        bgs.map(async (b) => {
          if (!b.url) return [b.id, undefined] as const;
          const img = await new Promise<HTMLImageElement>((res, rej) => {
            const el = new Image();
            el.onload = () => res(el);
            el.onerror = rej;
            el.src = b.url;
          });
          return [b.id, img] as const;
        }),
      );
      if (live) setBgImgs(Object.fromEntries(entries));
    })();
    return () => { live = false; };
  }, [bgs.map((b) => b.url).join('|')]); // eslint-disable-line react-hooks/exhaustive-deps

  // Attach transformer to selected node
  useEffect(() => {
    const tr = trRef.current;
    if (!tr) return;
    const node = selectedId ? nodeRefs.current[selectedId] : null;
    if (node) tr.nodes([node]);
    else tr.nodes([]);
    tr.getLayer()?.batchDraw();
  }, [selectedId, prodImg, bgImgs, tplImg, geom.w, geom.h]);

  const tpl = template && tplImg ? coverRect(tplImg.naturalWidth, tplImg.naturalHeight, geom.w, geom.h, template.fit) : null;
  const activeBgs = bgs.filter((b) => b.enabled && b.url);

  return (
    <div style={{ width: geom.w * geom.scale, height: geom.h * geom.scale, boxShadow: '0 4px 28px rgba(0,0,0,0.5)' }}>
      <Stage
        ref={stageRef}
        width={geom.w * geom.scale}
        height={geom.h * geom.scale}
        scaleX={geom.scale}
        scaleY={geom.scale}
        onMouseDown={(e) => {
          if (e.target === e.target.getStage()) props.onSelect(null);
        }}
      >
        <Layer imageSmoothingEnabled imageSmoothingQuality="high">
          {/* Fundo branco base */}
          <Rect x={0} y={0} width={geom.w} height={geom.h} fill="#ffffff" listening={false} />
          {/* Modelo: se tiver cabeçalho/rodapé detectados, fixa no topo e rodapé sem esticar */}
          {tplImg && geom.contentY > 0 && geom.contentY + geom.contentH < geom.h ? (
            <>
              <KImage
                image={tplImg}
                x={0}
                y={0}
                width={geom.w}
                height={geom.contentY}
                crop={{ x: 0, y: 0, width: tplImg.naturalWidth, height: Math.min(tplImg.naturalHeight, geom.contentY) }}
                listening={false}
              />
              <KImage
                image={tplImg}
                x={0}
                y={geom.contentY + geom.contentH}
                width={geom.w}
                height={geom.h - (geom.contentY + geom.contentH)}
                crop={{
                  x: 0,
                  y: Math.max(0, tplImg.naturalHeight - (geom.h - (geom.contentY + geom.contentH))),
                  width: tplImg.naturalWidth,
                  height: Math.min(tplImg.naturalHeight, geom.h - (geom.contentY + geom.contentH)),
                }}
                listening={false}
              />
            </>
          ) : tplImg && tpl ? (
            <KImage image={tplImg} x={tpl.x} y={tpl.y} width={tpl.w} height={tpl.h} listening={false} />
          ) : null}
          {/* Backgrounds: clipped to content box, always UNDER product */}
          {activeBgs.map((b, i) => {
            const cell = geom.cells[Math.min(i, geom.cells.length - 1)];
            const img = bgImgs[b.id];
            if (!img || !img.naturalWidth) return null;
            const cw = (b.crop.x1 - b.crop.x0) * img.naturalWidth;
            const ch = (b.crop.y1 - b.crop.y0) * img.naturalHeight;
            return (
              <Group
                key={b.id}
                clipX={cell.x} clipY={cell.y} clipWidth={cell.w} clipHeight={cell.h}
              >
                <KImage
                  ref={(n) => { nodeRefs.current[b.id] = n; }}
                  image={img}
                  x={b.x ?? cell.x} y={b.y ?? cell.y}
                  scaleX={b.scaleX} scaleY={b.scaleY}
                  rotation={b.rotation}
                  opacity={b.opacity}
                  draggable
                  crop={{
                    x: b.crop.x0 * img.naturalWidth,
                    y: b.crop.y0 * img.naturalHeight,
                    width: Math.max(2, cw),
                    height: Math.max(2, ch),
                  }}
                  onClick={() => props.onSelect(b.id)}
                  onTap={() => props.onSelect(b.id)}
                  onDragEnd={(e) => props.onBgChange(b.id, { x: e.target.x(), y: e.target.y() })}
                  onTransformEnd={(e) => {
                    const n = e.target;
                    props.onBgChange(b.id, {
                      x: n.x(), y: n.y(),
                      scaleX: n.scaleX(), scaleY: n.scaleY(),
                      rotation: n.rotation(),
                    });
                  }}
                />
              </Group>
            );
          })}
          {/* Product cutout: always on top, centered by default */}
          {prodImg && product && (
            <KImage
              ref={(n) => { nodeRefs.current['product'] = n; }}
              image={prodImg}
              x={product.x} y={product.y}
              offsetX={prodImg.naturalWidth / 2} offsetY={prodImg.naturalHeight / 2}
              scaleX={product.scale} scaleY={product.scale}
              rotation={product.rotation}
              draggable
              onClick={() => props.onSelect('product')}
              onTap={() => props.onSelect('product')}
              onDragEnd={(e) => props.onProductChange({ x: e.target.x(), y: e.target.y() })}
              onTransformEnd={(e) => {
                const n = e.target;
                const s = Math.max(0.01, n.scaleX());
                n.scaleX(s); n.scaleY(s);
                props.onProductChange({ x: n.x(), y: n.y(), scale: s, rotation: n.rotation() });
              }}
            />
          )}
          <Transformer
            ref={trRef}
            keepRatio
            rotateEnabled
            enabledAnchors={['top-left', 'top-right', 'bottom-left', 'bottom-right']}
          />
        </Layer>
      </Stage>
    </div>
  );
}
