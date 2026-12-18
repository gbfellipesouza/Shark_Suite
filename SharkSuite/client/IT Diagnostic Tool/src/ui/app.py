"""Janela principal e controlador de navegação do IT Diagnostic Tool."""

from __future__ import annotations

import threading
import time
from datetime import datetime

import customtkinter as ctk
import psutil

from src import __app_name__, __version__
from src.collectors.orchestrator import collect_full_snapshot
from src.core.diagnostics import run_diagnostics
from src.models import SystemSnapshot
from src.ui.components.cards import StatusBadge
from src.ui.components.report_dialog import ReportDialog
from src.ui.theme import DARK_PALETTE, LIGHT_PALETTE, font_family
from src.ui.views.dashboard_view import DashboardView
from src.ui.views.diagnostics_view import DiagnosticsView
from src.ui.views.hardware_view import HardwareView
from src.ui.views.network_view import NetworkView
from src.ui.views.storage_view import StorageView
from src.utils.formatters import format_uptime


class DiagnosticApp(ctk.CTk):
    """Aplicação principal CustomTkinter com sidebar, topbar e 5 páginas."""

    def __init__(self) -> None:
        super().__init__()
        ctk.set_appearance_mode("Dark")

        self.title(f"{__app_name__} v{__version__}")
        self.geometry("1280x820")
        self.minsize(1040, 680)
        self.configure(fg_color=(LIGHT_PALETTE.bg_root, DARK_PALETTE.bg_root))

        self._snapshot: SystemSnapshot | None = None
        self._active_page = "dashboard"
        self._scanning = False
        self._closing = False
        self._live_enabled = ctk.BooleanVar(value=True)
        self._live_after_id: str | None = None
        self._last_disk_io: tuple[float, int, int] | None = None

        self._nav_buttons: dict[str, ctk.CTkButton] = {}
        self._views: dict[str, ctk.CTkScrollableFrame] = {}

        self._build_shell()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        # Dispara primeira coleta completa após montar a janela
        self.after(80, self.refresh_all)
        self._schedule_live_tick()

    def _build_shell(self) -> None:
        self.grid_columnconfigure(0, weight=0)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # --- Sidebar ---
        sidebar = ctk.CTkFrame(
            self,
            width=226,
            corner_radius=0,
            fg_color=(LIGHT_PALETTE.bg_sidebar, DARK_PALETTE.bg_sidebar),
            border_color=(LIGHT_PALETTE.border, DARK_PALETTE.border),
            border_width=1,
        )
        sidebar.grid(row=0, column=0, sticky="nsew")
        sidebar.grid_propagate(False)

        # Brand
        brand = ctk.CTkFrame(sidebar, fg_color="transparent")
        brand.pack(fill="x", padx=18, pady=(20, 22))

        logo = ctk.CTkLabel(
            brand,
            text="⬡",
            width=34,
            height=34,
            corner_radius=10,
            fg_color=(LIGHT_PALETTE.nav_active_bg, DARK_PALETTE.nav_active_bg),
            text_color=(LIGHT_PALETTE.nav_active_fg, DARK_PALETTE.nav_active_fg),
            font=ctk.CTkFont(family=font_family(), size=18, weight="bold"),
        )
        logo.pack(side="left", padx=(0, 10))

        brand_txt = ctk.CTkFrame(brand, fg_color="transparent")
        brand_txt.pack(side="left")
        ctk.CTkLabel(
            brand_txt,
            text="IT Diagnostic",
            font=ctk.CTkFont(family=font_family(), size=15, weight="bold"),
            text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
        ).pack(anchor="w")
        ctk.CTkLabel(
            brand_txt,
            text="Windows Workstation",
            font=ctk.CTkFont(family=font_family(), size=11),
            text_color=(LIGHT_PALETTE.text_muted, DARK_PALETTE.text_muted),
        ).pack(anchor="w")

        # Navegação
        nav_wrap = ctk.CTkFrame(sidebar, fg_color="transparent")
        nav_wrap.pack(fill="x", padx=12)

        nav_items = (
            ("dashboard", "⊞  Dashboard"),
            ("hardware", "▣  Hardware"),
            ("storage", "⛁  Armazenamento"),
            ("network", "◉  Rede"),
            ("diagnostics", "✦  Diagnóstico"),
        )
        for key, label in nav_items:
            btn = ctk.CTkButton(
                nav_wrap,
                text=label,
                height=38,
                anchor="w",
                corner_radius=10,
                font=ctk.CTkFont(family=font_family(), size=13, weight="bold"),
                command=lambda k=key: self.navigate(k),
            )
            btn.pack(fill="x", pady=3)
            self._nav_buttons[key] = btn

        # Rodapé da sidebar
        bottom = ctk.CTkFrame(sidebar, fg_color="transparent")
        bottom.pack(side="bottom", fill="x", padx=14, pady=16)

        ctk.CTkSwitch(
            bottom,
            text="Tempo Real (5s)",
            variable=self._live_enabled,
            font=ctk.CTkFont(family=font_family(), size=12),
            progress_color=DARK_PALETTE.accent,
        ).pack(anchor="w", padx=4, pady=(0, 12))

        self._theme_btn = ctk.CTkButton(
            bottom,
            text="☀  Tema Claro",
            height=34,
            anchor="w",
            corner_radius=10,
            font=ctk.CTkFont(family=font_family(), size=12, weight="bold"),
            fg_color=(LIGHT_PALETTE.bg_card_alt, DARK_PALETTE.bg_card_alt),
            hover_color=(LIGHT_PALETTE.nav_hover_bg, DARK_PALETTE.border),
            text_color=(LIGHT_PALETTE.text_secondary, DARK_PALETTE.text_secondary),
            border_width=1,
            border_color=(LIGHT_PALETTE.border, DARK_PALETTE.border),
            command=self._toggle_theme,
        )
        self._theme_btn.pack(fill="x", pady=(0, 10))

        ctk.CTkLabel(
            bottom,
            text=f"v{__version__} • Python + CustomTkinter",
            font=ctk.CTkFont(family=font_family(), size=10),
            text_color=(LIGHT_PALETTE.text_muted, DARK_PALETTE.text_muted),
        ).pack(anchor="w", padx=4)

        # --- Área Principal (Topbar + Views) ---
        main_area = ctk.CTkFrame(self, fg_color="transparent")
        main_area.grid(row=0, column=1, sticky="nsew", padx=22, pady=(16, 14))
        main_area.grid_columnconfigure(0, weight=1)
        main_area.grid_rowconfigure(1, weight=1)

        topbar = ctk.CTkFrame(main_area, fg_color="transparent")
        topbar.grid(row=0, column=0, sticky="ew", pady=(0, 14))

        left_head = ctk.CTkFrame(topbar, fg_color="transparent")
        left_head.pack(side="left", fill="x", expand=True)

        title_line = ctk.CTkFrame(left_head, fg_color="transparent")
        title_line.pack(anchor="w")

        self._host_lbl = ctk.CTkLabel(
            title_line,
            text="Coletando informações do sistema...",
            font=ctk.CTkFont(family=font_family(), size=21, weight="bold"),
            text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
        )
        self._host_lbl.pack(side="left", padx=(0, 10))

        self._online_badge = StatusBadge(title_line, "Analisando", "info")
        self._online_badge.pack(side="left")

        self._sub_head_lbl = ctk.CTkLabel(
            left_head,
            text="Aguarde alguns instantes enquanto os módulos de hardware, armazenamento e rede são inspecionados.",
            font=ctk.CTkFont(family=font_family(), size=12),
            text_color=(LIGHT_PALETTE.text_secondary, DARK_PALETTE.text_secondary),
            anchor="w",
        )
        self._sub_head_lbl.pack(anchor="w", pady=(2, 0))

        right_head = ctk.CTkFrame(topbar, fg_color="transparent")
        right_head.pack(side="right")

        self._refresh_btn = ctk.CTkButton(
            right_head,
            text="↻  Atualizar",
            width=116,
            height=36,
            corner_radius=10,
            font=ctk.CTkFont(family=font_family(), size=12, weight="bold"),
            fg_color=(LIGHT_PALETTE.bg_card, DARK_PALETTE.bg_card),
            hover_color=(LIGHT_PALETTE.nav_hover_bg, DARK_PALETTE.bg_card_alt),
            text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
            border_width=1,
            border_color=(LIGHT_PALETTE.border, DARK_PALETTE.border),
            command=self.refresh_all,
        )
        self._refresh_btn.pack(side="left", padx=(0, 10))

        self._report_btn = ctk.CTkButton(
            right_head,
            text="⤓  Gerar Relatório",
            width=150,
            height=36,
            corner_radius=10,
            font=ctk.CTkFont(family=font_family(), size=12, weight="bold"),
            fg_color=DARK_PALETTE.accent,
            hover_color=DARK_PALETTE.accent_hover,
            text_color="#FFFFFF",
            command=self.open_report_dialog,
        )
        self._report_btn.pack(side="left")

        # Container das Views
        self._content_host = ctk.CTkFrame(main_area, fg_color="transparent")
        self._content_host.grid(row=1, column=0, sticky="nsew")
        self._content_host.grid_columnconfigure(0, weight=1)
        self._content_host.grid_rowconfigure(0, weight=1)

        self._views = {
            "dashboard": DashboardView(self._content_host, on_navigate=self.navigate),
            "hardware": HardwareView(self._content_host),
            "storage": StorageView(self._content_host),
            "network": NetworkView(self._content_host),
            "diagnostics": DiagnosticsView(
                self._content_host,
                on_rescan=self.refresh_all,
                on_open_report=self.open_report_dialog,
            ),
        }

        self.navigate("dashboard")

    def navigate(self, key: str) -> None:
        if key not in self._views:
            return
        self._active_page = key

        for k, view in self._views.items():
            if k == key:
                view.grid(row=0, column=0, sticky="nsew")
            else:
                view.grid_forget()

        for k, btn in self._nav_buttons.items():
            if k == key:
                btn.configure(
                    fg_color=(LIGHT_PALETTE.nav_active_bg, DARK_PALETTE.nav_active_bg),
                    hover_color=(LIGHT_PALETTE.nav_active_bg, DARK_PALETTE.nav_active_bg),
                    text_color=(LIGHT_PALETTE.nav_active_fg, DARK_PALETTE.nav_active_fg),
                )
            else:
                btn.configure(
                    fg_color="transparent",
                    hover_color=(LIGHT_PALETTE.nav_hover_bg, DARK_PALETTE.nav_hover_bg),
                    text_color=(LIGHT_PALETTE.text_secondary, DARK_PALETTE.text_secondary),
                )

    def _toggle_theme(self) -> None:
        current = ctk.get_appearance_mode().lower()
        new_mode = "Light" if current == "dark" else "Dark"
        ctk.set_appearance_mode(new_mode)
        self._theme_btn.configure(
            text="☾  Tema Escuro" if new_mode == "Light" else "☀  Tema Claro"
        )

    def refresh_all(self) -> None:
        if self._scanning:
            return
        self._scanning = True
        self._refresh_btn.configure(state="disabled", text="Coletando...")

        def worker() -> None:
            snap = collect_full_snapshot(include_public_ip=False, run_connectivity_probe=True)
            if not self._closing:
                self.after(0, lambda: self._apply_snapshot(snap, full=True))

        threading.Thread(target=worker, daemon=True).start()

    def _schedule_live_tick(self) -> None:
        if self._closing:
            return
        self._live_after_id = self.after(5000, self._live_tick)

    def _live_tick(self) -> None:
        if self._closing:
            return
        if self._live_enabled.get() and self._snapshot is not None and not self._scanning:
            threading.Thread(target=self._collect_fast_metrics, daemon=True).start()
        self._schedule_live_tick()

    def _collect_fast_metrics(self) -> None:
        snap = self._snapshot
        if snap is None:
            return
        try:
            cpu_pct = float(psutil.cpu_percent(interval=0.15))
            per_core = [float(x) for x in psutil.cpu_percent(interval=None, percpu=True)]
            try:
                freq = psutil.cpu_freq()
            except Exception:
                freq = None
            vm = psutil.virtual_memory()
            try:
                sm = psutil.swap_memory()
            except Exception:
                sm = None
            io = psutil.disk_io_counters()
            now_m = time.monotonic()

            snap.hardware.cpu.usage_percent = cpu_pct
            snap.hardware.cpu.per_core_percent = per_core
            if freq and freq.current:
                snap.hardware.cpu.current_freq_mhz = float(freq.current)
            snap.hardware.cpu.process_count = len(psutil.pids())

            snap.hardware.ram.used_bytes = int(vm.used)
            snap.hardware.ram.available_bytes = int(vm.available)
            snap.hardware.ram.usage_percent = float(vm.percent)
            if sm is not None:
                snap.hardware.ram.swap_used_bytes = int(sm.used)
                snap.hardware.ram.swap_percent = float(sm.percent)

            if io:
                snap.storage.read_bytes_total = int(io.read_bytes)
                snap.storage.write_bytes_total = int(io.write_bytes)
                if self._last_disk_io is not None:
                    prev_t, prev_r, prev_w = self._last_disk_io
                    dt = max(0.1, now_m - prev_t)
                    snap.storage.read_rate_mbps = round(max(0, io.read_bytes - prev_r) / (1024 * 1024) / dt, 2)
                    snap.storage.write_rate_mbps = round(max(0, io.write_bytes - prev_w) / (1024 * 1024) / dt, 2)
                self._last_disk_io = (now_m, int(io.read_bytes), int(io.write_bytes))

            uptime_secs = max(0.0, time.time() - psutil.boot_time())
            snap.system.uptime_seconds = uptime_secs
            snap.system.uptime_formatted = format_uptime(uptime_secs)
            snap.collected_at = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
            snap.diagnostic = run_diagnostics(snap)

            if not self._closing:
                self.after(0, lambda: self._apply_snapshot(snap, full=False))
        except Exception:
            pass

    def _apply_snapshot(self, snapshot: SystemSnapshot, full: bool = True) -> None:
        if self._closing:
            return
        self._snapshot = snapshot
        if full:
            self._scanning = False
            self._refresh_btn.configure(state="normal", text="↻  Atualizar")

        sys_i = snapshot.system
        net = snapshot.network
        diag = snapshot.diagnostic

        self._host_lbl.configure(text=sys_i.hostname)
        if net.internet_connected:
            self._online_badge.set_variant("ok", "Online")
        else:
            self._online_badge.set_variant("warning", "Offline")

        self._sub_head_lbl.configure(
            text=(
                f"{sys_i.manufacturer} {sys_i.model}  •  "
                f"{sys_i.os_name} {sys_i.os_version}  •  "
                f"Uptime: {sys_i.uptime_formatted}  •  "
                f"Atualizado: {snapshot.collected_at}"
            )
        )

        # Atualiza badge de alertas no botão de Diagnóstico
        alert_count = diag.critical_count + diag.warning_count
        diag_label = f"✦  Diagnóstico ({alert_count})" if alert_count > 0 else "✦  Diagnóstico"
        self._nav_buttons["diagnostics"].configure(text=diag_label)

        for view in self._views.values():
            view.update_snapshot(snapshot)  # type: ignore[attr-defined]

    def open_report_dialog(self) -> None:
        if self._snapshot is None:
            return
        ReportDialog(self, self._snapshot)

    def _on_close(self) -> None:
        self._closing = True
        if self._live_after_id is not None:
            try:
                self.after_cancel(self._live_after_id)
            except Exception:
                pass
        self.destroy()
