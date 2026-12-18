"""Cards, badges, especificações e linhas de métricas reutilizáveis."""

from __future__ import annotations

import customtkinter as ctk

from src.ui.theme import DARK_PALETTE, LIGHT_PALETTE, font_family


def create_card(master: ctk.CTkBaseClass, **kwargs) -> ctk.CTkFrame:
    """Cria um card padrão com borda sutil e cantos arredondados."""
    return ctk.CTkFrame(
        master,
        fg_color=(LIGHT_PALETTE.bg_card, DARK_PALETTE.bg_card),
        border_color=(LIGHT_PALETTE.border, DARK_PALETTE.border),
        border_width=1,
        corner_radius=14,
        **kwargs,
    )


class StatusBadge(ctk.CTkLabel):
    """Pílula de status semântica (ok, warning, critical, info)."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        text: str,
        variant: str = "ok",
        **kwargs,
    ) -> None:
        super().__init__(
            master,
            text=text,
            corner_radius=10,
            padx=10,
            pady=2,
            font=ctk.CTkFont(family=font_family(), size=11, weight="bold"),
            **kwargs,
        )
        self.set_variant(variant, text)

    def set_variant(self, variant: str, text: str | None = None) -> None:
        mapping = {
            "ok": ((LIGHT_PALETTE.badge_ok_bg, DARK_PALETTE.badge_ok_bg), (LIGHT_PALETTE.badge_ok_fg, DARK_PALETTE.badge_ok_fg)),
            "warning": ((LIGHT_PALETTE.badge_warn_bg, DARK_PALETTE.badge_warn_bg), (LIGHT_PALETTE.badge_warn_fg, DARK_PALETTE.badge_warn_fg)),
            "critical": ((LIGHT_PALETTE.badge_crit_bg, DARK_PALETTE.badge_crit_bg), (LIGHT_PALETTE.badge_crit_fg, DARK_PALETTE.badge_crit_fg)),
            "info": ((LIGHT_PALETTE.badge_info_bg, DARK_PALETTE.badge_info_bg), (LIGHT_PALETTE.badge_info_fg, DARK_PALETTE.badge_info_fg)),
        }
        fg, tc = mapping.get(variant, mapping["info"])
        opts = {"fg_color": fg, "text_color": tc}
        if text is not None:
            opts["text"] = text
        self.configure(**opts)


class SpecItem(ctk.CTkFrame):
    """Item de especificação técnica com ícone colorido à esquerda (estilo Invexis)."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        icon: str,
        label: str,
        value: str,
        accent_bg: tuple[str, str] | None = None,
        accent_fg: tuple[str, str] | None = None,
        **kwargs,
    ) -> None:
        super().__init__(
            master,
            fg_color=(LIGHT_PALETTE.bg_card_alt, DARK_PALETTE.bg_card_alt),
            border_color=(LIGHT_PALETTE.border, DARK_PALETTE.border),
            border_width=1,
            corner_radius=10,
            **kwargs,
        )
        bg = accent_bg or (LIGHT_PALETTE.badge_ok_bg, DARK_PALETTE.badge_ok_bg)
        fg = accent_fg or (LIGHT_PALETTE.badge_ok_fg, DARK_PALETTE.badge_ok_fg)

        icon_box = ctk.CTkLabel(
            self,
            text=icon,
            width=32,
            height=32,
            corner_radius=8,
            fg_color=bg,
            text_color=fg,
            font=ctk.CTkFont(family=font_family(), size=14, weight="bold"),
        )
        icon_box.pack(side="left", padx=(10, 10), pady=10)

        text_box = ctk.CTkFrame(self, fg_color="transparent")
        text_box.pack(side="left", fill="both", expand=True, padx=(0, 10), pady=8)

        ctk.CTkLabel(
            text_box,
            text=label,
            font=ctk.CTkFont(family=font_family(), size=11),
            text_color=(LIGHT_PALETTE.text_secondary, DARK_PALETTE.text_secondary),
            anchor="w",
        ).pack(anchor="w")

        self._val_lbl = ctk.CTkLabel(
            text_box,
            text=value,
            font=ctk.CTkFont(family=font_family(), size=12, weight="bold"),
            text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
            anchor="w",
            justify="left",
            wraplength=240,
        )
        self._val_lbl.pack(anchor="w")

    def set_value(self, value: str) -> None:
        self._val_lbl.configure(text=value)


class MetricBarRow(ctk.CTkFrame):
    """Linha de métrica com barra de progresso colorida e detalhes."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        title: str,
        right_text: str,
        percent: float,
        subtitle: str = "",
        **kwargs,
    ) -> None:
        super().__init__(master, fg_color="transparent", **kwargs)

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x")

        ctk.CTkLabel(
            top,
            text=title,
            font=ctk.CTkFont(family=font_family(), size=12, weight="bold"),
            text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
        ).pack(side="left")

        ctk.CTkLabel(
            top,
            text=right_text,
            font=ctk.CTkFont(family=font_family(), size=12, weight="bold"),
            text_color=(LIGHT_PALETTE.text_secondary, DARK_PALETTE.text_secondary),
        ).pack(side="right")

        bar_color = (
            (LIGHT_PALETTE.red, DARK_PALETTE.red)
            if percent >= 90
            else (
                (LIGHT_PALETTE.amber, DARK_PALETTE.amber)
                if percent >= 75
                else (LIGHT_PALETTE.accent, DARK_PALETTE.accent)
            )
        )
        bar = ctk.CTkProgressBar(
            self,
            height=8,
            corner_radius=4,
            fg_color=(LIGHT_PALETTE.gauge_track, DARK_PALETTE.gauge_track),
            progress_color=bar_color,
        )
        bar.pack(fill="x", pady=(5, 2))
        bar.set(max(0.0, min(1.0, percent / 100.0)))

        if subtitle:
            ctk.CTkLabel(
                self,
                text=subtitle,
                font=ctk.CTkFont(family=font_family(), size=11),
                text_color=(LIGHT_PALETTE.text_muted, DARK_PALETTE.text_muted),
                anchor="w",
            ).pack(anchor="w")
