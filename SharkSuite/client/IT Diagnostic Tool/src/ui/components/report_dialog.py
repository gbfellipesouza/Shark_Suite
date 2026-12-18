"""Modal de exportação de relatórios em TXT, CSV e HTML."""

from __future__ import annotations

import os
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk

from src.core.report_exporter import build_default_basename, export_reports
from src.models import SystemSnapshot
from src.ui.theme import DARK_PALETTE, LIGHT_PALETTE, font_family


class ReportDialog(ctk.CTkToplevel):
    """Janela modal para configurar e gerar relatórios de diagnóstico."""

    def __init__(self, master: ctk.CTk, snapshot: SystemSnapshot) -> None:
        super().__init__(master)
        self._snapshot = snapshot

        self.title("Gerar Relatório de Diagnóstico")
        self.geometry("560x530")
        self.minsize(500, 490)
        self.resizable(True, True)
        self.configure(fg_color=(LIGHT_PALETTE.bg_root, DARK_PALETTE.bg_root))
        self.transient(master)
        self.grab_set()

        default_dir = Path.cwd() / "reports"
        self._dir_var = ctk.StringVar(value=str(default_dir))
        self._name_var = ctk.StringVar(value=build_default_basename(snapshot))
        self._chk_html = ctk.BooleanVar(value=True)
        self._chk_csv = ctk.BooleanVar(value=True)
        self._chk_txt = ctk.BooleanVar(value=True)
        self._chk_open = ctk.BooleanVar(value=True)
        self._last_dir: Path | None = None

        self._build_ui()
        self.after(20, self._center_window)

    def _center_window(self) -> None:
        try:
            self.update_idletasks()
            master = self.master
            mx = master.winfo_rootx()
            my = master.winfo_rooty()
            mw = master.winfo_width()
            mh = master.winfo_height()
            w = self.winfo_width()
            h = self.winfo_height()
            x = max(20, mx + (mw - w) // 2)
            y = max(20, my + (mh - h) // 2)
            self.geometry(f"{w}x{h}+{x}+{y}")
        except Exception:
            pass

    def _build_ui(self) -> None:
        card = ctk.CTkFrame(
            self,
            fg_color=(LIGHT_PALETTE.bg_card, DARK_PALETTE.bg_card),
            border_color=(LIGHT_PALETTE.border, DARK_PALETTE.border),
            border_width=1,
            corner_radius=14,
        )
        card.pack(fill="both", expand=True, padx=16, pady=16)

        # Rodapé de ações empacotado primeiro para nunca ser cortado em telas menores/DPI alto
        btn_row = ctk.CTkFrame(card, fg_color="transparent")
        btn_row.pack(fill="x", side="bottom", padx=20, pady=(8, 18))

        ctk.CTkButton(
            btn_row,
            text="Fechar",
            width=96,
            height=38,
            fg_color="transparent",
            border_width=1,
            border_color=(LIGHT_PALETTE.border, DARK_PALETTE.border),
            text_color=(LIGHT_PALETTE.text_secondary, DARK_PALETTE.text_secondary),
            hover_color=(LIGHT_PALETTE.nav_hover_bg, DARK_PALETTE.bg_card_alt),
            command=self.destroy,
        ).pack(side="right", padx=(8, 0))

        self._export_btn = ctk.CTkButton(
            btn_row,
            text="Exportar Relatório",
            width=165,
            height=38,
            fg_color=DARK_PALETTE.accent,
            hover_color=DARK_PALETTE.accent_hover,
            text_color="#FFFFFF",
            font=ctk.CTkFont(family=font_family(), size=13, weight="bold"),
            command=self._do_export,
        )
        self._export_btn.pack(side="right")

        self._open_folder_btn = ctk.CTkButton(
            btn_row,
            text="Abrir Pasta",
            width=108,
            height=38,
            fg_color=(LIGHT_PALETTE.bg_card_alt, DARK_PALETTE.bg_card_alt),
            hover_color=(LIGHT_PALETTE.nav_hover_bg, DARK_PALETTE.border),
            text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
            border_width=1,
            border_color=(LIGHT_PALETTE.border, DARK_PALETTE.border),
            command=self._open_last_dir,
        )

        body = ctk.CTkFrame(card, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=20, pady=(16, 4))

        ctk.CTkLabel(
            body,
            text="Exportar Relatório Técnico",
            font=ctk.CTkFont(family=font_family(), size=18, weight="bold"),
            text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
        ).pack(anchor="w", pady=(0, 2))

        ctk.CTkLabel(
            body,
            text=f"Host: {self._snapshot.system.hostname} • Score de Saúde: {self._snapshot.diagnostic.score}%",
            font=ctk.CTkFont(family=font_family(), size=12),
            text_color=(LIGHT_PALETTE.text_secondary, DARK_PALETTE.text_secondary),
        ).pack(anchor="w", pady=(0, 12))

        # Formatos
        ctk.CTkLabel(
            body,
            text="Formatos de saída",
            font=ctk.CTkFont(family=font_family(), size=12, weight="bold"),
            text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
        ).pack(anchor="w", pady=(2, 6))

        fmt_row = ctk.CTkFrame(body, fg_color="transparent")
        fmt_row.pack(fill="x", pady=(0, 12))

        for var, label in (
            (self._chk_html, "HTML (Visual)"),
            (self._chk_csv, "CSV (Planilha)"),
            (self._chk_txt, "TXT (Texto)"),
        ):
            ctk.CTkCheckBox(
                fmt_row,
                text=label,
                variable=var,
                font=ctk.CTkFont(family=font_family(), size=12),
                fg_color=DARK_PALETTE.accent,
                hover_color=DARK_PALETTE.accent_hover,
            ).pack(side="left", padx=(0, 16))

        # Nome base
        ctk.CTkLabel(
            body,
            text="Nome base do arquivo",
            font=ctk.CTkFont(family=font_family(), size=12, weight="bold"),
            text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
        ).pack(anchor="w", pady=(2, 4))

        ctk.CTkEntry(
            body,
            textvariable=self._name_var,
            height=34,
            fg_color=(LIGHT_PALETTE.bg_input, DARK_PALETTE.bg_input),
            border_color=(LIGHT_PALETTE.border, DARK_PALETTE.border),
        ).pack(fill="x", pady=(0, 10))

        # Pasta de destino
        ctk.CTkLabel(
            body,
            text="Pasta de destino",
            font=ctk.CTkFont(family=font_family(), size=12, weight="bold"),
            text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
        ).pack(anchor="w", pady=(2, 4))

        dir_row = ctk.CTkFrame(body, fg_color="transparent")
        dir_row.pack(fill="x", pady=(0, 10))

        ctk.CTkEntry(
            dir_row,
            textvariable=self._dir_var,
            height=34,
            fg_color=(LIGHT_PALETTE.bg_input, DARK_PALETTE.bg_input),
            border_color=(LIGHT_PALETTE.border, DARK_PALETTE.border),
        ).pack(side="left", fill="x", expand=True, padx=(0, 8))

        ctk.CTkButton(
            dir_row,
            text="Escolher...",
            width=96,
            height=34,
            fg_color=(LIGHT_PALETTE.bg_card_alt, DARK_PALETTE.bg_card_alt),
            hover_color=(LIGHT_PALETTE.nav_hover_bg, DARK_PALETTE.border),
            text_color=(LIGHT_PALETTE.text_primary, DARK_PALETTE.text_primary),
            border_width=1,
            border_color=(LIGHT_PALETTE.border, DARK_PALETTE.border),
            command=self._choose_dir,
        ).pack(side="right")

        ctk.CTkCheckBox(
            body,
            text="Abrir relatório HTML (ou pasta) após exportar",
            variable=self._chk_open,
            font=ctk.CTkFont(family=font_family(), size=12),
            fg_color=DARK_PALETTE.accent,
            hover_color=DARK_PALETTE.accent_hover,
        ).pack(anchor="w", pady=(4, 10))

        self._status_lbl = ctk.CTkLabel(
            body,
            text="",
            font=ctk.CTkFont(family=font_family(), size=11),
            text_color=(LIGHT_PALETTE.text_secondary, DARK_PALETTE.text_secondary),
            wraplength=470,
            justify="left",
        )
        self._status_lbl.pack(anchor="w", pady=(2, 4))

    def _choose_dir(self) -> None:
        chosen = filedialog.askdirectory(initialdir=self._dir_var.get(), parent=self)
        if chosen:
            self._dir_var.set(chosen)

    def _open_last_dir(self) -> None:
        if self._last_dir and hasattr(os, "startfile"):
            try:
                os.startfile(str(self._last_dir))
            except OSError:
                pass

    def _do_export(self) -> None:
        formats: list[str] = []
        if self._chk_html.get():
            formats.append("html")
        if self._chk_csv.get():
            formats.append("csv")
        if self._chk_txt.get():
            formats.append("txt")

        if not formats:
            self._status_lbl.configure(
                text="Selecione ao menos um formato (HTML, CSV ou TXT).",
                text_color=(LIGHT_PALETTE.amber, DARK_PALETTE.amber),
            )
            return

        out_dir = Path(self._dir_var.get().strip() or (Path.cwd() / "reports"))
        base = self._name_var.get().strip() or build_default_basename(self._snapshot)

        try:
            files = export_reports(self._snapshot, out_dir, formats, base_name=base)
        except Exception as exc:
            self._status_lbl.configure(
                text=f"Erro ao gerar relatório: {exc}",
                text_color=(LIGHT_PALETTE.red, DARK_PALETTE.red),
            )
            return

        self._last_dir = out_dir
        names = ", ".join(p.name for p in files)
        self._status_lbl.configure(
            text=f"Relatório(s) salvo(s) em {out_dir}: {names}",
            text_color=(LIGHT_PALETTE.accent, DARK_PALETTE.accent),
        )
        self._open_folder_btn.pack(side="left")

        if self._chk_open.get() and hasattr(os, "startfile"):
            html_file = next((p for p in files if p.suffix.lower() == ".html"), None)
            target = html_file or (files[0] if files else out_dir)
            try:
                os.startfile(str(target))
            except OSError:
                pass
