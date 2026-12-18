"""Página de Hardware: CPU, carga por núcleo, RAM/slots, placa-mãe/BIOS e GPU."""

from __future__ import annotations

import customtkinter as ctk

from src.models import SystemSnapshot
from src.ui.components.cards import MetricBarRow, SpecItem, StatusBadge, create_card
from src.ui.components.gauges import CircularGaugeCard
from src.ui.theme import DARK_PALETTE, LIGHT_PALETTE, font_family
from src.utils.formatters import format_bytes, format_frequency


class HardwareView(ctk.CTkScrollableFrame):
    """Visualização detalhada dos componentes de hardware."""

    def __init__(self, master: ctk.CTkBaseClass, **kwargs) -> None:
        super().__init__(master, fg_color="transparent", corner_radius=0, **kwargs)
        self._build_layout()

    def _build_layout(self) -> None:
        self.grid_columnconfigure(0, weight=1)

        # --- Gauges rápidos ---
        gauge_row = ctk.CTkFrame(self, fg_color="transparent")
        gauge_row.grid(row=0, column=0, sticky="ew", pady=(0, 16))
        gauge_row.grid_columnconfigure((0, 1, 2, 3), weight=1, uniform="hw_g")

        self._g_cpu = CircularGaugeCard(gauge_row, "CPU Total", "0%", 0.0, "—")
        self._g_cpu.grid(row=0, column=0, sticky="nsew", padx=(0, 12))

        self._g_ram = CircularGaugeCard(gauge_row, "Memória RAM", "0%", 0.0, "—")
        self._g_ram.grid(row=0, column=1, sticky="nsew", padx=(0, 12))

        self._g_swap = CircularGaugeCard(gauge_row, "Memória Virtual (Swap)", "0%", 0.0, "—")
        self._g_swap.grid(row=0, column=2, sticky="nsew", padx=(0, 12))

        self._g_proc = CircularGaugeCard(
            gauge_row,
            "Processos Ativos",
            "0",
            25.0,
            "Sistema operacional",
            invert_colors=True,
        )
        self._g_proc.grid(row=0, column=3, sticky="nsew")

        # --- Seção CPU ---
        self._cpu_card = create_card(self)
        self._cpu_card.grid(row=1, column=0, sticky="ew", pady=(0, 16))
        self._cpu_card.grid_columnconfigure(0, weight=1)

        cpu_head = ctk.CTkFrame(self._cpu_card, fg_color="transparent")
        cpu_head.grid(row=0, column=0, sticky="ew", padx=18, pady=(14, 10))
        ctk.CTkLabel(
            cpu_head,
            text="Processador (CPU)",
            font=ctk.CTkFont(family=font_family(), size=15, weight="bold"),
            text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
        ).pack(side="left")
        self._cpu_temp_badge = StatusBadge(cpu_head, "Temp: N/D", "info")
        self._cpu_temp_badge.pack(side="right")

        self._cpu_specs = ctk.CTkFrame(self._cpu_card, fg_color="transparent")
        self._cpu_specs.grid(row=1, column=0, sticky="ew", padx=14, pady=(0, 10))
        self._cpu_specs.grid_columnconfigure((0, 1, 2), weight=1, uniform="cpu_s")

        self._cpu_name_item = SpecItem(self._cpu_specs, "⚙", "Modelo", "—")
        self._cpu_name_item.grid(row=0, column=0, sticky="ew", padx=4)
        self._cpu_cores_item = SpecItem(self._cpu_specs, "⊞", "Núcleos / Threads", "—")
        self._cpu_cores_item.grid(row=0, column=1, sticky="ew", padx=4)
        self._cpu_freq_item = SpecItem(self._cpu_specs, "⚡", "Frequência Atual / Máx", "—")
        self._cpu_freq_item.grid(row=0, column=2, sticky="ew", padx=4)

        ctk.CTkLabel(
            self._cpu_card,
            text="Utilização por núcleo lógico",
            font=ctk.CTkFont(family=font_family(), size=12, weight="bold"),
            text_color=(LIGHT_PALETTE.text_secondary, DARK_PALETTE.text_secondary),
        ).grid(row=2, column=0, sticky="w", padx=18, pady=(4, 6))

        self._cores_grid = ctk.CTkFrame(self._cpu_card, fg_color="transparent")
        self._cores_grid.grid(row=3, column=0, sticky="ew", padx=18, pady=(0, 16))
        self._cores_grid.grid_columnconfigure((0, 1, 2, 3), weight=1, uniform="core_col")

        # --- Seção RAM ---
        self._ram_card = create_card(self)
        self._ram_card.grid(row=2, column=0, sticky="ew", pady=(0, 16))
        self._ram_card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            self._ram_card,
            text="Memória RAM & Slots Físicos",
            font=ctk.CTkFont(family=font_family(), size=15, weight="bold"),
            text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
        ).grid(row=0, column=0, sticky="w", padx=18, pady=(14, 8))

        self._ram_bar_wrap = ctk.CTkFrame(self._ram_card, fg_color="transparent")
        self._ram_bar_wrap.grid(row=1, column=0, sticky="ew", padx=18, pady=(0, 10))

        self._ram_modules_wrap = ctk.CTkFrame(self._ram_card, fg_color="transparent")
        self._ram_modules_wrap.grid(row=2, column=0, sticky="ew", padx=18, pady=(0, 16))
        self._ram_modules_wrap.grid_columnconfigure((0, 1), weight=1, uniform="ram_m")

        # --- Seção Placa-mãe & GPUs ---
        bottom_split = ctk.CTkFrame(self, fg_color="transparent")
        bottom_split.grid(row=3, column=0, sticky="ew", pady=(0, 12))
        bottom_split.grid_columnconfigure((0, 1), weight=1, uniform="hw_bot")

        self._board_card = create_card(bottom_split)
        self._board_card.grid(row=0, column=0, sticky="nsew", padx=(0, 12))

        ctk.CTkLabel(
            self._board_card,
            text="Placa-mãe & Firmware BIOS",
            font=ctk.CTkFont(family=font_family(), size=15, weight="bold"),
            text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
        ).pack(anchor="w", padx=18, pady=(14, 10))

        self._board_items_wrap = ctk.CTkFrame(self._board_card, fg_color="transparent")
        self._board_items_wrap.pack(fill="both", expand=True, padx=14, pady=(0, 14))

        self._gpu_card = create_card(bottom_split)
        self._gpu_card.grid(row=0, column=1, sticky="nsew")

        ctk.CTkLabel(
            self._gpu_card,
            text="Placas de Vídeo (GPU)",
            font=ctk.CTkFont(family=font_family(), size=15, weight="bold"),
            text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
        ).pack(anchor="w", padx=18, pady=(14, 10))

        self._gpu_items_wrap = ctk.CTkFrame(self._gpu_card, fg_color="transparent")
        self._gpu_items_wrap.pack(fill="both", expand=True, padx=14, pady=(0, 14))

    def update_snapshot(self, snapshot: SystemSnapshot) -> None:
        hw = snapshot.hardware
        cpu = hw.cpu
        ram = hw.ram
        mb = hw.motherboard

        self._g_cpu.update_data(cpu.usage_percent, f"{cpu.usage_percent:.0f}%", f"{cpu.physical_cores}C / {cpu.logical_cores}T")
        self._g_ram.update_data(
            ram.usage_percent,
            f"{ram.usage_percent:.0f}%",
            f"{format_bytes(ram.used_bytes)} / {format_bytes(ram.total_bytes)}",
        )
        self._g_swap.update_data(
            ram.swap_percent,
            f"{ram.swap_percent:.0f}%",
            f"{format_bytes(ram.swap_used_bytes)} / {format_bytes(ram.swap_total_bytes)}",
        )
        proc_pct = min(100.0, max(10.0, (cpu.process_count / 350.0) * 100.0))
        self._g_proc.update_data(
            proc_pct,
            str(cpu.process_count),
            "Processos em execução",
            color_override=DARK_PALETTE.cyan,
        )

        # CPU detalhes
        if cpu.temperature_c is not None:
            sev = "critical" if cpu.temperature_c >= 88 else ("warning" if cpu.temperature_c >= 78 else "ok")
            self._cpu_temp_badge.set_variant(sev, f"Temp: {cpu.temperature_c:.1f} °C")
        else:
            self._cpu_temp_badge.set_variant("info", "Sensor térmico: N/D")

        self._cpu_name_item.set_value(f"{cpu.name} ({cpu.manufacturer})")
        self._cpu_cores_item.set_value(f"{cpu.physical_cores} físicos / {cpu.logical_cores} lógicos")
        self._cpu_freq_item.set_value(
            f"{format_frequency(cpu.current_freq_mhz)} (Máx: {format_frequency(cpu.max_freq_mhz)})"
        )

        for w in self._cores_grid.winfo_children():
            w.destroy()
        for idx, pct in enumerate(cpu.per_core_percent):
            box = ctk.CTkFrame(
                self._cores_grid,
                fg_color=(LIGHT_PALETTE.bg_card_alt, DARK_PALETTE.bg_card_alt),
                border_color=(LIGHT_PALETTE.border, DARK_PALETTE.border),
                border_width=1,
                corner_radius=8,
            )
            box.grid(row=idx // 4, column=idx % 4, sticky="ew", padx=4, pady=4)
            MetricBarRow(box, f"Core {idx}", f"{pct:.0f}%", pct).pack(fill="x", padx=10, pady=8)

        # RAM detalhes
        for w in self._ram_bar_wrap.winfo_children():
            w.destroy()
        ram_brands = list(dict.fromkeys(m.manufacturer for m in ram.modules if m.manufacturer and m.manufacturer != "Desconhecido"))
        brand_prefix = f"Marca(s): {', '.join(ram_brands)} • " if ram_brands else ""
        MetricBarRow(
            self._ram_bar_wrap,
            "Uso Total de Memória Física",
            f"{format_bytes(ram.used_bytes)} / {format_bytes(ram.total_bytes)} ({ram.usage_percent:.1f}%)",
            ram.usage_percent,
            subtitle=f"{brand_prefix}Disponível: {format_bytes(ram.available_bytes)} • Swap: {format_bytes(ram.swap_used_bytes)} / {format_bytes(ram.swap_total_bytes)}",
        ).pack(fill="x")

        for w in self._ram_modules_wrap.winfo_children():
            w.destroy()
        if ram.modules:
            for idx, mod in enumerate(ram.modules):
                extra_parts = []
                if mod.part_number:
                    extra_parts.append(f"Modelo: {mod.part_number}")
                if mod.serial_number:
                    extra_parts.append(f"SN: {mod.serial_number}")
                extra_txt = ("\n" + " • ".join(extra_parts)) if extra_parts else ""
                m_box = SpecItem(
                    self._ram_modules_wrap,
                    icon="▤",
                    label=f"{mod.slot} • Marca: {mod.manufacturer}",
                    value=f"{format_bytes(mod.capacity_bytes)} {mod.memory_type} @ {mod.speed_mhz or '?'} MHz{extra_txt}",
                    accent_bg=(LIGHT_PALETTE.badge_warn_bg, DARK_PALETTE.badge_warn_bg),
                    accent_fg=(LIGHT_PALETTE.badge_warn_fg, DARK_PALETTE.badge_warn_fg),
                )
                m_box.grid(row=idx // 2, column=idx % 2, sticky="ew", padx=4, pady=4)
        else:
            ctk.CTkLabel(
                self._ram_modules_wrap,
                text="Informações individuais de slots (WMI/CIM) indisponíveis no contexto atual.",
                font=ctk.CTkFont(family=font_family(), size=12),
                text_color=(LIGHT_PALETTE.text_muted, DARK_PALETTE.text_muted),
            ).grid(row=0, column=0, sticky="w", pady=4)

        # Placa-mãe
        for w in self._board_items_wrap.winfo_children():
            w.destroy()
        for icon, lbl, val in (
            ("▣", "Fabricante / Modelo", f"{mb.manufacturer} {mb.product}"),
            ("#", "Série / Versão", f"SN: {mb.serial_number}" + (f" • Rev: {mb.version}" if mb.version else "")),
            ("⚙", "Firmware BIOS/UEFI", f"{mb.bios_vendor} • Versão {mb.bios_version}" + (f" ({mb.bios_date})" if mb.bios_date else "")),
        ):
            SpecItem(self._board_items_wrap, icon, lbl, val).pack(fill="x", pady=(0, 8))

        # GPUs
        for w in self._gpu_items_wrap.winfo_children():
            w.destroy()
        if hw.gpus:
            for g in hw.gpus:
                vram_txt = format_bytes(g.vram_bytes) if g.vram_bytes > 0 else "Compartilhada / N/D"
                extra = [f"VRAM: {vram_txt}", f"Driver: {g.driver_version}"]
                if g.resolution:
                    extra.append(f"Resolução: {g.resolution}")
                if g.temperature_c is not None:
                    extra.append(f"Temp: {g.temperature_c:.0f}°C")
                SpecItem(
                    self._gpu_items_wrap,
                    icon="◈",
                    label=f"{g.vendor} • Status: {g.status}",
                    value=f"{g.name}\n" + " • ".join(extra),
                    accent_bg=(LIGHT_PALETTE.badge_info_bg, DARK_PALETTE.badge_info_bg),
                    accent_fg=(LIGHT_PALETTE.badge_info_fg, DARK_PALETTE.badge_info_fg),
                ).pack(fill="x", pady=(0, 8))
        else:
            ctk.CTkLabel(
                self._gpu_items_wrap,
                text="Nenhum adaptador gráfico detectado.",
                text_color=(LIGHT_PALETTE.text_muted, DARK_PALETTE.text_muted),
            ).pack(anchor="w", padx=6, pady=6)
