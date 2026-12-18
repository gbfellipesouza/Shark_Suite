"""Dashboard principal com visão executiva do sistema e telemetria ao vivo."""

from __future__ import annotations

from typing import Callable

import customtkinter as ctk

from src.models import SystemSnapshot
from src.ui.components.cards import SpecItem, StatusBadge, create_card
from src.ui.components.gauges import HealthMeterCard, SegmentedArcGaugeCard
from src.ui.theme import DARK_PALETTE, LIGHT_PALETTE, font_family
from src.utils.formatters import format_bytes, format_frequency


class DashboardView(ctk.CTkScrollableFrame):
    """Página inicial inspirada nos dashboards Invexis e IQON."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        on_navigate: Callable[[str], None],
        **kwargs,
    ) -> None:
        super().__init__(
            master,
            fg_color="transparent",
            corner_radius=0,
            **kwargs,
        )
        self._on_navigate = on_navigate
        self._build_layout()

    def _build_layout(self) -> None:
        self.grid_columnconfigure(0, weight=1)

        # --- Bloco 1: Barra vertical de Saúde + Grade 2x2 de Gauges Segmentados ---
        top_grid = ctk.CTkFrame(self, fg_color="transparent")
        top_grid.grid(row=0, column=0, sticky="ew", pady=(0, 16))
        top_grid.grid_columnconfigure(0, weight=0)
        top_grid.grid_columnconfigure(1, weight=1)
        top_grid.grid_columnconfigure(2, weight=1)

        self._health_card = HealthMeterCard(
            top_grid,
            on_open_diagnostics=lambda: self._on_navigate("diagnostics"),
            width=155,
        )
        self._health_card.grid(row=0, column=0, rowspan=2, sticky="ns", padx=(0, 14))

        self._cpu_gauge = SegmentedArcGaugeCard(
            top_grid,
            title="CPU",
            subtitle="Carregando...",
            metric_caption="Utilização",
            on_view_more=lambda: self._on_navigate("hardware"),
        )
        self._cpu_gauge.grid(row=0, column=1, sticky="nsew", padx=(0, 14), pady=(0, 14))

        self._ram_gauge = SegmentedArcGaugeCard(
            top_grid,
            title="Memória RAM",
            subtitle="Carregando...",
            metric_caption="Utilização",
            on_view_more=lambda: self._on_navigate("hardware"),
        )
        self._ram_gauge.grid(row=0, column=2, sticky="nsew", pady=(0, 14))

        self._disk_gauge = SegmentedArcGaugeCard(
            top_grid,
            title="Armazenamento",
            subtitle="Carregando...",
            metric_caption="Ocupado",
            on_view_more=lambda: self._on_navigate("storage"),
        )
        self._disk_gauge.grid(row=1, column=1, sticky="nsew", padx=(0, 14))

        self._net_gauge = SegmentedArcGaugeCard(
            top_grid,
            title="Rede & Ping",
            subtitle="Carregando...",
            metric_caption="Latência",
            on_view_more=lambda: self._on_navigate("network"),
        )
        self._net_gauge.grid(row=1, column=2, sticky="nsew")

        # --- Bloco 2: Especificações Técnicas (Grade 3 colunas estilo Invexis) ---
        specs_card = create_card(self)
        specs_card.grid(row=1, column=0, sticky="ew", pady=(0, 16))
        specs_card.grid_columnconfigure((0, 1, 2), weight=1, uniform="spec_col")

        ctk.CTkLabel(
            specs_card,
            text="Especificações Técnicas",
            font=ctk.CTkFont(family=font_family(), size=15, weight="bold"),
            text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
        ).grid(row=0, column=0, columnspan=3, sticky="w", padx=18, pady=(14, 10))

        self._spec_items: dict[str, SpecItem] = {}
        spec_defs = [
            ("os", "⊞", "Sistema Operacional", "—", (LIGHT_PALETTE.badge_info_bg, DARK_PALETTE.badge_info_bg), (LIGHT_PALETTE.badge_info_fg, DARK_PALETTE.badge_info_fg)),
            ("vendor", "◫", "Fabricante / Modelo", "—", (LIGHT_PALETTE.badge_ok_bg, DARK_PALETTE.badge_ok_bg), (LIGHT_PALETTE.badge_ok_fg, DARK_PALETTE.badge_ok_fg)),
            ("serial", "#", "Número de Série / BIOS", "—", (LIGHT_PALETTE.badge_info_bg, DARK_PALETTE.badge_info_bg), (LIGHT_PALETTE.badge_info_fg, DARK_PALETTE.badge_info_fg)),
            ("cpu", "⚙", "Processador", "—", (LIGHT_PALETTE.badge_ok_bg, DARK_PALETTE.badge_ok_bg), (LIGHT_PALETTE.badge_ok_fg, DARK_PALETTE.badge_ok_fg)),
            ("ram", "▤", "Memória RAM", "—", (LIGHT_PALETTE.badge_warn_bg, DARK_PALETTE.badge_warn_bg), (LIGHT_PALETTE.badge_warn_fg, DARK_PALETTE.badge_warn_fg)),
            ("gpu", "◈", "Placa de Vídeo (GPU)", "—", (LIGHT_PALETTE.badge_info_bg, DARK_PALETTE.badge_info_bg), (LIGHT_PALETTE.badge_info_fg, DARK_PALETTE.badge_info_fg)),
            ("board", "▣", "Placa-mãe", "—", (LIGHT_PALETTE.badge_ok_bg, DARK_PALETTE.badge_ok_bg), (LIGHT_PALETTE.badge_ok_fg, DARK_PALETTE.badge_ok_fg)),
            ("ip", "◉", "IP Local / Gateway", "—", (LIGHT_PALETTE.badge_ok_bg, DARK_PALETTE.badge_ok_bg), (LIGHT_PALETTE.badge_ok_fg, DARK_PALETTE.badge_ok_fg)),
            ("uptime", "⏱", "Uptime & Arquitetura", "—", (LIGHT_PALETTE.badge_info_bg, DARK_PALETTE.badge_info_bg), (LIGHT_PALETTE.badge_info_fg, DARK_PALETTE.badge_info_fg)),
        ]

        for idx, (key, icon, lbl, val, bg, fg) in enumerate(spec_defs):
            r = 1 + (idx // 3)
            c = idx % 3
            item = SpecItem(specs_card, icon=icon, label=lbl, value=val, accent_bg=bg, accent_fg=fg)
            item.grid(row=r, column=c, sticky="ew", padx=12, pady=(0, 12))
            self._spec_items[key] = item

        # --- Bloco 3: Resumo de Diagnóstico & Segurança (estilo Invexis bottom card) ---
        diag_card = create_card(self)
        diag_card.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        diag_card.grid_columnconfigure(0, weight=1)

        head = ctk.CTkFrame(diag_card, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=18, pady=(14, 8))

        ctk.CTkLabel(
            head,
            text="Diagnóstico & Segurança do Sistema",
            font=ctk.CTkFont(family=font_family(), size=15, weight="bold"),
            text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
        ).pack(side="left")

        self._diag_badge = StatusBadge(head, "Analisando...", "info")
        self._diag_badge.pack(side="right")

        ctk.CTkButton(
            head,
            text="Ver Diagnóstico Completo ›",
            height=28,
            corner_radius=8,
            font=ctk.CTkFont(family=font_family(), size=11, weight="bold"),
            fg_color=(LIGHT_PALETTE.bg_card_alt, DARK_PALETTE.bg_card_alt),
            hover_color=(LIGHT_PALETTE.nav_hover_bg, DARK_PALETTE.border),
            text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
            border_width=1,
            border_color=(LIGHT_PALETTE.border, DARK_PALETTE.border),
            command=lambda: self._on_navigate("diagnostics"),
        ).pack(side="right", padx=(0, 10))

        self._security_row = ctk.CTkFrame(diag_card, fg_color="transparent")
        self._security_row.grid(row=1, column=0, sticky="ew", padx=18, pady=(0, 10))
        self._security_row.grid_columnconfigure((0, 1, 2, 3), weight=1)

        self._sec_labels: dict[str, ctk.CTkLabel] = {}
        for col_i, (skey, stitle) in enumerate((
            ("defender", "Windows Defender"),
            ("tpm", "TPM 2.0"),
            ("secure_boot", "Secure Boot"),
            ("bitlocker", "BitLocker"),
        )):
            box = ctk.CTkFrame(
                self._security_row,
                fg_color=(LIGHT_PALETTE.bg_card_alt, DARK_PALETTE.bg_card_alt),
                border_color=(LIGHT_PALETTE.border, DARK_PALETTE.border),
                border_width=1,
                corner_radius=8,
            )
            box.grid(row=0, column=col_i, sticky="ew", padx=(0 if col_i == 0 else 8, 0))
            lbl = ctk.CTkLabel(
                box,
                text=f"• {stitle}: —",
                font=ctk.CTkFont(family=font_family(), size=12, weight="bold"),
                text_color=(LIGHT_PALETTE.text_secondary, DARK_PALETTE.text_secondary),
                anchor="w",
            )
            lbl.pack(anchor="w", padx=12, pady=8)
            self._sec_labels[skey] = lbl

        self._findings_wrap = ctk.CTkFrame(diag_card, fg_color="transparent")
        self._findings_wrap.grid(row=2, column=0, sticky="ew", padx=18, pady=(0, 14))

    def update_snapshot(self, snapshot: SystemSnapshot) -> None:
        sys_i = snapshot.system
        hw = snapshot.hardware
        sto = snapshot.storage
        net = snapshot.network
        diag = snapshot.diagnostic

        self._health_card.update_score(diag.score, diag.status_label)

        # CPU gauge
        cpu_sub = f"{hw.cpu.name}\n{hw.cpu.physical_cores}C / {hw.cpu.logical_cores}T • {format_frequency(hw.cpu.current_freq_mhz)}"
        self._cpu_gauge.update_data(
            hw.cpu.usage_percent,
            f"{hw.cpu.usage_percent:.0f}%",
            subtitle=cpu_sub,
            metric_caption=f"{hw.cpu.temperature_c:.0f}°C" if hw.cpu.temperature_c is not None else "Utilização",
        )

        # RAM gauge
        ram_sub = f"{format_bytes(hw.ram.used_bytes)} / {format_bytes(hw.ram.total_bytes)}"
        ram_brands = list(dict.fromkeys(m.manufacturer for m in hw.ram.modules if m.manufacturer and m.manufacturer != "Desconhecido"))
        if hw.ram.modules:
            brand_txt = f" • {', '.join(ram_brands)}" if ram_brands else ""
            ram_sub += f"\n{hw.ram.modules[0].memory_type} • {len(hw.ram.modules)} módulo(s){brand_txt}"
        self._ram_gauge.update_data(
            hw.ram.usage_percent,
            f"{hw.ram.usage_percent:.0f}%",
            subtitle=ram_sub,
            metric_caption="Utilização",
        )

        # Storage gauge
        primary_disk = sto.physical_disks[0].friendly_name if sto.physical_disks else "Discos Locais"
        sto_sub = f"{primary_disk}\n{format_bytes(sto.total_free_bytes)} livres de {format_bytes(sto.total_space_bytes)}"
        self._disk_gauge.update_data(
            sto.overall_usage_percent,
            f"{sto.overall_usage_percent:.0f}%",
            subtitle=sto_sub,
            metric_caption="Ocupado",
        )

        # Network gauge
        if net.default_ping and net.default_ping.success and net.default_ping.avg_ms is not None:
            ms = net.default_ping.avg_ms
            # Normaliza latência para arco (0-200ms -> 15%-100%)
            arc_pct = min(100.0, max(12.0, (ms / 180.0) * 100.0))
            net_color = (
                DARK_PALETTE.accent if ms < 60 else (DARK_PALETTE.amber if ms < 140 else DARK_PALETTE.red)
            )
            net_val = f"{ms:.0f}ms"
            net_cap = "Ping 8.8.8.8"
        elif net.internet_connected:
            arc_pct = 20.0
            net_color = DARK_PALETTE.accent
            net_val = "OK"
            net_cap = "Conectado"
        else:
            arc_pct = 100.0
            net_color = DARK_PALETTE.red
            net_val = "Off"
            net_cap = "Sem rede"

        net_sub = f"{net.primary_adapter_name}\nIP: {net.primary_ip}"
        self._net_gauge.update_data(
            arc_pct,
            net_val,
            subtitle=net_sub,
            metric_caption=net_cap,
            color_override=net_color,
        )

        # Especificações Técnicas
        gpu_txt = hw.gpus[0].name if hw.gpus else "Indisponível"
        if hw.gpus and hw.gpus[0].vram_bytes > 0:
            gpu_txt += f" ({format_bytes(hw.gpus[0].vram_bytes, 0)})"

        ram_spec = f"{format_bytes(hw.ram.total_bytes)}"
        if hw.ram.modules:
            m0 = hw.ram.modules[0]
            ram_spec += f" {m0.memory_type}"
            if m0.speed_mhz:
                ram_spec += f" @ {m0.speed_mhz} MHz"
            if ram_brands:
                ram_spec += f" • {', '.join(ram_brands)}"
        else:
            ram_spec += f" ({format_bytes(hw.ram.available_bytes)} livre)"

        self._spec_items["os"].set_value(f"{sys_i.os_name} {sys_i.os_version} (Build {sys_i.os_build})")
        self._spec_items["vendor"].set_value(f"{sys_i.manufacturer} {sys_i.model}")
        self._spec_items["serial"].set_value(f"SN: {sys_i.serial_number} • BIOS {hw.motherboard.bios_version}")
        self._spec_items["cpu"].set_value(f"{hw.cpu.name} ({hw.cpu.physical_cores}C/{hw.cpu.logical_cores}T)")
        self._spec_items["ram"].set_value(ram_spec)
        self._spec_items["gpu"].set_value(gpu_txt)
        self._spec_items["board"].set_value(f"{hw.motherboard.manufacturer} {hw.motherboard.product}")
        self._spec_items["ip"].set_value(f"{net.primary_ip} • GW: {net.primary_gateway}")
        self._spec_items["uptime"].set_value(f"{sys_i.uptime_formatted} • {sys_i.architecture}")

        # Segurança
        sec = sys_i.security
        sec_states = (
            ("defender", "Windows Defender", sec.defender_enabled),
            ("tpm", "TPM 2.0", sec.tpm_present),
            ("secure_boot", "Secure Boot", sec.secure_boot),
            ("bitlocker", "BitLocker", sec.bitlocker_protected),
        )
        for key, label, val in sec_states:
            if val is True:
                self._sec_labels[key].configure(
                    text=f"✓ {label}: Ativo",
                    text_color=(LIGHT_PALETTE.badge_ok_fg, DARK_PALETTE.badge_ok_fg),
                )
            elif val is False:
                self._sec_labels[key].configure(
                    text=f"✕ {label}: Desativado",
                    text_color=(LIGHT_PALETTE.badge_warn_fg, DARK_PALETTE.badge_warn_fg),
                )
            else:
                self._sec_labels[key].configure(
                    text=f"• {label}: Indisponível",
                    text_color=(LIGHT_PALETTE.text_muted, DARK_PALETTE.text_muted),
                )

        # Resumo do Diagnóstico
        badge_var = "ok" if diag.score >= 75 else ("warning" if diag.score >= 50 else "critical")
        self._diag_badge.set_variant(
            badge_var,
            f"Score {diag.score}/100 • {diag.critical_count} Crít / {diag.warning_count} Atenção",
        )

        for child in self._findings_wrap.winfo_children():
            child.destroy()

        for f in diag.findings[:5]:
            row = ctk.CTkFrame(
                self._findings_wrap,
                fg_color=(LIGHT_PALETTE.bg_card_alt, DARK_PALETTE.bg_card_alt),
                border_color=(LIGHT_PALETTE.border, DARK_PALETTE.border),
                border_width=1,
                corner_radius=8,
            )
            row.pack(fill="x", pady=(0, 6))

            StatusBadge(row, f.status_label, f.severity).pack(side="left", padx=(10, 10), pady=8)
            ctk.CTkLabel(
                row,
                text=f"{f.title} — {f.description}",
                font=ctk.CTkFont(family=font_family(), size=12),
                text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
                anchor="w",
            ).pack(side="left", fill="x", expand=True, padx=(0, 10))
            ctk.CTkLabel(
                row,
                text=f.metric_value,
                font=ctk.CTkFont(family=font_family(), size=12, weight="bold"),
                text_color=(LIGHT_PALETTE.text_secondary, DARK_PALETTE.text_secondary),
            ).pack(side="right", padx=12)
