"""Página de Rede: IP, Gateway, DNS, adaptadores e teste interativo de Ping."""

from __future__ import annotations

import threading

import customtkinter as ctk

from src.collectors.network_collector import fetch_public_ip, run_ping
from src.models import PingResult, SystemSnapshot
from src.ui.components.cards import SpecItem, StatusBadge, create_card
from src.ui.theme import DARK_PALETTE, LIGHT_PALETTE, font_family
from src.utils.formatters import format_bytes, format_speed_mbps


class NetworkView(ctk.CTkScrollableFrame):
    """Visualização de interfaces de rede, configurações TCP/IP e teste de Ping."""

    def __init__(self, master: ctk.CTkBaseClass, **kwargs) -> None:
        super().__init__(master, fg_color="transparent", corner_radius=0, **kwargs)
        self._current_gateway = ""
        self._ping_running = False
        self._build_layout()

    def _build_layout(self) -> None:
        self.grid_columnconfigure(0, weight=1)

        # --- Resumo TCP/IP ---
        sum_card = create_card(self)
        sum_card.grid(row=0, column=0, sticky="ew", pady=(0, 16))
        sum_card.grid_columnconfigure((0, 1, 2), weight=1, uniform="net_sum")

        head = ctk.CTkFrame(sum_card, fg_color="transparent")
        head.grid(row=0, column=0, columnspan=3, sticky="ew", padx=18, pady=(14, 10))
        ctk.CTkLabel(
            head,
            text="Configuração Principal de Rede",
            font=ctk.CTkFont(family=font_family(), size=15, weight="bold"),
            text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
        ).pack(side="left")

        self._conn_badge = StatusBadge(head, "Verificando...", "info")
        self._conn_badge.pack(side="right")

        self._pub_btn = ctk.CTkButton(
            head,
            text="Consultar IP Público",
            height=28,
            corner_radius=8,
            font=ctk.CTkFont(family=font_family(), size=11, weight="bold"),
            fg_color=(LIGHT_PALETTE.bg_card_alt, DARK_PALETTE.bg_card_alt),
            hover_color=(LIGHT_PALETTE.nav_hover_bg, DARK_PALETTE.border),
            text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
            border_width=1,
            border_color=(LIGHT_PALETTE.border, DARK_PALETTE.border),
            command=self._lookup_public_ip,
        )
        self._pub_btn.pack(side="right", padx=(0, 10))

        self._item_ip = SpecItem(sum_card, "◉", "IPv4 Local / Interface", "—")
        self._item_ip.grid(row=1, column=0, sticky="ew", padx=(14, 6), pady=(0, 14))

        self._item_gw = SpecItem(sum_card, "⇄", "Gateway Padrão", "—")
        self._item_gw.grid(row=1, column=1, sticky="ew", padx=6, pady=(0, 14))

        self._item_dns = SpecItem(sum_card, "☁", "DNS & IP Público", "—")
        self._item_dns.grid(row=1, column=2, sticky="ew", padx=(6, 14), pady=(0, 14))

        # --- Ferramenta de Ping & Conectividade ---
        ping_card = create_card(self)
        ping_card.grid(row=1, column=0, sticky="ew", pady=(0, 16))
        ping_card.grid_columnconfigure(0, weight=1)

        p_head = ctk.CTkFrame(ping_card, fg_color="transparent")
        p_head.grid(row=0, column=0, sticky="ew", padx=18, pady=(14, 8))
        ctk.CTkLabel(
            p_head,
            text="Teste de Ping & Latência",
            font=ctk.CTkFont(family=font_family(), size=15, weight="bold"),
            text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
        ).pack(side="left")

        self._ping_badge = StatusBadge(p_head, "Pronto", "info")
        self._ping_badge.pack(side="right")

        ctrl = ctk.CTkFrame(ping_card, fg_color="transparent")
        ctrl.grid(row=1, column=0, sticky="ew", padx=18, pady=(0, 8))

        self._target_var = ctk.StringVar(value="8.8.8.8")
        ctk.CTkEntry(
            ctrl,
            textvariable=self._target_var,
            placeholder_text="Host ou IP (ex: 8.8.8.8, google.com)",
            height=34,
            width=260,
            fg_color=(LIGHT_PALETTE.bg_input, DARK_PALETTE.bg_input),
            border_color=(LIGHT_PALETTE.border, DARK_PALETTE.border),
        ).pack(side="left", padx=(0, 8))

        self._count_var = ctk.StringVar(value="4 pacotes")
        ctk.CTkOptionMenu(
            ctrl,
            variable=self._count_var,
            values=["2 pacotes", "4 pacotes", "8 pacotes"],
            width=115,
            height=34,
            fg_color=(LIGHT_PALETTE.bg_card_alt, DARK_PALETTE.bg_card_alt),
            button_color=(LIGHT_PALETTE.border, DARK_PALETTE.border),
            text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
        ).pack(side="left", padx=(0, 8))

        self._ping_btn = ctk.CTkButton(
            ctrl,
            text="Executar Ping",
            height=34,
            fg_color=DARK_PALETTE.accent,
            hover_color=DARK_PALETTE.accent_hover,
            text_color="#FFFFFF",
            font=ctk.CTkFont(family=font_family(), size=12, weight="bold"),
            command=self._start_ping,
        )
        self._ping_btn.pack(side="left", padx=(0, 12))

        for label, tgt in (("Gateway", "__GW__"), ("8.8.8.8", "8.8.8.8"), ("1.1.1.1", "1.1.1.1"), ("google.com", "google.com")):
            ctk.CTkButton(
                ctrl,
                text=label,
                width=74,
                height=30,
                corner_radius=8,
                font=ctk.CTkFont(family=font_family(), size=11),
                fg_color=(LIGHT_PALETTE.bg_card_alt, DARK_PALETTE.bg_card_alt),
                hover_color=(LIGHT_PALETTE.nav_hover_bg, DARK_PALETTE.border),
                text_color=(LIGHT_PALETTE.text_secondary, DARK_PALETTE.text_secondary),
                border_width=1,
                border_color=(LIGHT_PALETTE.border, DARK_PALETTE.border),
                command=lambda t=tgt: self._set_preset_target(t),
            ).pack(side="left", padx=3)

        self._ping_stats_lbl = ctk.CTkLabel(
            ping_card,
            text="Mín: —  •  Média: —  •  Máx: —  •  Perda: —",
            font=ctk.CTkFont(family=font_family(), size=12, weight="bold"),
            text_color=(LIGHT_PALETTE.text_secondary, DARK_PALETTE.text_secondary),
            anchor="w",
        )
        self._ping_stats_lbl.grid(row=2, column=0, sticky="w", padx=18, pady=(2, 6))

        self._ping_log = ctk.CTkTextbox(
            ping_card,
            height=130,
            corner_radius=10,
            fg_color=(LIGHT_PALETTE.bg_input, DARK_PALETTE.bg_input),
            border_color=(LIGHT_PALETTE.border, DARK_PALETTE.border),
            border_width=1,
            font=ctk.CTkFont(family="Consolas", size=12),
        )
        self._ping_log.grid(row=3, column=0, sticky="ew", padx=18, pady=(0, 16))
        self._ping_log.insert("1.0", "Clique em 'Executar Ping' para testar latência e perda de pacotes.")
        self._ping_log.configure(state="disabled")

        # --- Lista de Adaptadores ---
        ad_card = create_card(self)
        ad_card.grid(row=2, column=0, sticky="ew", pady=(0, 12))
        ad_card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            ad_card,
            text="Adaptadores de Rede",
            font=ctk.CTkFont(family=font_family(), size=15, weight="bold"),
            text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
        ).grid(row=0, column=0, sticky="w", padx=18, pady=(14, 10))

        self._adapters_wrap = ctk.CTkFrame(ad_card, fg_color="transparent")
        self._adapters_wrap.grid(row=1, column=0, sticky="ew", padx=18, pady=(0, 16))

    def _set_preset_target(self, tgt: str) -> None:
        if tgt == "__GW__":
            if self._current_gateway and self._current_gateway != "Indisponível":
                self._target_var.set(self._current_gateway)
        else:
            self._target_var.set(tgt)

    def _lookup_public_ip(self) -> None:
        self._pub_btn.configure(state="disabled", text="Consultando...")

        def worker() -> None:
            ip = fetch_public_ip()
            self.after(0, lambda: self._on_public_ip_ready(ip))

        threading.Thread(target=worker, daemon=True).start()

    def _on_public_ip_ready(self, public_ip: str) -> None:
        self._pub_btn.configure(state="normal", text="Consultar IP Público")
        current = self._item_dns._val_lbl.cget("text").split("\n")[0]
        self._item_dns.set_value(f"{current}\nIP Público: {public_ip}")

    def _start_ping(self) -> None:
        if self._ping_running:
            return
        target = self._target_var.get().strip()
        if not target:
            return
        count = int(self._count_var.get().split()[0])
        self._ping_running = True
        self._ping_btn.configure(state="disabled", text="Testando...")
        self._ping_badge.set_variant("info", f"Testando {target}...")

        def worker() -> None:
            res = run_ping(target, count=count)
            self.after(0, lambda: self._on_ping_done(res))

        threading.Thread(target=worker, daemon=True).start()

    def _on_ping_done(self, res: PingResult) -> None:
        self._ping_running = False
        self._ping_btn.configure(state="normal", text="Executar Ping")

        if res.success:
            sev = "warning" if (res.packet_loss_percent > 0 or (res.avg_ms or 0) >= 150) else "ok"
            self._ping_badge.set_variant(sev, f"Online ({res.avg_ms:.0f} ms)" if res.avg_ms is not None else "Online")
        else:
            self._ping_badge.set_variant("critical", "Falha no Ping")

        min_s = f"{res.min_ms:.0f} ms" if res.min_ms is not None else "—"
        avg_s = f"{res.avg_ms:.0f} ms" if res.avg_ms is not None else "—"
        max_s = f"{res.max_ms:.0f} ms" if res.max_ms is not None else "—"
        self._ping_stats_lbl.configure(
            text=f"Destino: {res.target} ({res.resolved_ip or 'N/D'})  •  Mín: {min_s}  •  Média: {avg_s}  •  Máx: {max_s}  •  Perda: {res.packet_loss_percent:.0f}%"
        )

        self._ping_log.configure(state="normal")
        self._ping_log.delete("1.0", "end")
        self._ping_log.insert("1.0", res.raw_output or res.error_message or "Sem saída.")
        self._ping_log.configure(state="disabled")

    def update_snapshot(self, snapshot: SystemSnapshot) -> None:
        net = snapshot.network
        self._current_gateway = net.primary_gateway

        if net.internet_connected:
            self._conn_badge.set_variant("ok", "Conectado • DNS OK" if net.dns_working else "Conectado")
        else:
            self._conn_badge.set_variant("critical", "Offline / Sem Conectividade")

        self._item_ip.set_value(f"{net.primary_ip}\n{net.primary_adapter_name}")
        self._item_gw.set_value(
            f"{net.primary_gateway}\nTráfego: ↑ {format_bytes(net.bytes_sent, 0)}  ↓ {format_bytes(net.bytes_recv, 0)}"
        )
        dns_txt = ", ".join(net.primary_dns) if net.primary_dns else "Indisponível"
        self._item_dns.set_value(f"DNS: {dns_txt}\nIP Público: {net.public_ip}")

        if net.default_ping and not self._ping_running:
            p = net.default_ping
            min_s = f"{p.min_ms:.0f} ms" if p.min_ms is not None else "—"
            avg_s = f"{p.avg_ms:.0f} ms" if p.avg_ms is not None else "—"
            max_s = f"{p.max_ms:.0f} ms" if p.max_ms is not None else "—"
            self._ping_stats_lbl.configure(
                text=f"Último teste ({p.target}): Mín {min_s} • Média {avg_s} • Máx {max_s} • Perda {p.packet_loss_percent:.0f}%"
            )

        for w in self._adapters_wrap.winfo_children():
            w.destroy()

        for ad in net.adapters:
            box = ctk.CTkFrame(
                self._adapters_wrap,
                fg_color=(LIGHT_PALETTE.bg_card_alt, DARK_PALETTE.bg_card_alt),
                border_color=(LIGHT_PALETTE.border, DARK_PALETTE.border),
                border_width=1,
                corner_radius=10,
            )
            box.pack(fill="x", pady=(0, 10))

            ad_head = ctk.CTkFrame(box, fg_color="transparent")
            ad_head.pack(fill="x", padx=14, pady=(10, 6))

            ctk.CTkLabel(
                ad_head,
                text=f"{ad.name}  —  {ad.description}",
                font=ctk.CTkFont(family=font_family(), size=13, weight="bold"),
                text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
            ).pack(side="left")

            StatusBadge(ad_head, "Ativo" if ad.is_up else "Inativo", "ok" if ad.is_up else "warning").pack(side="right")

            details = ctk.CTkLabel(
                box,
                text=(
                    f"IPv4: {', '.join(ad.ipv4_addresses) or 'Sem IP'}   •   "
                    f"Gateway: {', '.join(ad.gateways) or '—'}   •   "
                    f"DNS: {', '.join(ad.dns_servers) or '—'}\n"
                    f"MAC: {ad.mac_address or '—'}   •   "
                    f"Velocidade: {format_speed_mbps(ad.speed_mbps)}   •   "
                    f"DHCP: {'Sim' if ad.dhcp_enabled else ('Não' if ad.dhcp_enabled is False else 'N/D')}"
                ),
                font=ctk.CTkFont(family=font_family(), size=12),
                text_color=(LIGHT_PALETTE.text_secondary, DARK_PALETTE.text_secondary),
                anchor="w",
                justify="left",
            )
            details.pack(anchor="w", padx=14, pady=(0, 12))
