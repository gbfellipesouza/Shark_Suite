"""Página de Armazenamento: partições, espaço, taxas de I/O e informações SMART."""

from __future__ import annotations

import customtkinter as ctk

from src.models import SystemSnapshot
from src.ui.components.cards import MetricBarRow, SpecItem, StatusBadge, create_card
from src.ui.components.gauges import CircularGaugeCard
from src.ui.theme import DARK_PALETTE, LIGHT_PALETTE, font_family
from src.utils.formatters import format_bytes


class StorageView(ctk.CTkScrollableFrame):
    """Visualização de discos físicos, saúde SMART e volumes montados."""

    def __init__(self, master: ctk.CTkBaseClass, **kwargs) -> None:
        super().__init__(master, fg_color="transparent", corner_radius=0, **kwargs)
        self._build_layout()

    def _build_layout(self) -> None:
        self.grid_columnconfigure(0, weight=1)

        # --- Gauges resumo ---
        top_row = ctk.CTkFrame(self, fg_color="transparent")
        top_row.grid(row=0, column=0, sticky="ew", pady=(0, 16))
        top_row.grid_columnconfigure((0, 1, 2, 3), weight=1, uniform="sto_g")

        self._g_total = CircularGaugeCard(top_row, "Ocupação Geral", "0%", 0.0, "—")
        self._g_total.grid(row=0, column=0, sticky="nsew", padx=(0, 12))

        self._g_free = CircularGaugeCard(top_row, "Espaço Livre", "0 GB", 100.0, "Disponível", invert_colors=True)
        self._g_free.grid(row=0, column=1, sticky="nsew", padx=(0, 12))

        self._g_read = CircularGaugeCard(top_row, "Leitura I/O", "0 MB/s", 10.0, "Total: 0 GB")
        self._g_read.grid(row=0, column=2, sticky="nsew", padx=(0, 12))

        self._g_write = CircularGaugeCard(top_row, "Escrita I/O", "0 MB/s", 10.0, "Total: 0 GB")
        self._g_write.grid(row=0, column=3, sticky="nsew")

        # --- Volumes / Partições ---
        part_card = create_card(self)
        part_card.grid(row=1, column=0, sticky="ew", pady=(0, 16))
        part_card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            part_card,
            text="Partições e Volumes Lógicos",
            font=ctk.CTkFont(family=font_family(), size=15, weight="bold"),
            text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
        ).grid(row=0, column=0, sticky="w", padx=18, pady=(14, 10))

        self._part_list = ctk.CTkFrame(part_card, fg_color="transparent")
        self._part_list.grid(row=1, column=0, sticky="ew", padx=18, pady=(0, 16))

        # --- Discos Físicos & SMART ---
        disk_card = create_card(self)
        disk_card.grid(row=2, column=0, sticky="ew", pady=(0, 12))
        disk_card.grid_columnconfigure(0, weight=1)

        head = ctk.CTkFrame(disk_card, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=18, pady=(14, 10))
        ctk.CTkLabel(
            head,
            text="Discos Físicos & Saúde S.M.A.R.T.",
            font=ctk.CTkFont(family=font_family(), size=15, weight="bold"),
            text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
        ).pack(side="left")

        ctk.CTkLabel(
            head,
            text="Exibe atributos SMART sempre que expostos pelo controlador",
            font=ctk.CTkFont(family=font_family(), size=11),
            text_color=(LIGHT_PALETTE.text_muted, DARK_PALETTE.text_muted),
        ).pack(side="right")

        self._disk_list = ctk.CTkFrame(disk_card, fg_color="transparent")
        self._disk_list.grid(row=1, column=0, sticky="ew", padx=18, pady=(0, 16))

    def update_snapshot(self, snapshot: SystemSnapshot) -> None:
        sto = snapshot.storage

        self._g_total.update_data(
            sto.overall_usage_percent,
            f"{sto.overall_usage_percent:.0f}%",
            f"{format_bytes(sto.total_used_bytes)} / {format_bytes(sto.total_space_bytes)}",
        )
        free_pct = 100.0 - sto.overall_usage_percent if sto.total_space_bytes > 0 else 0.0
        self._g_free.update_data(
            free_pct,
            format_bytes(sto.total_free_bytes, 0),
            f"{free_pct:.0f}% disponível",
        )

        read_pct = min(100.0, max(5.0, sto.read_rate_mbps * 2.0))
        write_pct = min(100.0, max(5.0, sto.write_rate_mbps * 2.0))
        self._g_read.update_data(
            read_pct,
            f"{sto.read_rate_mbps:.1f}",
            f"MB/s • Acum: {format_bytes(sto.read_bytes_total, 0)}",
            color_override=DARK_PALETTE.cyan,
        )
        self._g_write.update_data(
            write_pct,
            f"{sto.write_rate_mbps:.1f}",
            f"MB/s • Acum: {format_bytes(sto.write_bytes_total, 0)}",
            color_override=DARK_PALETTE.purple,
        )

        # Partições
        for w in self._part_list.winfo_children():
            w.destroy()

        if sto.partitions:
            for p in sto.partitions:
                box = ctk.CTkFrame(
                    self._part_list,
                    fg_color=(LIGHT_PALETTE.bg_card_alt, DARK_PALETTE.bg_card_alt),
                    border_color=(LIGHT_PALETTE.border, DARK_PALETTE.border),
                    border_width=1,
                    corner_radius=10,
                )
                box.pack(fill="x", pady=(0, 10))
                MetricBarRow(
                    box,
                    title=f"Unidade {p.mountpoint} ({p.fstype})",
                    right_text=f"{format_bytes(p.used_bytes)} / {format_bytes(p.total_bytes)} ({p.usage_percent:.1f}%)",
                    percent=p.usage_percent,
                    subtitle=f"Espaço livre: {format_bytes(p.free_bytes)} • Dispositivo: {p.device}",
                ).pack(fill="x", padx=14, pady=12)
        else:
            ctk.CTkLabel(
                self._part_list,
                text="Nenhuma partição montada encontrada.",
                text_color=(LIGHT_PALETTE.text_muted, DARK_PALETTE.text_muted),
            ).pack(anchor="w")

        # Discos Físicos & SMART
        for w in self._disk_list.winfo_children():
            w.destroy()

        if sto.physical_disks:
            for d in sto.physical_disks:
                d_box = ctk.CTkFrame(
                    self._disk_list,
                    fg_color=(LIGHT_PALETTE.bg_card_alt, DARK_PALETTE.bg_card_alt),
                    border_color=(LIGHT_PALETTE.border, DARK_PALETTE.border),
                    border_width=1,
                    corner_radius=10,
                )
                d_box.pack(fill="x", pady=(0, 10))

                d_head = ctk.CTkFrame(d_box, fg_color="transparent")
                d_head.pack(fill="x", padx=14, pady=(12, 8))

                ctk.CTkLabel(
                    d_head,
                    text=f"{d.friendly_name}  •  {d.media_type} ({d.bus_type})",
                    font=ctk.CTkFont(family=font_family(), size=13, weight="bold"),
                    text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
                ).pack(side="left")

                h_var = "ok" if d.health_status == "Saudável" else ("critical" if d.health_status == "Crítico" else ("warning" if d.health_status == "Atenção" else "info"))
                StatusBadge(d_head, f"Saúde: {d.health_status}", h_var).pack(side="right")

                grid = ctk.CTkFrame(d_box, fg_color="transparent")
                grid.pack(fill="x", padx=10, pady=(0, 8))
                grid.grid_columnconfigure((0, 1, 2, 3), weight=1, uniform="disk_cols")

                SpecItem(
                    grid,
                    "⛁",
                    "Capacidade / Série",
                    f"{format_bytes(d.size_bytes)} • SN: {d.serial_number}",
                ).grid(row=0, column=0, sticky="ew", padx=4)

                SpecItem(
                    grid,
                    "🌡",
                    "Temperatura SMART",
                    f"{d.temperature_c:.0f} °C" if d.temperature_c is not None else "Indisponível",
                ).grid(row=0, column=1, sticky="ew", padx=4)

                SpecItem(
                    grid,
                    "◔",
                    "Desgaste / Horas",
                    f"{d.wear_percent if d.wear_percent is not None else 'N/D'}% • {d.power_on_hours if d.power_on_hours is not None else 'N/D'}h",
                ).grid(row=0, column=2, sticky="ew", padx=4)

                pred_txt = (
                    "Falha Prevista!"
                    if d.predict_failure is True
                    else ("Normal (Sem falha)" if d.predict_failure is False else d.operational_status)
                )
                SpecItem(
                    grid,
                    "✓",
                    "Previsão SMART / Status",
                    pred_txt,
                ).grid(row=0, column=3, sticky="ew", padx=4)

                ctk.CTkLabel(
                    d_box,
                    text=f"SMART: {d.smart_notes}",
                    font=ctk.CTkFont(family=font_family(), size=11),
                    text_color=(LIGHT_PALETTE.text_secondary, DARK_PALETTE.text_secondary),
                    anchor="w",
                    wraplength=880,
                    justify="left",
                ).pack(anchor="w", padx=14, pady=(0, 12))
        else:
            ctk.CTkLabel(
                self._disk_list,
                text="Nenhum disco físico retornado pela API de armazenamento.",
                text_color=(LIGHT_PALETTE.text_muted, DARK_PALETTE.text_muted),
            ).pack(anchor="w")
