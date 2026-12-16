import type { PresetKey } from './types';

// Presets exclusivos do Instagram (tamanho real de exportação).
export const PRESETS: Record<PresetKey, { w: number; h: number; label: string }> = {
  portrait_4x5: { w: 1080, h: 1350, label: 'Post Retrato 4:5 (1080×1350)' },
  post_1x1: { w: 1080, h: 1080, label: 'Post Quadrado 1:1 (1080×1080)' },
  reels_9x16_full: { w: 1080, h: 1920, label: 'Stories / Reels 9:16 (1080×1920)' },
};

export function presetSize(key: PresetKey): { w: number; h: number } {
  return { w: PRESETS[key].w, h: PRESETS[key].h };
}
