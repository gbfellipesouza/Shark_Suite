"""Paleta de cores, tokens de tema (Dark/Light) e helpers visuais."""

from __future__ import annotations

from dataclasses import dataclass

import customtkinter as ctk


@dataclass(frozen=True)
class ThemePalette:
    """Cores semânticas para os modos Escuro e Claro."""

    mode: str
    bg_root: str
    bg_sidebar: str
    bg_card: str
    bg_card_alt: str
    bg_input: str
    border: str
    nav_active_bg: str
    nav_active_fg: str
    nav_hover_bg: str
    accent: str
    accent_hover: str
    cyan: str
    amber: str
    red: str
    purple: str
    text_primary: str
    text_secondary: str
    text_muted: str
    gauge_track: str
    badge_ok_bg: str
    badge_ok_fg: str
    badge_warn_bg: str
    badge_warn_fg: str
    badge_crit_bg: str
    badge_crit_fg: str
    badge_info_bg: str
    badge_info_fg: str


DARK_PALETTE = ThemePalette(
    mode="Dark",
    bg_root="#0B0F15",
    bg_sidebar="#0E131B",
    bg_card="#131A24",
    bg_card_alt="#17202C",
    bg_input="#0F1620",
    border="#222C3A",
    nav_active_bg="#102C29",
    nav_active_fg="#2DD4BF",
    nav_hover_bg="#17202C",
    accent="#10B981",
    accent_hover="#059669",
    cyan="#22D3EE",
    amber="#F59E0B",
    red="#EF4444",
    purple="#8B5CF6",
    text_primary="#F1F5F9",
    text_secondary="#94A3B8",
    text_muted="#64748B",
    gauge_track="#232E3E",
    badge_ok_bg="#0F2E26",
    badge_ok_fg="#34D399",
    badge_warn_bg="#31230F",
    badge_warn_fg="#FBBF24",
    badge_crit_bg="#33161B",
    badge_crit_fg="#F87171",
    badge_info_bg="#122738",
    badge_info_fg="#38BDF8",
)

LIGHT_PALETTE = ThemePalette(
    mode="Light",
    bg_root="#F1F5F9",
    bg_sidebar="#FFFFFF",
    bg_card="#FFFFFF",
    bg_card_alt="#F8FAFC",
    bg_input="#F1F5F9",
    border="#CBD5E1",
    nav_active_bg="#E6F8F3",
    nav_active_fg="#059669",
    nav_hover_bg="#F1F5F9",
    accent="#10B981",
    accent_hover="#047857",
    cyan="#0891B2",
    amber="#D97706",
    red="#DC2626",
    purple="#7C3AED",
    text_primary="#0F172A",
    text_secondary="#475569",
    text_muted="#64748B",
    gauge_track="#E2E8F0",
    badge_ok_bg="#DCFCE7",
    badge_ok_fg="#15803D",
    badge_warn_bg="#FEF3C7",
    badge_warn_fg="#B45309",
    badge_crit_bg="#FEE2E2",
    badge_crit_fg="#B91C1C",
    badge_info_bg="#E0F2FE",
    badge_info_fg="#0369A1",
)


def get_palette(mode: str | None = None) -> ThemePalette:
    """Retorna a paleta ativa conforme o AppearanceMode do CustomTkinter."""
    current = mode or ctk.get_appearance_mode()
    return LIGHT_PALETTE if str(current).lower() == "light" else DARK_PALETTE


def status_color_for_percent(percent: float, palette: ThemePalette, invert: bool = False) -> str:
    """Retorna cor semântica para um percentual (por padrão: menor = melhor)."""
    if invert:
        if percent >= 75:
            return palette.accent
        if percent >= 50:
            return palette.amber
        return palette.red
    if percent >= 90:
        return palette.red
    if percent >= 75:
        return palette.amber
    return palette.cyan


def font_family() -> str:
    """Fonte moderna nítida disponível nativamente no Windows."""
    return "Segoe UI"
