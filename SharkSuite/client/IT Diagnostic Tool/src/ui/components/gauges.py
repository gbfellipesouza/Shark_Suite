"""Gauges circulares e radiais anti-aliased com Pillow + CTkImage."""

from __future__ import annotations

import math
from typing import Callable

import customtkinter as ctk
from PIL import Image, ImageDraw

from src.ui.theme import DARK_PALETTE, LIGHT_PALETTE, font_family, get_palette, status_color_for_percent


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 255


def _render_ring_pil(
    percent: float,
    active_hex: str,
    track_hex: str,
    size: int = 104,
    stroke: int = 9,
    scale: int = 3,
) -> Image.Image:
    pct = max(0.0, min(100.0, float(percent)))
    px = size * scale
    st = stroke * scale
    pad = st // 2 + 4

    img = Image.new("RGBA", (px, px), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    bbox = [pad, pad, px - pad, px - pad]
    track_rgba = _hex_to_rgb(track_hex)
    active_rgba = _hex_to_rgb(active_hex)

    # Trilha completa
    draw.arc(bbox, start=0, end=360, fill=track_rgba, width=st)

    if pct > 0.5:
        sweep = (pct / 100.0) * 360.0
        start_deg = -90.0
        end_deg = start_deg + sweep
        draw.arc(bbox, start=start_deg, end=end_deg, fill=active_rgba, width=st)

        # Pontas arredondadas nas extremidades do arco
        cx = px / 2.0
        cy = px / 2.0
        radius = (px - 2 * pad) / 2.0
        cap_r = st / 2.0
        for deg in (start_deg, end_deg):
            rad = math.radians(deg)
            x = cx + radius * math.cos(rad)
            y = cy + radius * math.sin(rad)
            draw.ellipse([x - cap_r, y - cap_r, x + cap_r, y + cap_r], fill=active_rgba)

    return img.resize((size, size), Image.Resampling.LANCZOS)


def _render_segmented_arc_pil(
    percent: float,
    active_hex: str,
    track_hex: str,
    width: int = 166,
    height: int = 128,
    num_ticks: int = 28,
    scale: int = 3,
) -> Image.Image:
    pct = max(0.0, min(100.0, float(percent)))
    w_px = width * scale
    h_px = height * scale

    img = Image.new("RGBA", (w_px, h_px), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    cx = w_px / 2.0
    cy = h_px * 0.57
    outer_r = min(w_px, h_px) * 0.45
    inner_r = outer_r * 0.72
    tick_w = max(2, int(2.6 * scale))

    start_angle = 145.0
    total_sweep = 250.0
    active_ticks = int(round((pct / 100.0) * num_ticks))

    track_rgba = _hex_to_rgb(track_hex)
    active_rgba = _hex_to_rgb(active_hex)

    for i in range(num_ticks):
        frac = i / max(1, num_ticks - 1)
        deg = start_angle + frac * total_sweep
        rad = math.radians(deg)
        x1 = cx + inner_r * math.cos(rad)
        y1 = cy + inner_r * math.sin(rad)
        x2 = cx + outer_r * math.cos(rad)
        y2 = cy + outer_r * math.sin(rad)
        color = active_rgba if i < active_ticks else track_rgba
        draw.line([(x1, y1), (x2, y2)], fill=color, width=tick_w)

    return img.resize((width, height), Image.Resampling.LANCZOS)


def _render_health_column_pil(
    score: float,
    track_hex: str,
    width: int = 58,
    height: int = 172,
    scale: int = 3,
) -> Image.Image:
    pct = max(0.0, min(100.0, float(score)))
    w_px = width * scale
    h_px = height * scale
    img = Image.new("RGBA", (w_px, h_px), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    bar_x0 = int(6 * scale)
    bar_x1 = int(24 * scale)
    bar_y0 = int(8 * scale)
    bar_y1 = h_px - int(8 * scale)
    radius = (bar_x1 - bar_x0) // 2

    # Fundo da barra vertical
    draw.rounded_rectangle([bar_x0, bar_y0, bar_x1, bar_y1], radius=radius, fill=_hex_to_rgb(track_hex))

    # Preenchimento proporcional de baixo para cima com cor por faixa
    fill_h = int((bar_y1 - bar_y0) * (pct / 100.0))
    if fill_h > 4:
        fill_top = max(bar_y0, bar_y1 - fill_h)
        if pct >= 75:
            fill_col = _hex_to_rgb("#10B981")
        elif pct >= 50:
            fill_col = _hex_to_rgb("#F59E0B")
        else:
            fill_col = _hex_to_rgb("#EF4444")
        draw.rounded_rectangle([bar_x0, fill_top, bar_x1, bar_y1], radius=radius, fill=fill_col)

    # Régua de marcações à direita
    tick_x0 = bar_x1 + int(8 * scale)
    for idx in range(21):
        y = bar_y0 + (bar_y1 - bar_y0) * (idx / 20.0)
        is_major = idx % 5 == 0
        tick_x1 = tick_x0 + int((12 if is_major else 7) * scale)
        col = _hex_to_rgb("#64748B" if is_major else "#334155")
        draw.line([(tick_x0, y), (tick_x1, y)], fill=col, width=max(1, int(1.3 * scale)))

    return img.resize((width, height), Image.Resampling.LANCZOS)


class CircularGaugeCard(ctk.CTkFrame):
    """Card com gauge circular limpo (inspirado no layout Invexis)."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        title: str,
        value_text: str = "0%",
        percent: float = 0.0,
        subtitle: str = "",
        invert_colors: bool = False,
        size: int = 96,
        **kwargs,
    ) -> None:
        pal = get_palette()
        super().__init__(
            master,
            fg_color=(LIGHT_PALETTE.bg_card, DARK_PALETTE.bg_card),
            border_color=(LIGHT_PALETTE.border, DARK_PALETTE.border),
            border_width=1,
            corner_radius=12,
            **kwargs,
        )
        self._size = size
        self._invert = invert_colors
        self._image_ref: ctk.CTkImage | None = None

        self._ring_wrap = ctk.CTkFrame(self, fg_color="transparent", width=size, height=size)
        self._ring_wrap.pack(pady=(14, 6), padx=14)
        self._ring_wrap.pack_propagate(False)

        self._img_label = ctk.CTkLabel(self._ring_wrap, text="", fg_color="transparent")
        self._img_label.place(relx=0.5, rely=0.5, anchor="center")

        self._val_label = ctk.CTkLabel(
            self._ring_wrap,
            text=value_text,
            font=ctk.CTkFont(family=font_family(), size=19, weight="bold"),
            text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
            fg_color="transparent",
        )
        self._val_label.place(relx=0.5, rely=0.5, anchor="center")

        self._title_label = ctk.CTkLabel(
            self,
            text=title,
            font=ctk.CTkFont(family=font_family(), size=13, weight="bold"),
            text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
        )
        self._title_label.pack(pady=(0, 2), padx=10)

        self._sub_label = ctk.CTkLabel(
            self,
            text=subtitle,
            font=ctk.CTkFont(family=font_family(), size=11),
            text_color=(LIGHT_PALETTE.text_secondary, DARK_PALETTE.text_secondary),
        )
        self._sub_label.pack(pady=(0, 12), padx=10)

        self.update_data(percent=percent, value_text=value_text, subtitle=subtitle, pal=pal)

    def update_data(
        self,
        percent: float,
        value_text: str | None = None,
        subtitle: str | None = None,
        color_override: str | None = None,
        pal=None,
    ) -> None:
        pal = pal or get_palette()
        active_dark = color_override or status_color_for_percent(percent, DARK_PALETTE, invert=self._invert)
        active_light = color_override or status_color_for_percent(percent, LIGHT_PALETTE, invert=self._invert)

        img_light = _render_ring_pil(percent, active_light, LIGHT_PALETTE.gauge_track, size=self._size)
        img_dark = _render_ring_pil(percent, active_dark, DARK_PALETTE.gauge_track, size=self._size)
        self._image_ref = ctk.CTkImage(light_image=img_light, dark_image=img_dark, size=(self._size, self._size))
        self._img_label.configure(image=self._image_ref)

        if value_text is not None:
            self._val_label.configure(text=value_text)
        if subtitle is not None:
            self._sub_label.configure(text=subtitle)


class SegmentedArcGaugeCard(ctk.CTkFrame):
    """Card com arco radial segmentado e botão 'Ver mais >' (inspirado no layout IQON)."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        title: str,
        subtitle: str = "",
        metric_caption: str = "Utilização",
        on_view_more: Callable[[], None] | None = None,
        invert_colors: bool = False,
        **kwargs,
    ) -> None:
        super().__init__(
            master,
            fg_color=(LIGHT_PALETTE.bg_card, DARK_PALETTE.bg_card),
            border_color=(LIGHT_PALETTE.border, DARK_PALETTE.border),
            border_width=1,
            corner_radius=14,
            **kwargs,
        )
        self._invert = invert_colors
        self._image_ref: ctk.CTkImage | None = None

        self.grid_columnconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=0)

        left = ctk.CTkFrame(self, fg_color="transparent")
        left.grid(row=0, column=0, sticky="nsew", padx=(18, 6), pady=16)

        self._title_lbl = ctk.CTkLabel(
            left,
            text=title,
            font=ctk.CTkFont(family=font_family(), size=16, weight="bold"),
            text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
            anchor="w",
        )
        self._title_lbl.pack(anchor="w")

        self._sub_lbl = ctk.CTkLabel(
            left,
            text=subtitle,
            font=ctk.CTkFont(family=font_family(), size=12),
            text_color=(LIGHT_PALETTE.text_secondary, DARK_PALETTE.text_secondary),
            anchor="w",
            justify="left",
            wraplength=170,
        )
        self._sub_lbl.pack(anchor="w", pady=(4, 14))

        if on_view_more is not None:
            self._btn = ctk.CTkButton(
                left,
                text="Ver mais ›",
                width=94,
                height=30,
                corner_radius=8,
                font=ctk.CTkFont(family=font_family(), size=12, weight="bold"),
                fg_color=(LIGHT_PALETTE.bg_card_alt, DARK_PALETTE.bg_card_alt),
                hover_color=(LIGHT_PALETTE.nav_hover_bg, DARK_PALETTE.border),
                text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
                border_color=(LIGHT_PALETTE.border, DARK_PALETTE.border),
                border_width=1,
                command=on_view_more,
            )
            self._btn.pack(anchor="w", side="bottom")

        # Lado direito: arco segmentado + valor central
        right = ctk.CTkFrame(self, fg_color="transparent", width=168, height=130)
        right.grid(row=0, column=1, sticky="e", padx=(4, 16), pady=10)
        right.grid_propagate(False)

        self._arc_lbl = ctk.CTkLabel(right, text="", fg_color="transparent")
        self._arc_lbl.place(relx=0.5, rely=0.5, anchor="center")

        self._val_lbl = ctk.CTkLabel(
            right,
            text="0%",
            font=ctk.CTkFont(family=font_family(), size=26, weight="bold"),
            text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
            fg_color="transparent",
        )
        self._val_lbl.place(relx=0.5, rely=0.54, anchor="center")

        self._cap_lbl = ctk.CTkLabel(
            right,
            text=metric_caption,
            font=ctk.CTkFont(family=font_family(), size=11),
            text_color=(LIGHT_PALETTE.text_secondary, DARK_PALETTE.text_secondary),
            fg_color="transparent",
        )
        self._cap_lbl.place(relx=0.5, rely=0.77, anchor="center")

        self.update_data(0.0, "0%", subtitle, metric_caption)

    def update_data(
        self,
        percent: float,
        value_text: str,
        subtitle: str | None = None,
        metric_caption: str | None = None,
        color_override: str | None = None,
    ) -> None:
        active_dark = color_override or status_color_for_percent(percent, DARK_PALETTE, invert=self._invert)
        active_light = color_override or status_color_for_percent(percent, LIGHT_PALETTE, invert=self._invert)

        img_l = _render_segmented_arc_pil(percent, active_light, LIGHT_PALETTE.gauge_track)
        img_d = _render_segmented_arc_pil(percent, active_dark, DARK_PALETTE.gauge_track)
        self._image_ref = ctk.CTkImage(light_image=img_l, dark_image=img_d, size=(166, 128))
        self._arc_lbl.configure(image=self._image_ref)
        self._val_lbl.configure(text=value_text)
        if subtitle is not None:
            self._sub_lbl.configure(text=subtitle)
        if metric_caption is not None:
            self._cap_lbl.configure(text=metric_caption)


class HealthMeterCard(ctk.CTkFrame):
    """Barra vertical de Saúde Geral do sistema (inspirada no painel IQON)."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        on_open_diagnostics: Callable[[], None] | None = None,
        **kwargs,
    ) -> None:
        super().__init__(
            master,
            fg_color=(LIGHT_PALETTE.bg_card, DARK_PALETTE.bg_card),
            border_color=(LIGHT_PALETTE.border, DARK_PALETTE.border),
            border_width=1,
            corner_radius=14,
            **kwargs,
        )
        self._image_ref: ctk.CTkImage | None = None

        ctk.CTkLabel(
            self,
            text="Saúde",
            font=ctk.CTkFont(family=font_family(), size=14, weight="bold"),
            text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
        ).pack(pady=(16, 6), padx=14)

        self._status_pill = ctk.CTkLabel(
            self,
            text="Excelente",
            corner_radius=10,
            padx=10,
            pady=3,
            font=ctk.CTkFont(family=font_family(), size=11, weight="bold"),
            fg_color=(LIGHT_PALETTE.badge_ok_bg, DARK_PALETTE.badge_ok_bg),
            text_color=(LIGHT_PALETTE.badge_ok_fg, DARK_PALETTE.badge_ok_fg),
        )
        self._status_pill.pack(pady=(0, 10), padx=12)

        mid = ctk.CTkFrame(self, fg_color="transparent")
        mid.pack(expand=True, fill="y", padx=12)

        self._col_lbl = ctk.CTkLabel(mid, text="", fg_color="transparent")
        self._col_lbl.pack(side="left", padx=(4, 4))

        self._score_lbl = ctk.CTkLabel(
            mid,
            text="100%",
            font=ctk.CTkFont(family=font_family(), size=18, weight="bold"),
            text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
        )
        self._score_lbl.pack(side="left", padx=(2, 4))

        if on_open_diagnostics is not None:
            ctk.CTkButton(
                self,
                text="Diagnóstico ›",
                width=110,
                height=28,
                corner_radius=8,
                font=ctk.CTkFont(family=font_family(), size=11, weight="bold"),
                fg_color=(LIGHT_PALETTE.bg_card_alt, DARK_PALETTE.bg_card_alt),
                hover_color=(LIGHT_PALETTE.nav_hover_bg, DARK_PALETTE.border),
                text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
                border_color=(LIGHT_PALETTE.border, DARK_PALETTE.border),
                border_width=1,
                command=on_open_diagnostics,
            ).pack(pady=(8, 14), padx=12)

        self.update_score(100, "Excelente")

    def update_score(self, score: int, status_label: str) -> None:
        img_l = _render_health_column_pil(score, LIGHT_PALETTE.gauge_track)
        img_d = _render_health_column_pil(score, DARK_PALETTE.gauge_track)
        self._image_ref = ctk.CTkImage(light_image=img_l, dark_image=img_d, size=(58, 172))
        self._col_lbl.configure(image=self._image_ref)
        self._score_lbl.configure(text=f"{score}%")

        if score >= 75:
            fg = (LIGHT_PALETTE.badge_ok_bg, DARK_PALETTE.badge_ok_bg)
            tc = (LIGHT_PALETTE.badge_ok_fg, DARK_PALETTE.badge_ok_fg)
        elif score >= 50:
            fg = (LIGHT_PALETTE.badge_warn_bg, DARK_PALETTE.badge_warn_bg)
            tc = (LIGHT_PALETTE.badge_warn_fg, DARK_PALETTE.badge_warn_fg)
        else:
            fg = (LIGHT_PALETTE.badge_crit_bg, DARK_PALETTE.badge_crit_bg)
            tc = (LIGHT_PALETTE.badge_crit_fg, DARK_PALETTE.badge_crit_fg)

        self._status_pill.configure(text=status_label, fg_color=fg, text_color=tc)
