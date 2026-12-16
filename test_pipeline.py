"""Unit and integration tests for pipeline.py."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from pipeline import (
    BackgroundLayer,
    PRESETS,
    batch_process,
    compose_centered,
    compose_edition,
    detect_content_rect,
    export_preset,
    layout_boxes,
    load_template,
    remove_white_bg,
    trim_transparent,
)

ROOT = Path(__file__).resolve().parent
TEMPLATE_PSD = ROOT / "template limpo.psd"
SAMPLE_PRODUCT = ROOT / "WhatsApp Image 2026-09-19 at 16.36.10.jpeg"
SAMPLE_BG1 = ROOT / "WhatsApp Image 2026-09-19 at 16.36.11.jpeg"
SAMPLE_BG2 = ROOT / "WhatsApp Image 2026-09-19 at 16.36.121.jpeg"


class PipelineUnitTests(unittest.TestCase):
    def test_remove_white_bg_preserves_interior_white_with_flood_fill(self) -> None:
        # White canvas with a dark frame and a pure-white interior square
        arr = np.full((60, 60, 4), 255, dtype=np.uint8)
        arr[10:50, 10:50, :3] = 20   # dark product border
        arr[20:40, 20:40, :3] = 255  # interior white label
        img = Image.fromarray(arr, "RGBA")

        cut = remove_white_bg(img, threshold=240, feather=4, flood_fill=True)
        out = np.asarray(cut)

        self.assertEqual(out[0, 0, 3], 0)      # outer white removed
        self.assertEqual(out[15, 15, 3], 255)  # dark frame kept
        self.assertEqual(out[30, 30, 3], 255)  # interior white preserved

    def test_trim_transparent_crops_empty_margins(self) -> None:
        arr = np.zeros((100, 120, 4), dtype=np.uint8)
        arr[25:75, 30:90] = (200, 50, 50, 255)
        trimmed = trim_transparent(Image.fromarray(arr, "RGBA"))
        self.assertEqual(trimmed.size, (60, 50))

    def test_compose_centered_trims_and_handles_negative_offset(self) -> None:
        bg = Image.new("RGBA", (200, 200), (240, 240, 240, 255))
        fg_arr = np.zeros((100, 100, 4), dtype=np.uint8)
        fg_arr[40:60, 40:60] = (255, 0, 0, 255)  # 20x20 red square inside padding
        fg = Image.fromarray(fg_arr, "RGBA")

        composed = compose_centered(bg, fg, fill=0.5, offset=(-90, -90), trim=True)
        self.assertEqual(composed.size, (200, 200))
        # Should not crash on negative offset and should paint red near top-left
        px = np.asarray(composed)[10, 10]
        self.assertGreater(px[0], 200)

    def test_layout_boxes_side_and_stack(self) -> None:
        side = layout_boxes((0, 100, 1000, 800), 2, mode="side", split=0.4)
        self.assertEqual(side, [(0, 100, 400, 800), (400, 100, 600, 800)])
        stack = layout_boxes((0, 100, 1000, 800), 2, mode="stack", split=0.25)
        self.assertEqual(stack, [(0, 100, 1000, 200), (0, 300, 1000, 600)])

    def test_export_presets_exact_sizes(self) -> None:
        base = Image.new("RGBA", (1080, 1350), (100, 120, 140, 255))
        for name, expected_size in PRESETS.items():
            out = export_preset(base, name)
            self.assertEqual(out.size, expected_size, msg=f"preset {name}")

    @unittest.skipUnless(
        TEMPLATE_PSD.exists() and SAMPLE_PRODUCT.exists() and SAMPLE_BG1.exists() and SAMPLE_BG2.exists(),
        "Sample assets not present",
    )
    def test_real_template_and_batch_edition(self) -> None:
        tpl = load_template(TEMPLATE_PSD)
        self.assertEqual(tpl.size, (1080, 1350))
        rect = detect_content_rect(tpl)
        self.assertEqual(rect, (0, 294, 1080, 752))

        composed = compose_edition(
            TEMPLATE_PSD,
            SAMPLE_PRODUCT,
            [SAMPLE_BG1, SAMPLE_BG2],
        )
        self.assertEqual(composed.size, (1080, 1350))

        # Outer white margins are trimmed by default: top row is the dark header, not white
        comp_arr = np.asarray(composed)
        self.assertLess(comp_arr[20, :, :3].mean(), 80)

        with tempfile.TemporaryDirectory() as tmp:
            saved = batch_process(
                template=TEMPLATE_PSD,
                products=[SAMPLE_PRODUCT],
                output_dir=tmp,
                backgrounds=[SAMPLE_BG1, SAMPLE_BG2],
                presets=("portrait_4x5", "post_1x1"),
                fmt="png",
            )
            self.assertEqual(len(saved), 2)
            self.assertEqual(Image.open(saved[0]).size, (1080, 1350))
            self.assertEqual(Image.open(saved[1]).size, (1080, 1080))


if __name__ == "__main__":
    unittest.main()
