"""Desktop GUI for the PSD template pipeline.

Flow: select product image -> white-bg removal (live sliders) ->
optional backgrounds BG 1 + BG 2 shown TOGETHER in a split layout
(side by side or stacked, each cover-filling its own half of the
template content area between header/footer) ->
centered composition on 'template limpo.psd' -> preset resize -> export.

Movement is mouse-driven: pick a drag target under the preview and drag
the picture itself. Dragging a background pans its crop inside its own
half; dragging the product moves the cutout. No X/Y sliders.

Preview is always a downscaled copy; exports re-render from the full-res
composition so there is no generational quality loss. Crops are stored in
relative coordinates and applied to the full-res originals at render time.
"""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

import ttkbootstrap as ttk
from PIL import Image, ImageOps, ImageTk
from ttkbootstrap.constants import BOTH, LEFT, X

from pipeline import (
    PRESET_LABELS,
    PRESETS,
    BackgroundLayer,
    apply_background_layers,
    compose_centered,
    detect_content_rect,
    export_preset,
    for_save,
    fit_scale,
    layout_boxes,
    load_image,
    load_template,
    pan_layer_crop,
    remove_white_bg,
    suggest_filename,
)

BASE_DIR = Path(__file__).resolve().parent
TEMPLATE_PATH = BASE_DIR / "template limpo.psd"
OUTPUT_DIR = BASE_DIR / "output"

PREVIEW_MAX_H = 520  # preview widget height; full-res kept separately
CROP_MAX_W, CROP_MAX_H = 820, 540  # crop-editor display box
MAX_BG_LAYERS = 2
TEMPLATE_RATIO = 1350 / 1080  # h / w, for the 4:5 crop lock


