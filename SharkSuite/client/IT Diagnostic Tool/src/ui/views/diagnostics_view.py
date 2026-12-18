"""Página de Diagnóstico: avaliação automatizada, severidades e recomendações."""

from __future__ import annotations

from typing import Callable

import customtkinter as ctk

from src.models import SystemSnapshot
from src.ui.components.cards import StatusBadge, create_card
from src.ui.components.gauges import CircularGaugeCard
from src.ui.theme import DARK_PALETTE, LIGHT_PALETTE, font_family


class DiagnosticsView(ctk.CTkScrollableFrame):
    """Exibe problemas potenciais detectados, score de saúde e recomendações."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        on_rescan: Callable[[], None],
        on_open_report: Callable[[], None],
        **kwargs,
    ) -> None:
        super().__init__(master, fg_color="transparent", corner_radius=0, **kwargs)
        self._on_rescan = on_rescan
        self._on_open_report = on_open_report
        self._snapshot: SystemSnapshot | None = None
        self._filter_var = ctk.StringVar(value="Todos")
        self._build_layout()

    def _build_layout(self) -> None:
        self.grid_columnconfigure(0, weight=1)

        # --- Banner Superior ---
        banner = create_card(self)
        banner.grid(row=0, column=0, sticky="ew", pady=(0, 16))
        banner.grid_columnconfigure(1, weight=1)

        self._score_gauge = CircularGaugeCard(
            banner,
            title="Score de Saúde",
            value_text="100%",
            percent=100.0,
            subtitle="Excelente",
            invert_colors=True,
            size=108,
        )
        self._score_gauge.grid(row=0, column=0, padx=16, pady=16)

        info_box = ctk.CTkFrame(banner, fg_color="transparent")
        info_box.grid(row=0, column=1, sticky="nsew", padx=(4, 18), pady=16)

        ctk.CTkLabel(
            info_box,
            text="Diagnóstico Inteligente do Sistema",
            font=ctk.CTkFont(family=font_family(), size=18, weight="bold"),
            text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
        ).pack(anchor="w")

        self._summary_lbl = ctk.CTkLabel(
            info_box,
            text="Analisando CPU, memória RAM, espaço em disco, saúde SMART, uptime e conectividade...",
            font=ctk.CTkFont(family=font_family(), size=12),
            text_color=(LIGHT_PALETTE.text_secondary, DARK_PALETTE.text_secondary),
            wraplength=540,
            justify="left",
        )
        self._summary_lbl.pack(anchor="w", pady=(6, 14))

        actions = ctk.CTkFrame(info_box, fg_color="transparent")
        actions.pack(anchor="w")

        ctk.CTkButton(
            actions,
            text="Reexecutar Diagnóstico",
            height=34,
            fg_color=(LIGHT_PALETTE.bg_card_alt, DARK_PALETTE.bg_card_alt),
            hover_color=(LIGHT_PALETTE.nav_hover_bg, DARK_PALETTE.border),
            text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
            border_width=1,
            border_color=(LIGHT_PALETTE.border, DARK_PALETTE.border),
            font=ctk.CTkFont(family=font_family(), size=12, weight="bold"),
            command=self._on_rescan,
        ).pack(side="left", padx=(0, 10))

        ctk.CTkButton(
            actions,
            text="Exportar Relatório",
            height=34,
            fg_color=DARK_PALETTE.accent,
            hover_color=DARK_PALETTE.accent_hover,
            text_color="#FFFFFF",
            font=ctk.CTkFont(family=font_family(), size=12, weight="bold"),
            command=self._on_open_report,
        ).pack(side="left")

        # --- Filtros ---
        filter_bar = ctk.CTkFrame(self, fg_color="transparent")
        filter_bar.grid(row=1, column=0, sticky="ew", pady=(0, 12))

        ctk.CTkLabel(
            filter_bar,
            text="Verificações e Alertas",
            font=ctk.CTkFont(family=font_family(), size=15, weight="bold"),
            text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
        ).pack(side="left")

        ctk.CTkSegmentedButton(
            filter_bar,
            variable=self._filter_var,
            values=["Todos", "Críticos", "Atenção", "OK"],
            selected_color=DARK_PALETTE.accent,
            selected_hover_color=DARK_PALETTE.accent_hover,
            command=lambda _v: self._render_findings(),
        ).pack(side="right")

        self._findings_container = ctk.CTkFrame(self, fg_color="transparent")
        self._findings_container.grid(row=2, column=0, sticky="ew", pady=(0, 12))

    def update_snapshot(self, snapshot: SystemSnapshot) -> None:
        self._snapshot = snapshot
        diag = snapshot.diagnostic
        self._score_gauge.update_data(float(diag.score), f"{diag.score}%", diag.status_label)
        self._summary_lbl.configure(
            text=(
                f"Última verificação: {diag.generated_at}  •  "
                f"{diag.critical_count} problema(s) crítico(s), "
                f"{diag.warning_count} alerta(s) de atenção e "
                f"{diag.ok_count} verificação(ões) saudável(is)."
            )
        )
        self._render_findings()

    def _render_findings(self) -> None:
        for w in self._findings_container.winfo_children():
            w.destroy()
        if not self._snapshot:
            return

        filt = self._filter_var.get()
        sev_map = {
            "Críticos": "critical",
            "Atenção": "warning",
            "OK": "ok",
        }
        target_sev = sev_map.get(filt)
        items = [
            f
            for f in self._snapshot.diagnostic.findings
            if target_sev is None or f.severity == target_sev
        ]

        if not items:
            card = create_card(self._findings_container)
            card.pack(fill="x")
            ctk.CTkLabel(
                card,
                text=f"Nenhum item encontrado para o filtro '{filt}'.",
                font=ctk.CTkFont(family=font_family(), size=13),
                text_color=(LIGHT_PALETTE.text_secondary, DARK_PALETTE.text_secondary),
            ).pack(padx=18, pady=20)
            return

        for f in items:
            card = create_card(self._findings_container)
            card.pack(fill="x", pady=(0, 10))

            top = ctk.CTkFrame(card, fg_color="transparent")
            top.pack(fill="x", padx=16, pady=(12, 6))

            StatusBadge(top, f.status_label, f.severity).pack(side="left", padx=(0, 10))
            StatusBadge(top, f.category, "info").pack(side="left", padx=(0, 10))

            ctk.CTkLabel(
                top,
                text=f.title,
                font=ctk.CTkFont(family=font_family(), size=14, weight="bold"),
                text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
            ).pack(side="left")

            ctk.CTkLabel(
                top,
                text=f.metric_value,
                font=ctk.CTkFont(family=font_family(), size=13, weight="bold"),
                text_color=(LIGHT_PALETTE.cyan, DARK_PALETTE.cyan),
            ).pack(side="right")

            ctk.CTkLabel(
                card,
                text=f.description,
                font=ctk.CTkFont(family=font_family(), size=12),
                text_color=(LIGHT_PALETTE.text_secondary, DARK_PALETTE.text_secondary),
                anchor="w",
                wraplength=880,
                justify="left",
            ).pack(anchor="w", padx=16, pady=(0, 4))

            ctk.CTkLabel(
                card,
                text=f"Recomendação: {f.recommendation}",
                font=ctk.CTkFont(family=font_family(), size=12, weight="bold"),
                text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
                anchor="w",
                wraplength=880,
                justify="left",
            ).pack(anchor="w", padx=16, pady=(0, 12))