def checkerboard(size: tuple[int, int], cell: int = 24) -> Image.Image:
    """Neutral transparency preview background."""
    w, h = size
    base = Image.new("RGB", size, (200, 200, 200))
    alt = Image.new("RGB", size, (150, 150, 150))
    mask = Image.new("L", size, 0)
    px = mask.load()
    for y in range(h):
        for x in range(w):
            if (x // cell + y // cell) % 2:
                px[x, y] = 255
    base.paste(alt, mask=mask)
    return base


def scrollable(parent: tk.Widget) -> ttk.Frame:
    """Wrap tab content in a vertically scrollable frame.

    Keeps long tabs (Backgrounds) from pushing the Export bar out of the
    window: the tab scrolls internally while Export stays pinned below.
    """
    canvas = tk.Canvas(parent, highlightthickness=0)
    bar = ttk.Scrollbar(parent, orient="vertical", command=canvas.yview)
    inner = ttk.Frame(canvas, padding=8)
    win = canvas.create_window((0, 0), window=inner, anchor="nw")
    canvas.configure(yscrollcommand=bar.set)
    inner.bind("<Configure>",
               lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
    canvas.bind("<Configure>",
                lambda ev: canvas.itemconfig(win, width=ev.width))
    canvas.pack(side=LEFT, fill=BOTH, expand=True)
    bar.pack(side=LEFT, fill="y")

    def _wheel(ev: tk.Event) -> None:
        canvas.yview_scroll(-1 if ev.delta > 0 else 1, "units")

    inner.bind("<Enter>", lambda _e: canvas.bind_all("<MouseWheel>", _wheel))
    inner.bind("<Leave>", lambda _e: canvas.unbind_all("<MouseWheel>"))
    return inner


class CropDialog(tk.Toplevel):
    """Drag-to-crop editor. Works on a display thumbnail but returns a
    relative (0..1) crop box so the caller can apply it to the full-res
    image without quality loss."""

    def __init__(self, master: tk.Widget, image: Image.Image,
                 initial: tuple[float, float, float, float],
                 lock_aspect: float = TEMPLATE_RATIO,
                 lock_text: str = "Lock 4:5 (template ratio)") -> None:
        super().__init__(master)
        self.title("Crop background — drag a rectangle, then Apply")
        self.resizable(False, False)
        self.result: tuple[float, float, float, float] | None = None
        self.full_w, self.full_h = image.convert("RGBA").size
        self.lock_aspect = lock_aspect

        thumb = ImageOps.contain(image.convert("RGB"), (CROP_MAX_W, CROP_MAX_H),
                                 Image.LANCZOS)
        self.disp_w, self.disp_h = thumb.size
        self.photo = ImageTk.PhotoImage(thumb)

        ttk.Label(self, text=("Drag on the image to cut it. The cut fills the whole "
                              "template content area (cropped as needed). Applied to the "
                              "full-resolution file at render time — no quality loss."),
                  wraplength=760).pack(padx=12, pady=(10, 4))
        self.lbl_size = ttk.Label(self, text="")
        self.lbl_size.pack(padx=12)

        self.canvas = tk.Canvas(self, width=self.disp_w, height=self.disp_h,
                                highlightthickness=1, highlightbackground="gray")
        self.canvas.pack(padx=12, pady=8)
        self.canvas.create_image(0, 0, anchor="nw", image=self.photo)

        x0, y0, x1, y1 = initial
        self.rect = [x0 * self.disp_w, y0 * self.disp_h,
                     x1 * self.disp_w, y1 * self.disp_h]
        self._drag_from: tuple[float, float] | None = None
        self._rect_id: int | None = None
        self._draw_rect()

        self.var_lock = tk.BooleanVar(value=True)
        ttk.Checkbutton(self, text=lock_text,
                        variable=self.var_lock).pack()

        btns = ttk.Frame(self)
        btns.pack(pady=10)
        ttk.Button(btns, text="Apply crop", command=self.on_apply,
                   bootstyle="success").pack(side=LEFT, padx=4)
        ttk.Button(btns, text="Use full image", command=self.on_full,
                   bootstyle="secondary").pack(side=LEFT, padx=4)
        ttk.Button(btns, text="Cancel", command=self.destroy).pack(side=LEFT, padx=4)

        self.canvas.bind("<ButtonPress-1>", self.on_press)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_release)
        self.transient(master)
        self.grab_set()

    # -- drawing ------------------------------------------------------
    def _draw_rect(self) -> None:
        if self._rect_id is not None:
            self.canvas.delete(self._rect_id)
        x0, y0, x1, y1 = self.rect
        self._rect_id = self.canvas.create_rectangle(x0, y0, x1, y1,
                                                     outline="#2ecc71", width=2)
        rx0, ry0, rx1, ry1 = self.relative()
        fw = int(abs(rx1 - rx0) * self.full_w)
        fh = int(abs(ry1 - ry0) * self.full_h)
        self.lbl_size.config(text=f"Cut keeps {fw}×{fh} px of the original file.")

    def relative(self) -> tuple[float, float, float, float]:
        x0, y0, x1, y1 = self.rect
        lo_x, hi_x = sorted((min(max(x0, 0), self.disp_w) / self.disp_w,
                             min(max(x1, 0), self.disp_w) / self.disp_w))
        lo_y, hi_y = sorted((min(max(y0, 0), self.disp_h) / self.disp_h,
                             min(max(y1, 0), self.disp_h) / self.disp_h))
        return (lo_x, lo_y, hi_x, hi_y)

    # -- mouse ----------------------------------------------------------
    def on_press(self, ev: tk.Event) -> None:
        self._drag_from = (ev.x, ev.y)
        self.rect = [ev.x, ev.y, ev.x, ev.y]

    def on_drag(self, ev: tk.Event) -> None:
        if self._drag_from is None:
            return
        x0, y0 = self._drag_from
        x1 = min(max(ev.x, 0), self.disp_w)
        y1 = min(max(ev.y, 0), self.disp_h)
        if self.var_lock.get():
            dx = x1 - x0
            dy = abs(dx) * self.lock_aspect
            y1 = y0 + dy if ev.y >= y0 else y0 - dy
            y1 = min(max(y1, 0), self.disp_h)
            # Keep ratio exact after clamping: shrink width to match.
            dx = abs(y1 - y0) / self.lock_aspect
            x1 = x0 + dx if ev.x >= x0 else x0 - dx
            x1 = min(max(x1, 0), self.disp_w)
        self.rect = [x0, y0, x1, y1]
        self._draw_rect()

    def on_release(self, _ev: tk.Event) -> None:
        self._drag_from = None

    # -- actions ----------------------------------------------------------
    def on_apply(self) -> None:
        rx0, ry0, rx1, ry1 = self.relative()
        if rx1 - rx0 < 0.02 or ry1 - ry0 < 0.02:
            messagebox.showwarning("Crop too small",
                                   "Drag a larger rectangle, or use the full image.")
            return
        self.result = (rx0, ry0, rx1, ry1)
        self.destroy()

    def on_full(self) -> None:
        self.result = (0.0, 0.0, 1.0, 1.0)
        self.destroy()


class App(ttk.Window):
    def __init__(self) -> None:
        super().__init__(themename="flatly")
        self.title("Template Pipeline — PSD + bg remover + backgrounds + sizes")
        self.geometry("1180x800")

        # Full-res state (never the thumbnails).
        self.bg: Image.Image | None = None
        self.detected_box: tuple[int, int, int, int] = (0, 0, 1080, 1350)
        self.original: Image.Image | None = None
        self.source_name = ""
        self.composed: Image.Image | None = None  # full-res 1080x1350
        self.photo_ref: ImageTk.PhotoImage | None = None
        self._pending_update: str | None = None
        self._drag_last: tuple[float, float] | None = None
        self._preview_scale: tuple[float, float] | None = None  # composed px per canvas px
        self._last_boxes: list[tuple[int, int, int, int]] = [(0, 0, 1080, 1350)]
        self._last_slots: list[int] = []  # slot idx aligned with _last_boxes

        # Product control vars (offset is mouse-driven state, not sliders).
        self.var_threshold = tk.IntVar(value=240)
        self.var_feather = tk.IntVar(value=8)
        self.var_fill = tk.IntVar(value=85)  # % of content area occupied
        self.var_dx = tk.IntVar(value=0)
        self.var_dy = tk.IntVar(value=0)
        self.var_preset = tk.StringVar(value="portrait_4x5")
        self.var_format = tk.StringVar(value="PNG")
        self.var_checker = tk.BooleanVar(value=False)
        self.var_drag_target = tk.StringVar(value="product")
        self.var_layout = tk.StringVar(value="side")
        self.var_split = tk.IntVar(value=50)  # % of content box for BG 1
        self.var_top_nudge = tk.IntVar(value=0)
        self.var_bot_nudge = tk.IntVar(value=0)

        # Background slots: full-res image + crop + opacity/enable.
        # Size/position are NOT per-slot: every layer fills the same
        # content box; dragging pans the crop inside that fixed frame.
        self.bg_slots: list[dict] = []
        for _ in range(MAX_BG_LAYERS):
            self.bg_slots.append({
                "image": None,
                "name": "",
                "crop": (0.0, 0.0, 1.0, 1.0),
                "var_fit": tk.StringVar(value="fill"),  # "fill" crop vs "fit" whole
                "var_zoom": tk.IntVar(value=100),  # detail magnification % (100-300)
                "var_rotate": tk.IntVar(value=0),  # 0/90/180/270 orientation
                "var_opacity": tk.IntVar(value=100),   # %
                "var_enabled": tk.BooleanVar(value=True),
                "lbl": None,  # slot title label, set during layout
            })
        self.drag_radios: dict[str, ttk.Radiobutton] = {}

        self._build_layout()
        self._load_template()

    # -- layout ---------------------------------------------------------
    def _build_layout(self) -> None:
        root = ttk.Frame(self, padding=12)
        root.pack(fill=BOTH, expand=True)

        left = ttk.Frame(root, width=360)
        left.pack(side=LEFT, fill="y", padx=(0, 12))
        left.pack_propagate(False)

        nb = ttk.Notebook(left)
        nb.pack(fill=BOTH, expand=True)

        tab_prod_outer = ttk.Frame(nb)
        tab_bg_outer = ttk.Frame(nb)
        nb.add(tab_prod_outer, text="Product")
        nb.add(tab_bg_outer, text="Backgrounds")
        # Scrollable so long tabs can't push the Export bar out of view.
        tab_prod = scrollable(tab_prod_outer)
        tab_bg = scrollable(tab_bg_outer)

        self._build_product_tab(tab_prod)
        self._build_bg_tab(tab_bg)
        self._build_export_bar(left)

        # Right: drag-to-move preview canvas.
        right = ttk.Labelframe(root, text="Preview — drag the picture to move it",
                               padding=10)
        right.pack(side=LEFT, fill=BOTH, expand=True)

        target_bar = ttk.Frame(right)
        target_bar.pack(pady=(0, 6))
        ttk.Label(target_bar, text="Drag moves:").pack(side=LEFT, padx=(0, 6))
        self.drag_radios["product"] = ttk.Radiobutton(
            target_bar, text="Product", value="product",
            variable=self.var_drag_target)
        self.drag_radios["product"].pack(side=LEFT, padx=4)
        for i in range(MAX_BG_LAYERS):
            key = f"bg{i + 1}"
            self.drag_radios[key] = ttk.Radiobutton(
                target_bar, text=f"BG {i + 1}", value=key,
                variable=self.var_drag_target, state="disabled")
            self.drag_radios[key].pack(side=LEFT, padx=4)

        canvas_wrap = ttk.Frame(right)
        canvas_wrap.pack(fill=BOTH, expand=True)
        self.canvas = tk.Canvas(canvas_wrap, highlightthickness=0, cursor="fleur",
                                background="#e8e8e8")
        self.canvas.pack(expand=True)
        self.canvas.bind("<ButtonPress-1>", self.on_drag_start)
        self.canvas.bind("<B1-Motion>", self.on_drag_move)
        self.canvas.bind("<ButtonRelease-1>", self.on_drag_end)
        self.lbl_empty = ttk.Label(canvas_wrap, text="Select an image to begin.")

    def _build_product_tab(self, parent) -> None:
        ttk.Label(parent, text="1 · Source image",
                  font=("Segoe UI", 11, "bold")).pack(anchor="w")
        ttk.Button(parent, text="Select image…", command=self.on_select,
                   bootstyle="primary").pack(fill=X, pady=(6, 4))
        self.lbl_file = ttk.Label(parent, text="No image selected", wraplength=320)
        self.lbl_file.pack(anchor="w", pady=(0, 8))

        ttk.Label(parent, text="2 · Background removal (white → transparent)",
                  font=("Segoe UI", 11, "bold")).pack(anchor="w")
        self._slider(parent, "White threshold", self.var_threshold, 200, 255)
        self._slider(parent, "Edge feather", self.var_feather, 0, 20)
        ttk.Checkbutton(parent, text="Preview cutout on checkerboard",
                        variable=self.var_checker,
                        command=self.schedule_update).pack(anchor="w", pady=(0, 8))

        ttk.Label(parent, text="3 · Size on template",
                  font=("Segoe UI", 11, "bold")).pack(anchor="w")
        self._slider(parent, "Size (% of content area)", self.var_fill, 20, 100)
        ttk.Label(parent, wraplength=320,
                  text="Tip: select “Product” above the preview and drag the "
                       "picture itself to move it.").pack(anchor="w", pady=(4, 0))

    def _build_bg_tab(self, parent) -> None:
        ttk.Label(parent, wraplength=320,
                  text="Two optional images behind the product. No bg removal. "
                       "Both stay TOGETHER on screen — each fills its own half, "
                       "never covering the other — and always UNDER the product.").pack(
            anchor="w", pady=(0, 6))

        lay = ttk.Labelframe(parent, text="Layout: BG 1 + BG 2 together", padding=8)
        lay.pack(fill=X, pady=(0, 8))
        ttk.Radiobutton(lay, text="↔ Side by side (BG 1 | BG 2)", value="side",
                        variable=self.var_layout,
                        command=self._on_layout_change).pack(anchor="w")
        ttk.Radiobutton(lay, text="↕ Stacked (BG 1 over BG 2)", value="stack",
                        variable=self.var_layout,
                        command=self._on_layout_change).pack(anchor="w")
        self._slider(lay, "Split position (% for BG 1)", self.var_split, 20, 80)

        area = ttk.Labelframe(parent, text="Content area (template offsets)",
                              padding=8)
        area.pack(fill=X, pady=(0, 8))
        self.lbl_area = ttk.Label(area, text="Detecting from template…",
                                  wraplength=300)
        self.lbl_area.pack(anchor="w", pady=(0, 4))
        nudge = ttk.Frame(area)
        nudge.pack(fill=X)
        ttk.Label(nudge, text="Top ±").pack(side=LEFT)
        self.spin_top = ttk.Spinbox(nudge, from_=-100, to=100, width=5,
                                    textvariable=self.var_top_nudge,
                                    command=self.schedule_update)
        self.spin_top.pack(side=LEFT, padx=(2, 10))
        ttk.Label(nudge, text="Bottom ±").pack(side=LEFT)
        self.spin_bot = ttk.Spinbox(nudge, from_=-100, to=100, width=5,
                                    textvariable=self.var_bot_nudge,
                                    command=self.schedule_update)
        self.spin_bot.pack(side=LEFT, padx=(2, 0))
        for spin in (self.spin_top, self.spin_bot):
            spin.bind("<Return>", lambda _e: self.schedule_update())
            spin.bind("<FocusOut>", lambda _e: self.schedule_update())

        for i in range(MAX_BG_LAYERS):
            self._build_bg_slot(parent, i)
        ttk.Button(parent, text="⇅ Swap BG order", command=self.on_swap_bg,
                   bootstyle="secondary").pack(fill=X, pady=(8, 0))

    def _build_bg_slot(self, parent, idx: int) -> None:
        slot = self.bg_slots[idx]
        box = ttk.Labelframe(parent, text=f"Background {idx + 1} (behind product)",
                             padding=8)
        box.pack(fill=X, pady=(0, 8))
        slot["lbl"] = ttk.Label(box, text="Empty — no image", wraplength=300)
        slot["lbl"].pack(anchor="w", pady=(0, 4))

        row = ttk.Frame(box)
        row.pack(fill=X, pady=(0, 4))
        ttk.Button(row, text="Select…", command=lambda: self.on_select_bg(idx),
                   bootstyle="primary").pack(side=LEFT, expand=True, fill=X,
                                             padx=(0, 2))
        ttk.Button(row, text="Crop…", command=lambda: self.on_edit_crop(idx),
                   bootstyle="secondary").pack(side=LEFT, expand=True, fill=X,
                                               padx=(2, 2))
        ttk.Button(row, text="Clear", command=lambda: self.on_clear_bg(idx),
                   bootstyle="secondary").pack(side=LEFT, expand=True, fill=X,
                                               padx=(2, 0))

        self._slider(box, "Blend opacity (%)", slot["var_opacity"], 10, 100)
        ttk.Checkbutton(box, text="Show this background",
                        variable=slot["var_enabled"],
                        command=self.schedule_update).pack(anchor="w")
        size_row = ttk.Frame(box)
        size_row.pack(fill=X, pady=(4, 0))
        ttk.Radiobutton(size_row, text="Fill half (crop edges)", value="fill",
                        variable=slot["var_fit"],
                        command=self.schedule_update).pack(side=LEFT, padx=(0, 8))
        ttk.Radiobutton(size_row, text="Fit whole image", value="fit",
                        variable=slot["var_fit"],
                        command=self.schedule_update).pack(side=LEFT)
        rot_row = ttk.Frame(box)
        rot_row.pack(fill=X, pady=(4, 0))
        ttk.Label(rot_row, text="Rotate:").pack(side=LEFT, padx=(0, 4))
        for deg in (0, 90, 180, 270):
            ttk.Radiobutton(rot_row, text=f"{deg}°", value=deg,
                            variable=slot["var_rotate"],
                            command=self.schedule_update).pack(side=LEFT, padx=2)
        self._slider(box, "Detail zoom (% — enlarges dense drawings)",
                     slot["var_zoom"], 100, 300)
        ttk.Label(box, wraplength=300, font=("Segoe UI", 8),
                  text="Moves with the mouse: select “BG %d” above the preview, "
                       "then drag the picture (pans inside its own half)." % (idx + 1)
                  ).pack(anchor="w", pady=(4, 0))

    def _build_export_bar(self, parent) -> None:
        bar = ttk.Labelframe(parent, text="Export size (re-rendered full-res)",
                             padding=8)
        bar.pack(fill=X, pady=(8, 0))
        for key, label in PRESET_LABELS.items():
            ttk.Radiobutton(bar, text=f"{label}  [{PRESETS[key][0]}x{PRESETS[key][1]}]",
                            value=key, variable=self.var_preset,
                            command=self.schedule_update).pack(anchor="w")
        fmt_row = ttk.Frame(bar)
        fmt_row.pack(fill=X, pady=(8, 4))
        ttk.Label(fmt_row, text="Format:").pack(side=LEFT)
        ttk.Radiobutton(fmt_row, text="PNG", value="PNG",
                        variable=self.var_format).pack(side=LEFT, padx=6)
        ttk.Radiobutton(fmt_row, text="JPG", value="JPG",
                        variable=self.var_format).pack(side=LEFT)

        btn_row = ttk.Frame(bar)
        btn_row.pack(fill=X, pady=(4, 0))
        ttk.Button(btn_row, text="Export…", command=self.on_export,
                   bootstyle="success").pack(side=LEFT, expand=True, fill=X,
                                             padx=(0, 4))
        ttk.Button(btn_row, text="Reset", command=self.on_reset,
                   bootstyle="secondary").pack(side=LEFT, expand=True, fill=X,
                                               padx=(4, 0))
        self.lbl_status = ttk.Label(bar, text="Preview is scaled; export is full-res.",
                                    wraplength=320, bootstyle="secondary")
        self.lbl_status.pack(anchor="w", pady=(8, 0))

    def _slider(self, parent, text, var, frm, to) -> None:
        ttk.Label(parent, text=text).pack(anchor="w")
        ttk.Scale(parent, from_=frm, to=to, variable=var,
                  command=lambda _e: self.schedule_update()).pack(fill=X, pady=(0, 6))

    # -- data -----------------------------------------------------------
    def _load_template(self) -> None:
        try:
            self.bg = load_template(TEMPLATE_PATH)
        except FileNotFoundError:
            messagebox.showerror("Template missing",
                                 f"Could not find:\n{TEMPLATE_PATH}\n"
                                 "Keep 'template limpo.psd' next to app.py.")
            self.bg = None
            return
        except Exception as exc:  # noqa: BLE001 — show any PSD decode error
            messagebox.showerror("Template error", f"Failed to read PSD:\n{exc}")
            self.bg = None
            return
        self.detected_box = detect_content_rect(self.bg)
        self._refresh_area_label()

    def _refresh_area_label(self) -> None:
        _x, t, w, h = self.detected_box
        self.lbl_area.config(
            text=f"Auto-detected white area between header/footer: "
                 f"y {t}–{t + h} ({w}×{h} px). "
                 f"Both backgrounds fill exactly this — header/footer untouched.")

    def content_box(self) -> tuple[int, int, int, int]:
        """Detected content rect (x, y, w, h) plus manual top/bottom nudges (px)."""
        if self.bg is None:
            return (0, 0, 1080, 1350)
        x, y, w, h = self.detected_box
        t = min(max(y + self.var_top_nudge.get(), 0), self.bg.height - 10)
        b = min(max(y + h + self.var_bot_nudge.get(), t + 10), self.bg.height)
        return (x, t, w, b - t)

    def on_select(self) -> None:
        path = filedialog.askopenfilename(
            title="Select product image",
            filetypes=[("Images", "*.jpg *.jpeg *.png *.webp *.bmp *.tiff"),
                       ("All files", "*.*")],
        )
        if not path:
            return
        try:
            self.original = load_image(path)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Load error", f"Could not open image:\n{exc}")
            return
        self.source_name = Path(path).name
        self.lbl_file.config(text=self.source_name)
        self.schedule_update()

    def on_reset(self) -> None:
        self.var_threshold.set(240)
        self.var_feather.set(8)
        self.var_fill.set(85)
        self.var_dx.set(0)
        self.var_dy.set(0)
        self.var_preset.set("portrait_4x5")
        self.var_top_nudge.set(0)
        self.var_bot_nudge.set(0)
        self.schedule_update()

    # -- backgrounds ------------------------------------------------------
    @staticmethod
    def _img_types():
        return [("Images", "*.jpg *.jpeg *.png *.webp *.bmp *.tiff"),
                ("All files", "*.*")]

    def on_select_bg(self, idx: int) -> None:
        path = filedialog.askopenfilename(title=f"Select background {idx + 1}",
                                          filetypes=self._img_types())
        if not path:
            return
        try:
            img = load_image(path)  # full-res kept; NO bg removal
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Load error", f"Could not open image:\n{exc}")
            return
        slot = self.bg_slots[idx]
        slot["image"] = img
        slot["name"] = Path(path).name
        slot["crop"] = (0.0, 0.0, 1.0, 1.0)
        slot["var_enabled"].set(True)
        self._refresh_slot_label(idx)
        self.schedule_update()
        # Per flow: crop/resize window opens right after selection.
        self.on_edit_crop(idx)

    def on_edit_crop(self, idx: int) -> None:
        slot = self.bg_slots[idx]
        if slot["image"] is None:
            messagebox.showinfo("No image", f"Select background {idx + 1} first.")
            return
        cell = self._slot_cell(idx)
        if cell is not None:
            _cx, _cy, cell_w, cell_h = cell
        else:  # inactive (shouldn't happen) — fall back to content box
            _cx, _cy, cell_w, cell_h = self.content_box()
        dlg = CropDialog(self, slot["image"], slot["crop"],
                         lock_aspect=cell_w / max(1, cell_h),
                         lock_text=f"Lock cell ratio ({cell_w}×{cell_h})")
        self.wait_window(dlg)
        if dlg.result is not None:
            slot["crop"] = dlg.result
            self._refresh_slot_label(idx)
            self.schedule_update()

    def on_clear_bg(self, idx: int) -> None:
        slot = self.bg_slots[idx]
        slot["image"] = None
        slot["name"] = ""
        slot["crop"] = (0.0, 0.0, 1.0, 1.0)
        if self.var_drag_target.get() == f"bg{idx + 1}":
            self.var_drag_target.set("product")
        self._refresh_slot_label(idx)
        self.schedule_update()

    def on_swap_bg(self) -> None:
        a, b = self.bg_slots
        for key in ("image", "name", "crop"):
            a[key], b[key] = b[key], a[key]
        for key in ("var_fit", "var_zoom", "var_rotate"):
            va, vb = a[key].get(), b[key].get()
            a[key].set(vb)
            b[key].set(va)
        oa, ob = a["var_opacity"].get(), b["var_opacity"].get()
        a["var_opacity"].set(ob)
        b["var_opacity"].set(oa)
        ea, eb = a["var_enabled"].get(), b["var_enabled"].get()
        a["var_enabled"].set(eb)
        b["var_enabled"].set(ea)
        self._refresh_slot_label(0)
        self._refresh_slot_label(1)
        self.schedule_update()

    def _refresh_slot_label(self, idx: int) -> None:
        slot = self.bg_slots[idx]
        key = f"bg{idx + 1}"
        if slot["image"] is None:
            slot["lbl"].config(text="Empty — no image")
            self.drag_radios[key].config(state="disabled")
            return
        w, h = slot["image"].size
        x0, y0, x1, y1 = slot["crop"]
        cw, ch = int((x1 - x0) * w), int((y1 - y0) * h)
        cell = self._slot_cell(idx)
        if cell is None:
            where = "hidden"
        else:
            _cx, _cy, cell_w, cell_h = cell
            act = self._active_slots()
            if len(act) <= 1:
                where = f"fills whole content area ({cell_w}×{cell_h})"
            elif self.var_layout.get() == "side":
                side = "left" if act[0][0] == idx else "right"
                where = f"fills {side} half ({cell_w}×{cell_h})"
            else:
                half = "top" if act[0][0] == idx else "bottom"
                where = f"fills {half} half ({cell_w}×{cell_h})"
        how = ("whole image visible" if slot["var_fit"].get() == "fit"
               else "cropped to cell")
        zoom_pct = slot["var_zoom"].get()
        if zoom_pct > 100:
            how += f", zoom {zoom_pct}%"
        rot = slot["var_rotate"].get() % 360
        if rot:
            how += f", rotated {rot}°"
        if cell is not None and slot["var_fit"].get() == "fit":
            _cx, _cy, cell_w2, cell_h2 = cell
            pct = fit_scale(cw, ch, rot, cell_w2, cell_h2) * 100
            how += f" (fits at {pct:.0f}%)"
        slot["lbl"].config(text=f"{slot['name']} ({w}×{h}, cut {cw}×{ch}) → "
                                f"{where}, {how}")
        self.drag_radios[key].config(
            state="normal" if slot["var_enabled"].get() else "disabled")
        if not slot["var_enabled"].get() and self.var_drag_target.get() == key:
            self.var_drag_target.set("product")

    def _active_slots(self) -> list[tuple[int, BackgroundLayer]]:
        """(slot_idx, layer) for slots with an enabled image, in slot order."""
        out = []
        for idx, slot in enumerate(self.bg_slots):
            if slot["image"] is None or not slot["var_enabled"].get():
                continue
            out.append((idx, BackgroundLayer(
                image=slot["image"],
                crop=slot["crop"],
                fit=slot["var_fit"].get(),
                zoom=slot["var_zoom"].get() / 100.0,
                rotate=slot["var_rotate"].get(),
                opacity=slot["var_opacity"].get() / 100.0,
                enabled=True,
                name=slot["name"],
            )))
        return out

    def _layout_cells(self) -> tuple[list[int], list[tuple[int, int, int, int]]]:
        """Active slot indices + their layout cells (content box split)."""
        act = self._active_slots()
        box = self.content_box()
        cells = layout_boxes(box, max(1, len(act)),
                             mode=self.var_layout.get(),
                             split=self.var_split.get() / 100.0)
        return [i for i, _ in act], cells

    def _slot_cell(self, idx: int) -> tuple[int, int, int, int] | None:
        """Current layout cell for a slot (None when inactive)."""
        slots, cells = self._layout_cells()
        if idx not in slots:
            return None
        return cells[slots.index(idx)]

    def _on_layout_change(self) -> None:
        self._refresh_slot_label(0)
        self._refresh_slot_label(1)
        self.schedule_update()

    # -- mouse drag-to-move -------------------------------------------------
    def on_drag_start(self, ev: tk.Event) -> None:
        if self.var_checker.get():
            self.lbl_status.config(text="Drag is off in checkerboard preview.")
            return
        if self.composed is None:
            return
        self._drag_last = (ev.x, ev.y)

    def on_drag_move(self, ev: tk.Event) -> None:
        if self._drag_last is None or self._preview_scale is None:
            return
        if self.composed is None:
            self._drag_last = None
            return
        lx, ly = self._drag_last
        self._drag_last = (ev.x, ev.y)
        sx, sy = self._preview_scale
        dx_c, dy_c = (ev.x - lx) * sx, (ev.y - ly) * sy  # canvas → full-res px
        target = self.var_drag_target.get()
        if target == "product":
            if self.original is None:
                self.lbl_status.config(text="Select the product image first.")
                return
            self.var_dx.set(self.var_dx.get() + int(round(dx_c)))
            self.var_dy.set(self.var_dy.get() + int(round(dy_c)))
        elif target.startswith("bg"):
            idx = int(target[2:]) - 1
            slot = self.bg_slots[idx]
            if slot["image"] is None or idx not in self._last_slots:
                return
            _cx, _cy, cw, ch = self._last_boxes[self._last_slots.index(idx)]
            # Zoom-aware pan: magnified content moves fewer crop units per px,
            # so drag speed feels the same at any zoom.
            z = max(1.0, slot["var_zoom"].get() / 100.0)
            slot["crop"] = pan_layer_crop(slot["crop"], dx_c / (cw * z),
                                          dy_c / (ch * z))
            self._refresh_slot_label(idx)
        else:
            return
        self.schedule_update()

    def on_drag_end(self, _ev: tk.Event) -> None:
        self._drag_last = None
        if self._pending_update is not None:
            self.after_cancel(self._pending_update)
            self._pending_update = None
            self._update()

    # -- render ---------------------------------------------------------
    def schedule_update(self) -> None:
        if self._pending_update is None:
            self._pending_update = self.after(120, self._update)

    def _update(self) -> None:
        self._pending_update = None
        if self.bg is None:
            return
        try:
            box = self.content_box()
            act = self._active_slots()
            self._last_slots = [i for i, _ in act]
            self._last_boxes = layout_boxes(
                box, max(1, len(act)),
                mode=self.var_layout.get(), split=self.var_split.get() / 100.0)
            layers = [layer for _, layer in act]
            # Order is structural: template → backgrounds → product on top.
            base = apply_background_layers(self.bg, layers, self._last_boxes)
            if self.original is not None:
                cutout = remove_white_bg(
                    self.original,
                    threshold=self.var_threshold.get(),
                    feather=self.var_feather.get(),
                )
                self.composed = compose_centered(
                    base, cutout,
                    fill=self.var_fill.get() / 100.0,
                    offset=(self.var_dx.get(), self.var_dy.get()),
                    box=box,
                )
            else:
                self.composed = base

            preset = self.var_preset.get()
            out = export_preset(self.composed, preset)

            if self.var_checker.get() and self.original is not None:
                # Cutout diagnostic only (backgrounds hidden here by design).
                cutout = remove_white_bg(
                    self.original,
                    threshold=self.var_threshold.get(),
                    feather=self.var_feather.get(),
                )
                target = PRESETS[preset]
                fitted = ImageOps.contain(cutout, target, Image.LANCZOS)
                board = checkerboard(target).convert("RGBA")
                x = (target[0] - fitted.width) // 2
                y = (target[1] - fitted.height) // 2
                board.alpha_composite(fitted, (x, y))
                out = board

            self._show_preview(out)
            w, h = PRESETS[preset]
            n_bg = len(self._active_slots())
            bg_note = f" +{n_bg} bg" if n_bg else ""
            self.lbl_status.config(
                text=f"Export will be {w}x{h}{bg_note} ({self.var_format.get()}) — full-res.")
        except Exception as exc:  # noqa: BLE001
            self.lbl_status.config(text=f"Render error: {exc}")

    def _show_preview(self, img: Image.Image) -> None:
        scale = min(1.0, PREVIEW_MAX_H / img.height)
        pw, ph = max(1, int(img.width * scale)), max(1, int(img.height * scale))
        thumb = img.resize((pw, ph), Image.LANCZOS)
        self.photo_ref = ImageTk.PhotoImage(thumb.convert("RGBA"))
        # Canvas exactly the thumbnail size so canvas px map 1:1 to display.
        self.canvas.config(width=pw, height=ph)
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, anchor="nw", image=self.photo_ref)
        if hasattr(self, "lbl_empty"):
            self.lbl_empty.destroy()
            del self.lbl_empty
        self._preview_scale = (img.width / pw, img.height / ph)

    # -- export ---------------------------------------------------------
    def on_export(self) -> None:
        if self.composed is None:
            messagebox.showwarning("Nothing to export", "Select an image first.")
            return
        preset = self.var_preset.get()
        fmt = self.var_format.get()
        ext = "png" if fmt == "PNG" else "jpg"
        OUTPUT_DIR.mkdir(exist_ok=True)
        base_name = self.source_name
        if not base_name:
            act = self._active_slots()
            base_name = act[0][1].name if act else "composition"
        if self._active_slots():
            base_name = f"{Path(base_name).stem}_bg"
        else:
            base_name = Path(base_name).stem
        initial = suggest_filename(base_name, preset, ext)
        path = filedialog.asksaveasfilename(
            title="Save export",
            initialdir=str(OUTPUT_DIR),
            initialfile=initial,
            defaultextension=f".{ext}",
            filetypes=[(fmt, f"*.{ext}")],
        )
        if not path:
            return
        try:
            # Re-render from FULL-RES composition (never from the thumbnail).
            out = export_preset(self.composed, preset)
            out = for_save(out, fmt)
            save_kw: dict = {"quality": 95} if fmt == "JPG" else {}
            out.save(path, **save_kw)
            self.lbl_status.config(text=f"Saved {Path(path).name} ({out.size[0]}x{out.size[1]})")
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Export error", f"Could not save:\n{exc}")


if __name__ == "__main__":
    App().mainloop()
