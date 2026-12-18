
import os
import sys
import subprocess
import ctypes
import ctypes.wintypes
import base64
import datetime
import threading
import json
import re
import tempfile
from pathlib import Path
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk
from tkinter import messagebox
from tkinter import simpledialog

# ----------------------------------------------------------------------
# Integracao com o IT Diagnostic Tool (inventario)
# ----------------------------------------------------------------------
IT_TOOL_PATH = Path(__file__).resolve().parent / "IT Diagnostic Tool"
if IT_TOOL_PATH.is_dir() and str(IT_TOOL_PATH) not in sys.path:
    sys.path.insert(0, str(IT_TOOL_PATH))

DONATION_IATR = "000000"
MAX_IATR_LENGTH = 20
MAX_CLIENT_LENGTH = 150

_INVALID_PATH_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WINDOWS_RESERVED_NAMES = re.compile(r"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])$", re.IGNORECASE)
_IATR_PATTERN = re.compile(r"[0-9]{1,%d}" % MAX_IATR_LENGTH)


class InventoryError(Exception):
    """Erro do fluxo de inventario com titulo e mensagem prontos para o usuario."""

    def __init__(self, title, message):
        super().__init__(message)
        self.title = title
        self.message = message


def is_valid_iatr(iatr):
    return isinstance(iatr, str) and _IATR_PATTERN.fullmatch(iatr) is not None


def sanitize_path_segment(value):
    segment = _INVALID_PATH_CHARS.sub("_", str(value).strip())
    segment = segment.rstrip(". ")
    if _WINDOWS_RESERVED_NAMES.match(segment.split(".")[0]):
        segment = "_" + segment
    segment = segment[:150].rstrip(". ")
    if not segment or segment in (".", ".."):
        raise ValueError(f"Nome invalido para criacao de pasta: {value!r}")
    return segment


def is_admin():
    try:
        return ctypes.windll.shell32.IsUserAnAdmin()
    except:
        return False


if not is_admin():
    if getattr(sys, "frozen", False):
        _elevate_params = subprocess.list2cmdline(sys.argv[1:])
    else:
        _elevate_params = subprocess.list2cmdline(sys.argv)
    ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, _elevate_params, None, 1)
    sys.exit()


def run_powershell(code, title="SharkApp Execution"):
    replacements = {
        'ã': 'a', 'õ': 'o', 'ç': 'c', 'á': 'a', 'é': 'e', 'í': 'i', 'ó': 'o', 'ú': 'u',
        'â': 'a', 'ê': 'e', 'À': 'A', 'Á': 'A', 'Â': 'A', 'Ã': 'A', 'É': 'E', 'Ê': 'E',
        'Í': 'I', 'Ó': 'O', 'Ô': 'O', 'Õ': 'O', 'Ú': 'U', 'Ç': 'C'
    }

    ps_theme = (
        "$ui = $Host.UI.RawUI;\n"
        "$ui.WindowTitle = '" + title + "';\n"
        "$ui.BackgroundColor = 'Black';\n"
        "$ui.ForegroundColor = 'Gray';\n"
        "try { $sz = $ui.WindowSize; $sz.Width = 100; $sz.Height = 30; $ui.WindowSize = $sz } catch {}\n"
        "try { $bf = $ui.BufferSize; $bf.Width = 100; $ui.BufferSize = $bf } catch {}\n"
        "Clear-Host;\n"
        "Write-Host '';\n"
        "Write-Host '  ======================================' -ForegroundColor DarkCyan;\n"
        "Write-Host '    SharkApp  //  ' -NoNewLine -ForegroundColor Cyan;\n"
        "Write-Host '" + title + "' -ForegroundColor White;\n"
        "Write-Host '  ======================================' -ForegroundColor DarkCyan;\n"
        "Write-Host '';\n"
    )

    final_code = ps_theme + f"try {{\n{code}\n}} catch {{\n Write-Host 'ERRO FATAL:' $_.Exception.Message -ForegroundColor Red\n}}\nWrite-Host ''\nWrite-Host '  ======================================' -ForegroundColor DarkCyan\nWrite-Host -NoNewLine '  Pressione qualquer tecla para fechar...' -ForegroundColor DarkGray\n$null = $Host.UI.RawUI.ReadKey('NoEcho,IncludeKeyDown')\n"

    for k, v in replacements.items():
        final_code = final_code.replace(k, v)

    encoded = base64.b64encode(final_code.encode('utf-16-le')).decode('ascii')
    subprocess.call(["powershell.exe", "-NoProfile", "-WindowStyle", "Normal", "-EncodedCommand", encoded])


def set_dark_titlebar(window):
    try:
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
        value = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(value), 4)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 19, ctypes.byref(value), 4)
    except Exception:
        pass


def format_report_date(value):
    """Formata timestamps ISO retornados pela API para dd/mm/aaaa hh:mm."""
    if not value:
        return ""
    raw = str(value).strip()
    try:
        iso = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
        dt = datetime.datetime.fromisoformat(iso)
        if dt.tzinfo is not None:
            dt = dt.astimezone()
        return dt.strftime("%d/%m/%Y %H:%M")
    except Exception:
        return raw[:16].replace("T", " ")


def attach_tooltip(widget, text):
    """Exibe tooltip compacto escuro ao passar o mouse sobre um widget."""
    tip_state = {"win": None, "after_id": None}

    def hide_tip(event=None):
        if tip_state["after_id"] is not None:
            try:
                widget.after_cancel(tip_state["after_id"])
            except tk.TclError:
                pass
            tip_state["after_id"] = None
        if tip_state["win"] is not None:
            try:
                tip_state["win"].destroy()
            except tk.TclError:
                pass
            tip_state["win"] = None

    def show_tip():
        tip_state["after_id"] = None
        try:
            if not widget.winfo_exists() or tip_state["win"] is not None:
                return
            tip = tk.Toplevel(widget)
            tip.wm_overrideredirect(True)
            tip.configure(bg="#30363d")
            lbl = tk.Label(
                tip,
                text=text,
                font=("Segoe UI", 8),
                fg="#e6edf3",
                bg="#161b22",
                padx=7,
                pady=3,
            )
            lbl.pack(padx=1, pady=1)
            x = widget.winfo_rootx() + max(0, (widget.winfo_width() - 40) // 2)
            y = widget.winfo_rooty() + widget.winfo_height() + 5
            tip.wm_geometry(f"+{x}+{y}")
            tip_state["win"] = tip
        except tk.TclError:
            pass

    def on_enter(event=None):
        hide_tip()
        try:
            tip_state["after_id"] = widget.after(350, show_tip)
        except tk.TclError:
            pass

    widget.bind("<Enter>", on_enter, add="+")
    widget.bind("<Leave>", hide_tip, add="+")
    widget.bind("<ButtonPress>", hide_tip, add="+")
    widget.bind("<Destroy>", hide_tip, add="+")


def bind_button_hover(btn, normal_bg, hover_bg):
    """Aplica destaque de hover respeitando o estado disabled do botao."""
    def on_enter(event=None):
        try:
            if str(btn.cget("state")) != "disabled":
                btn.config(bg=hover_bg)
        except tk.TclError:
            pass

    def on_leave(event=None):
        try:
            btn.config(bg=normal_bg)
        except tk.TclError:
            pass

    btn.bind("<Enter>", on_enter, add="+")
    btn.bind("<Leave>", on_leave, add="+")


_LOADED_HICONS = {}


def set_app_user_model_id(app_id="SharkWS.App"):
    if os.name != "nt":
        return
    try:
        shell32 = ctypes.windll.shell32
        shell32.SetCurrentProcessExplicitAppUserModelID.argtypes = [ctypes.wintypes.LPCWSTR]
        shell32.SetCurrentProcessExplicitAppUserModelID.restype = ctypes.c_long
        shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except Exception:
        pass


def set_window_taskbar_icon(window, icon_path):
    if os.name != "nt" or not icon_path or not os.path.exists(icon_path):
        return
    try:
        user32 = ctypes.windll.user32
        user32.GetParent.argtypes = [ctypes.wintypes.HWND]
        user32.GetParent.restype = ctypes.wintypes.HWND
        user32.GetSystemMetrics.argtypes = [ctypes.c_int]
        user32.GetSystemMetrics.restype = ctypes.c_int
        user32.LoadImageW.argtypes = [
            ctypes.wintypes.HINSTANCE,
            ctypes.wintypes.LPCWSTR,
            ctypes.wintypes.UINT,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.wintypes.UINT,
        ]
        user32.LoadImageW.restype = ctypes.wintypes.HANDLE
        user32.SendMessageW.argtypes = [
            ctypes.wintypes.HWND,
            ctypes.wintypes.UINT,
            ctypes.wintypes.WPARAM,
            ctypes.wintypes.LPARAM,
        ]
        user32.SendMessageW.restype = ctypes.c_ssize_t

        norm_path = os.path.abspath(icon_path)
        cached = _LOADED_HICONS.get(norm_path)
        if cached is None:
            IMAGE_ICON = 1
            LR_LOADFROMFILE = 0x0010
            big_w = user32.GetSystemMetrics(11) or 32
            big_h = user32.GetSystemMetrics(12) or 32
            small_w = user32.GetSystemMetrics(49) or 16
            small_h = user32.GetSystemMetrics(50) or 16
            hicon_big = user32.LoadImageW(None, norm_path, IMAGE_ICON, big_w, big_h, LR_LOADFROMFILE)
            hicon_small = user32.LoadImageW(None, norm_path, IMAGE_ICON, small_w, small_h, LR_LOADFROMFILE)
            cached = (hicon_big, hicon_small)
            _LOADED_HICONS[norm_path] = cached

        hicon_big, hicon_small = cached
        hwnd = user32.GetParent(window.winfo_id()) or window.winfo_id()
        WM_SETICON = 0x0080
        if hicon_small:
            user32.SendMessageW(hwnd, WM_SETICON, 0, hicon_small)
            user32.SendMessageW(hwnd, WM_SETICON, 2, hicon_small)
        if hicon_big:
            user32.SendMessageW(hwnd, WM_SETICON, 1, hicon_big)
    except Exception:
        pass


class CustomButton(tk.Frame):
    def __init__(self, parent, num, icon_char, title, desc, command, *args, **kwargs):
        super().__init__(parent, bg="#1e242c", bd=1, relief="solid", highlightbackground="#334155", highlightthickness=1, cursor="hand2")
        self.command = command
        self.config(width=200, height=180)
        self.pack_propagate(False)
        self.grid_propagate(False)

        self.bind("<Enter>", self.on_enter)
        self.bind("<Leave>", self.on_leave)
        self.bind("<Button-1>", self.on_click)

        self.lbl_icon = tk.Label(self, text=icon_char, font=("Segoe UI Emoji", 26), bg="#1e242c", fg="#d1d5db", cursor="hand2")
        self.lbl_icon.pack(pady=(15, 5))
        self.lbl_icon.bind("<Button-1>", self.on_click)
        self.lbl_icon.bind("<Enter>", self.on_enter)
        self.lbl_icon.bind("<Leave>", self.on_leave)

        self.lbl_title = tk.Label(self, text=f"{num}. {title}", font=("Segoe UI", 11, "bold"), bg="#1e242c", fg="#f9fafb", cursor="hand2")
        self.lbl_title.pack(pady=(0, 5))
        self.lbl_title.bind("<Button-1>", self.on_click)
        self.lbl_title.bind("<Enter>", self.on_enter)
        self.lbl_title.bind("<Leave>", self.on_leave)

        self.lbl_desc = tk.Label(self, text=desc, font=("Segoe UI", 8), bg="#1e242c", fg="#9ca3af", wraplength=170, justify="center", cursor="hand2")
        self.lbl_desc.pack(padx=10, pady=(0, 10))
        self.lbl_desc.bind("<Button-1>", self.on_click)
        self.lbl_desc.bind("<Enter>", self.on_enter)
        self.lbl_desc.bind("<Leave>", self.on_leave)

    def on_enter(self, event):
        self.configure(bg="#2a333f", highlightbackground="#475569")
        self.lbl_icon.configure(bg="#2a333f", fg="#ffffff")
        self.lbl_title.configure(bg="#2a333f")
        self.lbl_desc.configure(bg="#2a333f")

    def on_leave(self, event):
        self.configure(bg="#1e242c", highlightbackground="#334155")
        self.lbl_icon.configure(bg="#1e242c", fg="#d1d5db")
        self.lbl_title.configure(bg="#1e242c")
        self.lbl_desc.configure(bg="#1e242c")

    def on_click(self, event):
        self.command()


class SharkApp(tk.Tk):
    def __init__(self):
        set_app_user_model_id("SharkWS.App")
        super().__init__()

        self.attributes('-alpha', 0.0)
        self.title("SharkApp")
        self.geometry("950x750")
        self.configure(bg="#111418")

        if getattr(sys, 'frozen', False):
            self.base_path = os.path.dirname(sys.executable)
        else:
            self.base_path = os.path.dirname(os.path.abspath(__file__))
        self.bundle_path = getattr(sys, '_MEIPASS', self.base_path)

        self.employee_file = Path(self.base_path) / "employee.json"
        self._inventory_running = False
        self._sync_running = False
        self._loading_status_label = None

        self._icon_path = self._resource_path("icon3.ico")
        if self._icon_path and os.path.exists(self._icon_path):
            try:
                self.iconbitmap(default=self._icon_path)
                self.iconbitmap(self._icon_path)
            except tk.TclError:
                pass

        self.header_icon = None
        try:
            png_path = self._resource_path("icon3.png")
            if png_path:
                self.header_icon = tk.PhotoImage(file=png_path)
        except:
            pass

        self.scripts = {}

        self.scripts["bios_key"] = (
            "$key=(Get-CimInstance -ClassName 'SoftwareLicensingService').OA3xOriginalProductKey\n"
            "if([string]::IsNullOrWhiteSpace($key)) {\n"
            "    Write-Host 'Chave nao encontrada na BIOS.' -ForegroundColor Red\n"
            "} else {\n"
            "    Write-Host 'Chave encontrada:' $key -ForegroundColor Green\n"
            "    Write-Host 'Instalando chave...'\n"
            "    cscript //nologo $env:windir\\system32\\sl" + "mgr.vbs /ipk $key > $null\n"
            "    Write-Host 'Ativando o Windows...'\n"
            "    cscript //nologo $env:windir\\system32\\sl" + "mgr.vbs /ato > $null\n"
            "    Write-Host 'Ativacao concluida.' -ForegroundColor Green\n"
            "}\n"
        )

        self.scripts["winget"] = r"""
Write-Host 'Verificando e instalando atualizacoes (Winget)...' -ForegroundColor Cyan
winget update --all --include-unknown --accept-package-agreements --accept-source-agreements
"""

        self.scripts["sfc"] = r"""
Write-Host '============================================================'
Write-Host '         REPARAR ARQUIVOS DO SISTEMA (SFC + DISM)'
Write-Host '============================================================'
Write-Host ''
Write-Host '  [1/2] Reparando imagem do Windows (DISM)...' -ForegroundColor Cyan
Write-Host '  Aguarde, isso pode levar varios minutos.'
Write-Host ''
DISM /Online /Cleanup-Image /RestoreHealth
if ($LASTEXITCODE -ne 0) {
    Write-Host ''
    Write-Host '  Aviso: DISM nao concluiu com sucesso. Continuando com SFC...' -ForegroundColor Yellow
}
Write-Host ''
Write-Host '============================================================'
Write-Host '  [2/2] Verificando arquivos do sistema (SFC)...' -ForegroundColor Cyan
Write-Host '  Aguarde, isso pode levar alguns minutos.'
Write-Host ''
sfc /scannow
Write-Host ''
Write-Host '  Verificacao e reparo concluidos!' -ForegroundColor Green
Write-Host '============================================================'
"""

        self.scripts["chkdsk"] = r"""
while ($true) {
    Clear-Host
    Write-Host '============================================================' -ForegroundColor Green
    Write-Host '             VERIFICACAO DE DISCO (CHKDSK)' -ForegroundColor Yellow
    Write-Host '============================================================' -ForegroundColor Green
    Write-Host ''
    Write-Host '  [1]  Corrigir erros do disco        (chkdsk /f)' -ForegroundColor Green
    Write-Host '  [2]  Recuperar setores defeituosos  (chkdsk /r)' -ForegroundColor Green
    Write-Host '  [3]  Reparo completo                (chkdsk /f /r /x)' -ForegroundColor Green
    Write-Host '  [4]  Verificar disco especifico' -ForegroundColor Green
    Write-Host '  [0]  Voltar ao menu' -ForegroundColor Yellow
    Write-Host -NoNewLine '  Pressione a tecla correspondente: ' -ForegroundColor Yellow

    while ($true) {
        $key = $Host.UI.RawUI.ReadKey('NoEcho,IncludeKeyDown')
        $choice = $key.Character.ToString()
        if ('1','2','3','4','0' -contains $choice) {
            Write-Host $choice
            break
        }
    }

    if ($choice -eq '1') {
        Write-Host ''
        Write-Host "  Solicitando chkdsk /f para $($env:SystemDrive)..."
        chkdsk $env:SystemDrive /f
        Write-Host ''
        cmd /c pause
    } elseif ($choice -eq '2') {
        Write-Host ''
        Write-Host "  Solicitando chkdsk /r para $($env:SystemDrive)..."
        chkdsk $env:SystemDrive /r
        Write-Host ''
        cmd /c pause
    } elseif ($choice -eq '3') {
        Write-Host ''
        Write-Host "  Solicitando chkdsk /f /r /x para $($env:SystemDrive)..."
        chkdsk $env:SystemDrive /f /r /x
        Write-Host ''
        cmd /c pause
    } elseif ($choice -eq '4') {
        Write-Host ''
        $letra = Read-Host '  Digite a letra do disco (ex: D)'
        Write-Host ''
        chkdsk "$letra`:" /f /r /x
        Write-Host ''
        cmd /c pause
    } elseif ($choice -eq '0') {
        break
    }
}
"""

        self.scripts["network"] = r"""
while ($true) {
    Clear-Host
    Write-Host '============================================================' -ForegroundColor Green
    Write-Host '             DIAGNOSTICO DE REDE' -ForegroundColor Yellow
    Write-Host '============================================================' -ForegroundColor Green
    Write-Host ''
    Write-Host '  [1]  Configuracoes basicas           (ipconfig)' -ForegroundColor Green
    Write-Host '  [2]  Detalhes completos              (ipconfig /all)' -ForegroundColor Green
    Write-Host '  [3]  Liberar IP                      (ipconfig /release)' -ForegroundColor Green
    Write-Host '  [4]  Renovar IP                      (ipconfig /renew)' -ForegroundColor Green
    Write-Host '  [5]  Liberar e renovar IP (reset)' -ForegroundColor Green
    Write-Host '  [6]  Ver endereco MAC                (getmac)' -ForegroundColor Green
    Write-Host '  [7]  Ping em host' -ForegroundColor Green
    Write-Host '  [0]  Voltar ao menu' -ForegroundColor Yellow
    Write-Host -NoNewLine '  Pressione a tecla correspondente: ' -ForegroundColor Yellow

    while ($true) {
        $key = $Host.UI.RawUI.ReadKey('NoEcho,IncludeKeyDown')
        $choice = $key.Character.ToString()
        if ('1','2','3','4','5','6','7','0' -contains $choice) {
            Write-Host $choice
            break
        }
    }

    if ($choice -eq '1') {
        Write-Host ''
        ipconfig
        Write-Host ''
        cmd /c pause
    } elseif ($choice -eq '2') {
        Write-Host ''
        ipconfig /all
        Write-Host ''
        cmd /c pause
    } elseif ($choice -eq '3') {
        Write-Host ''
        ipconfig /release
        Write-Host ''
        cmd /c pause
    } elseif ($choice -eq '4') {
        Write-Host ''
        ipconfig /renew
        Write-Host ''
        cmd /c pause
    } elseif ($choice -eq '5') {
        Write-Host ''
        Write-Host '  Liberando IP...'
        ipconfig /release
        Write-Host '  Renovando IP...'
        ipconfig /renew
        Write-Host ''
        cmd /c pause
    } elseif ($choice -eq '6') {
        Write-Host ''
        getmac
        Write-Host ''
        cmd /c pause
    } elseif ($choice -eq '7') {
        Write-Host ''
        $host_ip = Read-Host '  Digite o hostname ou IP'
        Write-Host ''
        ping $host_ip
        Write-Host ''
        cmd /c pause
    } elseif ($choice -eq '0') {
        break
    }
}
"""

        self.scripts["titus"] = (
            "Write-Host 'Abrindo Chris Titus Tool... aguarde.' -ForegroundColor Cyan\n"
            "i" + "w" + "r -useb https://chris" + "titus.com/win | i" + "e" + "x\n"
        )

        self.build_ui()
        self._refresh_pending_banner()
        self.update()
        set_dark_titlebar(self)
        set_window_taskbar_icon(self, self._icon_path)
        self.attributes('-alpha', 1.0)
        self.after(800, lambda: self.start_pending_sync(silent_if_offline=True))

        self.script_titles = {
            "bios_key": (1, "Ativacao (BIOS)"),
            "winget": (2, "Atualizar Aplicativos"),
            "sfc": (3, "Reparar Sistema"),
            "chkdsk": (4, "Verificar Disco"),
            "network": (5, "Diagnostico de Rede"),
            "inventory": (6, "Criar Inventario"),
            "titus": (7, "Chris Titus Tool")
        }

        self._loading_overlay = None
        self._spinner_running = False
        self._spinner_angle = 0

    def show_loading(self, script_key):
        num, title = self.script_titles.get(script_key, (0, script_key))
        overlay = tk.Frame(self, bg="#111418")
        overlay.place(relx=0, rely=0, relwidth=1, relheight=1)
        center = tk.Frame(overlay, bg="#111418")
        center.place(relx=0.5, rely=0.45, anchor="center")
        spinner_size = 60
        spinner = tk.Canvas(center, width=spinner_size, height=spinner_size, bg="#111418", highlightthickness=0)
        spinner.pack(pady=(0, 20))
        loading_text = tk.Label(center, text=f"Carregando Opcao {num}...", font=("Segoe UI", 16, "bold"), fg="#60a5fa", bg="#111418")
        loading_text.pack(pady=(0, 8))
        title_text = tk.Label(center, text=title, font=("Segoe UI", 12), fg="#9ca3af", bg="#111418")
        title_text.pack()
        self._loading_overlay = overlay
        self._loading_status_label = title_text
        self._spinner_canvas = spinner
        self._spinner_size = spinner_size
        self._spinner_running = True
        self._spinner_angle = 0
        self._animate_spinner()

    def _animate_spinner(self):
        if not self._spinner_running or self._loading_overlay is None:
            return
        c = self._spinner_canvas
        s = self._spinner_size
        pad = 6
        c.delete("spinner")
        c.create_oval(pad, pad, s - pad, s - pad, outline="#1e293b", width=4, tags="spinner")
        c.create_arc(pad, pad, s - pad, s - pad, start=self._spinner_angle, extent=90,
                     outline="#3b82f6", width=4, style="arc", tags="spinner")
        self._spinner_angle = (self._spinner_angle + 12) % 360
        self.after(30, self._animate_spinner)

    def update_loading_status(self, text):
        lbl = getattr(self, "_loading_status_label", None)
        if lbl is None:
            return
        try:
            if lbl.winfo_exists():
                lbl.config(text=text)
        except tk.TclError:
            pass

    def hide_loading(self):
        self._spinner_running = False
        self._loading_status_label = None
        if self._loading_overlay:
            self._loading_overlay.destroy()
            self._loading_overlay = None

    def _resource_path(self, filename):
        for root in (self.base_path, self.bundle_path):
            candidate = os.path.join(root, filename)
            if os.path.exists(candidate):
                return candidate
        return None

    def _apply_window_icon(self, window):
        if self._icon_path and os.path.exists(self._icon_path):
            try:
                window.iconbitmap(self._icon_path)
            except tk.TclError:
                pass
            set_window_taskbar_icon(window, self._icon_path)

    # ------------------------------------------------------------------
    # INVENTARIO (opcao 7): IT Diagnostic Tool + API Node.js
    # ------------------------------------------------------------------

    def load_device_config(self):
        try:
            from api_client import EMPLOYEES, validate_device_id, normalize_api_base_url
        except Exception as e:
            raise InventoryError(
                "Erro ao carregar api_client",
                f"Nao foi possivel carregar o modulo api_client.py.\n\nDetalhes: {e}"
            )

        path = self.employee_file
        if not path.is_file():
            raise InventoryError(
                "employee.json ausente",
                f"O arquivo de configuracao do HD nao foi encontrado:\n{path}\n\n"
                "Solicite o arquivo employee.json individual deste HD ao administrador."
            )

        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
            raise InventoryError(
                "employee.json invalido",
                f"Nao foi possivel ler o arquivo:\n{path}\n\nDetalhes: {e}"
            )

        if not isinstance(data, dict):
            raise InventoryError(
                "employee.json invalido",
                f"O arquivo precisa conter um objeto JSON valido:\n{path}"
            )

        name = data.get("employee_name")
        if not isinstance(name, str) or not name.strip():
            raise InventoryError(
                "employee.json invalido",
                f"O campo \"employee_name\" esta ausente ou vazio em:\n{path}"
            )

        name = name.strip()
        if name not in EMPLOYEES:
            raise InventoryError(
                "Funcionario invalido",
                f"O funcionario \"{name}\" nao esta autorizado.\n\n"
                f"Funcionarios autorizados:\n{', '.join(EMPLOYEES)}\n\n"
                f"Corrija o arquivo:\n{path}"
            )

        raw_device_id = data.get("device_id")
        try:
            device_id = validate_device_id(raw_device_id)
        except ValueError as e:
            raise InventoryError(
                "device_id ausente ou invalido",
                f"O identificador exclusivo do HD (\"device_id\") esta ausente ou invalido em:\n{path}\n\n"
                f"{e}\n\nSolicite a atualizacao do employee.json deste HD ao administrador."
            )

        try:
            api_base_url = normalize_api_base_url(data.get("api_base_url"))
        except ValueError as e:
            raise InventoryError(
                "URL da API invalida",
                f"O campo \"api_base_url\" em {path} e invalido.\n\n{e}"
            )

        from api_client import TEMP_IP_START_DEFAULT, TEMP_IP_END_DEFAULT
        temp_ip_start = data.get("temp_ip_start", TEMP_IP_START_DEFAULT)
        temp_ip_end = data.get("temp_ip_end", TEMP_IP_END_DEFAULT)
        if not isinstance(temp_ip_start, int) or isinstance(temp_ip_start, bool) or not (2 <= temp_ip_start <= 254):
            temp_ip_start = TEMP_IP_START_DEFAULT
        if not isinstance(temp_ip_end, int) or isinstance(temp_ip_end, bool) or not (2 <= temp_ip_end <= 254):
            temp_ip_end = TEMP_IP_END_DEFAULT
        if temp_ip_start > temp_ip_end:
            temp_ip_start = TEMP_IP_START_DEFAULT
            temp_ip_end = TEMP_IP_END_DEFAULT

        return {
            "employee_name": name,
            "device_id": device_id,
            "api_base_url": api_base_url,
            "temp_ip_start": temp_ip_start,
            "temp_ip_end": temp_ip_end,
        }

    def load_employee(self):
        return self.load_device_config()["employee_name"]

    def _ask_text(self, title, prompt, initial=""):
        dialog = tk.Toplevel(self)
        dialog.withdraw()
        dialog.title(title)
        dialog.configure(bg="#111418")
        dialog.resizable(False, False)
        dialog.transient(self)
        icon_path = self._resource_path("icon3.ico")
        if icon_path and os.path.exists(icon_path):
            try:
                dialog.iconbitmap(icon_path)
            except tk.TclError:
                pass

        result = {"value": None}
        frame = tk.Frame(dialog, bg="#111418", padx=24, pady=20)
        frame.pack(fill="both", expand=True)

        tk.Label(frame, text=prompt, font=("Segoe UI", 11, "bold"), fg="#f3f4f6", bg="#111418",
                 justify="left", wraplength=360).pack(anchor="w", pady=(0, 10))

        var = tk.StringVar(value=initial)
        entry = tk.Entry(frame, textvariable=var, font=("Segoe UI", 11), bg="#1e242c", fg="#f9fafb",
                         insertbackground="#f9fafb", relief="flat", highlightthickness=1,
                         highlightbackground="#334155", highlightcolor="#3b82f6", width=36)
        entry.pack(fill="x", ipady=6)

        btn_row = tk.Frame(frame, bg="#111418")
        btn_row.pack(fill="x", pady=(16, 0))

        def confirm(event=None):
            result["value"] = var.get()
            dialog.destroy()

        def cancel(event=None):
            dialog.destroy()

        tk.Button(btn_row, text="Cancelar", command=cancel, font=("Segoe UI", 10), bg="#1e242c", fg="#d1d5db",
                  activebackground="#2a333f", activeforeground="#ffffff", relief="flat", padx=14, pady=4,
                  cursor="hand2").pack(side="right")
        tk.Button(btn_row, text="OK", command=confirm, font=("Segoe UI", 10, "bold"), bg="#3b82f6", fg="#ffffff",
                  activebackground="#2563eb", activeforeground="#ffffff", relief="flat", padx=20, pady=4,
                  cursor="hand2").pack(side="right", padx=(0, 8))

        dialog.bind("<Return>", confirm)
        dialog.bind("<KP_Enter>", confirm)
        dialog.bind("<Escape>", cancel)
        dialog.protocol("WM_DELETE_WINDOW", cancel)
        dialog.update_idletasks()
        x = self.winfo_rootx() + (self.winfo_width() - dialog.winfo_reqwidth()) // 2
        y = self.winfo_rooty() + (self.winfo_height() - dialog.winfo_reqheight()) // 3
        dialog.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        dialog.deiconify()
        dialog.update_idletasks()
        set_dark_titlebar(dialog)
        self._apply_window_icon(dialog)
        entry.focus_set()
        entry.select_range(0, "end")
        try:
            dialog.grab_set()
        except tk.TclError:
            pass
        self.wait_window(dialog)
        return result["value"]

    def _prompt_client_name(self):
        value = ""
        while True:
            value = self._ask_text("Criar Inventario - Cliente", "Digite o nome do cliente:", value)
            if value is None:
                return None
            value = value.strip()
            if not value:
                messagebox.showwarning("Cliente nao informado", "Informe o nome do cliente para continuar.", parent=self)
                continue
            if len(value) > MAX_CLIENT_LENGTH:
                messagebox.showwarning("Cliente invalido",
                                       f"O nome do cliente deve ter no maximo {MAX_CLIENT_LENGTH} caracteres.", parent=self)
                continue
            try:
                sanitize_path_segment(value)
            except ValueError:
                messagebox.showwarning("Cliente invalido",
                                       "O nome do cliente nao pode ser usado como nome de pasta.\n"
                                       "Utilize letras e/ou numeros.", parent=self)
                continue
            return value

    def _prompt_iatr(self):
        value = ""
        while True:
            value = self._ask_text("Criar Inventario - IATR",
                                   f"Digite o numero do IATR (somente numeros).\n"
                                   f"Use {DONATION_IATR} para doacao.", value)
            if value is None:
                return None
            value = value.strip()
            if not is_valid_iatr(value):
                messagebox.showwarning("IATR invalido",
                                       f"O IATR deve conter somente numeros (0-9), "
                                       f"com 1 a {MAX_IATR_LENGTH} digitos.", parent=self)
                continue
            return value

    def _prompt_provisioning_code(self, device_config, notice=None, is_error=False):
        from api_client import get_local_machine_name

        dialog = tk.Toplevel(self)
        dialog.withdraw()
        dialog.title("Ativacao do Dispositivo - SharkApp")
        dialog.configure(bg="#111418")
        dialog.resizable(False, False)
        dialog.transient(self)
        icon_path = self._resource_path("icon3.ico")
        if icon_path and os.path.exists(icon_path):
            try:
                dialog.iconbitmap(icon_path)
            except tk.TclError:
                pass

        result = {"value": None}
        frame = tk.Frame(dialog, bg="#111418", padx=24, pady=20)
        frame.pack(fill="both", expand=True)

        tk.Label(
            frame,
            text="Ativacao Segura do Dispositivo",
            font=("Segoe UI", 13, "bold"),
            fg="#f9fafb",
            bg="#111418",
            justify="left",
        ).pack(anchor="w", pady=(0, 6))

        machine = get_local_machine_name() or "Desconhecido"
        info_text = (
            f"Funcionario: {device_config['employee_name']}\n"
            f"Dispositivo (HD): {device_config['device_id']}\n"
            f"Computador atual: {machine}"
        )
        tk.Label(
            frame, text=info_text, font=("Segoe UI", 9), fg="#9ca3af",
            bg="#111418", justify="left"
        ).pack(anchor="w", pady=(0, 12))

        if notice:
            banner_bg = "#3b171b" if is_error else "#17253b"
            banner_fg = "#fca5a5" if is_error else "#93c5fd"
            tk.Label(
                frame, text=notice, font=("Segoe UI", 9), fg=banner_fg,
                bg=banner_bg, justify="left", wraplength=400, padx=10, pady=8
            ).pack(fill="x", pady=(0, 12))

        tk.Label(
            frame,
            text="Digite ou cole o codigo de provisionamento de uso unico\nfornecido pelo administrador (TI):",
            font=("Segoe UI", 10, "bold"), fg="#f3f4f6", bg="#111418",
            justify="left", wraplength=400,
        ).pack(anchor="w", pady=(0, 8))

        var = tk.StringVar(value="")
        entry = tk.Entry(
            frame, textvariable=var, font=("Consolas", 11, "bold"),
            bg="#1e242c", fg="#f9fafb", insertbackground="#f9fafb",
            relief="flat", highlightthickness=1, highlightbackground="#334155",
            highlightcolor="#3b82f6", show="•", width=40,
        )
        entry.pack(fill="x", ipady=7)

        btn_row = tk.Frame(frame, bg="#111418")
        btn_row.pack(fill="x", pady=(16, 0))

        def confirm(event=None):
            code_val = var.get().strip()
            if not code_val:
                messagebox.showwarning(
                    "Codigo nao informado",
                    "Informe o codigo de provisionamento para continuar.",
                    parent=dialog,
                )
                entry.focus_set()
                return
            result["value"] = code_val
            dialog.destroy()

        def cancel(event=None):
            dialog.destroy()

        tk.Button(
            btn_row, text="Cancelar", command=cancel, font=("Segoe UI", 10),
            bg="#1e242c", fg="#d1d5db", activebackground="#2a333f",
            activeforeground="#ffffff", relief="flat", padx=14, pady=5,
            cursor="hand2",
        ).pack(side="right")

        tk.Button(
            btn_row, text="Ativar", command=confirm, font=("Segoe UI", 10, "bold"),
            bg="#3b82f6", fg="#ffffff", activebackground="#2563eb",
            activeforeground="#ffffff", relief="flat", padx=20, pady=5,
            cursor="hand2",
        ).pack(side="right", padx=(0, 8))

        dialog.bind("<Return>", confirm)
        dialog.bind("<KP_Enter>", confirm)
        dialog.bind("<Escape>", cancel)
        dialog.protocol("WM_DELETE_WINDOW", cancel)
        dialog.update_idletasks()
        x = self.winfo_rootx() + (self.winfo_width() - dialog.winfo_reqwidth()) // 2
        y = self.winfo_rooty() + (self.winfo_height() - dialog.winfo_reqheight()) // 3
        dialog.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        dialog.deiconify()
        dialog.update_idletasks()
        set_dark_titlebar(dialog)
        self._apply_window_icon(dialog)
        entry.focus_set()
        try:
            dialog.grab_set()
        except tk.TclError:
            pass
        self.wait_window(dialog)
        return result["value"]

    def _ensure_device_provisioned(self, device_config, initial_notice=None, initial_is_error=False):
        from api_client import (
            AuthenticationError,
            NON_RETRYABLE_AUTH_ERRORS,
            ProvisioningError,
            delete_device_credential,
            get_device_credential,
            get_local_machine_name,
            provision_device,
            try_auto_provision_from_hd,
            validate_device_credential,
        )

        device_id = device_config["device_id"]
        employee_name = device_config["employee_name"]
        api_base_url = device_config["api_base_url"]
        machine_name = get_local_machine_name()
        notice = initial_notice
        is_error = initial_is_error

        if notice is None:
            existing_token = None
            try:
                existing_token = get_device_credential(device_id)
            except Exception as e:
                raise InventoryError(
                    "Erro no Gerenciador de Credenciais",
                    f"Nao foi possivel acessar o Gerenciador de Credenciais do Windows.\n\nDetalhes: {e}"
                )

            if existing_token:
                try:
                    validate_device_credential(
                        device_id=device_id,
                        employee_name=employee_name,
                        api_base_url=api_base_url,
                        base_path=self.base_path,
                    )
                    return True
                except AuthenticationError as auth_err:
                    delete_device_credential(device_id)
                    if auth_err.code in NON_RETRYABLE_AUTH_ERRORS:
                        raise InventoryError(
                            "Dispositivo nao autorizado",
                            f"{auth_err.message}\n\nContate o administrador de TI para verificar o status deste HD."
                        )
                    if auth_err.code == "CREDENTIAL_REVOKED":
                        reativar = messagebox.askyesno(
                            "Credencial deste computador revogada",
                            f"A credencial deste computador foi revogada pelo administrador.\n\n"
                            f"Deseja tentar nova ativacao com o HD \"{device_id}\"?",
                            icon="warning", default="yes", parent=self,
                        )
                        if not reativar:
                            return False
                    notice = (
                        f"A credencial armazenada nao e mais valida ({auth_err.message}).\n"
                        "Tentando nova ativacao autorizada para este computador."
                    )
                    is_error = True
                except RuntimeError as net_err:
                    raise InventoryError(
                        "Falha de conexao com a API",
                        f"{net_err}\n\nVerifique se o servidor SHARK-API esta acessivel em {api_base_url}."
                    )

        try:
            auto_result = try_auto_provision_from_hd(
                base_path=self.base_path,
                device_id=device_id,
                employee_name=employee_name,
                machine_name=machine_name,
                api_base_url=api_base_url,
            )
            if auto_result is not None:
                return True
        except ProvisioningError as prov_err:
            raise InventoryError(
                "Ativacao do HD recusada",
                f"{prov_err.message}\n\nContate o administrador de TI caso o HD tenha sido revogado, desativado ou substituido."
            )
        except RuntimeError as net_err:
            raise InventoryError(
                "Falha de conexao com a API",
                f"{net_err}\n\nVerifique se o servidor SHARK-API esta acessivel em {api_base_url}."
            )

        use_manual = messagebox.askyesno(
            "Autorizacao do HD ausente",
            f"O arquivo de autorizacao automatica (device.auth) nao foi encontrado para o HD \"{device_id}\".\n\n"
            "Deseja informar manualmente um codigo fornecido pelo administrador (TI)?",
            icon="warning", default="no", parent=self,
        )
        if not use_manual:
            return False

        if notice is None:
            notice = (
                "Arquivo device.auth ausente neste HD.\n"
                "Informe o codigo de autorizacao fornecido pelo administrador."
            )
            is_error = False

        while True:
            code = self._prompt_provisioning_code(
                device_config, notice=notice, is_error=is_error
            )
            if code is None:
                return False

            try:
                provision_device(
                    device_id=device_id,
                    employee_name=employee_name,
                    provisioning_code=code,
                    machine_name=machine_name,
                    api_base_url=api_base_url,
                    base_path=self.base_path,
                )
            except ProvisioningError as prov_err:
                if prov_err.code in NON_RETRYABLE_AUTH_ERRORS or prov_err.code == "PROVISIONING_CODE_REVOKED":
                    raise InventoryError(
                        "Ativacao do HD recusada",
                        f"{prov_err.message}\n\nContate o administrador de TI."
                    )
                notice = prov_err.message
                is_error = True
                continue
            except RuntimeError as net_err:
                messagebox.showerror(
                    "Falha de conexao com a API",
                    f"{net_err}\n\nVerifique a conexao com {api_base_url} e tente novamente.",
                    parent=self,
                )
                return False
            except Exception as exc:
                messagebox.showerror(
                    "Falha na ativacao",
                    f"Nao foi possivel salvar a credencial no Windows.\n\nDetalhes: {exc}",
                    parent=self,
                )
                return False

            messagebox.showinfo(
                "Dispositivo ativado",
                f"Credencial individual ativada e salva no Gerenciador de Credenciais do Windows.\n\n"
                f"Funcionario: {employee_name}\n"
                f"Dispositivo: {device_id}",
                parent=self,
            )
            return True

    def _ask_yes_no_from_worker(self, title, message, icon="warning", default="no"):
        answer = {"value": False}
        done = threading.Event()

        def ask():
            try:
                answer["value"] = messagebox.askyesno(
                    title, message, icon=icon, default=default, parent=self
                )
            except Exception:
                answer["value"] = False
            finally:
                done.set()

        self.after(0, ask)
        done.wait()
        return answer["value"]

    def _ensure_device_provisioned_in_worker(self, device_config, allow_interactive=True):
        """
        Valida ou provisiona o dispositivo a partir de uma thread worker,
        reaproveitando a sessao ApiConnectivitySession ativa.
        """
        from api_client import (
            AuthenticationError,
            NON_RETRYABLE_AUTH_ERRORS,
            ProvisioningError,
            delete_device_credential,
            get_device_credential,
            get_local_machine_name,
            is_network_runtime_error,
            try_auto_provision_from_hd,
            validate_device_credential,
        )

        device_id = device_config["device_id"]
        employee_name = device_config["employee_name"]
        api_base_url = device_config["api_base_url"]
        machine_name = get_local_machine_name()

        notice = None
        is_error = False
        revoked = False

        try:
            existing_token = get_device_credential(device_id)
        except Exception as e:
            raise InventoryError(
                "Erro no Gerenciador de Credenciais",
                f"Nao foi possivel acessar o Gerenciador de Credenciais do Windows.\n\nDetalhes: {e}"
            )

        if existing_token:
            try:
                validate_device_credential(
                    device_id=device_id,
                    employee_name=employee_name,
                    api_base_url=api_base_url,
                    base_path=self.base_path,
                )
                return True
            except AuthenticationError as auth_err:
                delete_device_credential(device_id)
                if auth_err.code in NON_RETRYABLE_AUTH_ERRORS:
                    raise InventoryError(
                        "Dispositivo nao autorizado",
                        f"{auth_err.message}\n\nContate o administrador de TI para verificar o status deste HD."
                    )
                if auth_err.code == "CREDENTIAL_REVOKED":
                    revoked = True
                notice = (
                    f"A credencial armazenada nao e mais valida ({auth_err.message}).\n"
                    "Tentando nova ativacao autorizada para este computador."
                )
                is_error = True
            except RuntimeError as net_err:
                if is_network_runtime_error(net_err):
                    raise
                raise InventoryError("Falha na validacao do dispositivo", str(net_err))

        if not revoked:
            try:
                auto_result = try_auto_provision_from_hd(
                    base_path=self.base_path,
                    device_id=device_id,
                    employee_name=employee_name,
                    machine_name=machine_name,
                    api_base_url=api_base_url,
                )
                if auto_result is not None:
                    return True
            except ProvisioningError as prov_err:
                raise InventoryError(
                    "Ativacao do HD recusada",
                    f"{prov_err.message}\n\nContate o administrador de TI caso o HD tenha sido revogado, desativado ou substituido."
                )
            except RuntimeError as net_err:
                if is_network_runtime_error(net_err):
                    raise
                raise InventoryError("Falha na ativacao do dispositivo", str(net_err))

        if not allow_interactive:
            return False

        result = {"ok": False, "error": None}
        done = threading.Event()

        def run_ui():
            was_loading = self._inventory_running
            try:
                if was_loading:
                    self.hide_loading()
                if revoked:
                    reativar = messagebox.askyesno(
                        "Credencial deste computador revogada",
                        f"A credencial deste computador foi revogada pelo administrador.\n\n"
                        f"Deseja tentar nova ativacao com o HD \"{device_id}\"?",
                        icon="warning", default="yes", parent=self,
                    )
                    if not reativar:
                        result["ok"] = False
                        return
                ok = self._ensure_device_provisioned(
                    device_config, initial_notice=notice, initial_is_error=is_error
                )
                result["ok"] = ok
                if ok and was_loading:
                    self.show_loading("inventory")
            except InventoryError as e:
                result["error"] = e
            except Exception as e:
                result["error"] = InventoryError("Falha na ativacao", str(e))
            finally:
                done.set()

        self.after(0, run_ui)
        done.wait()
        if result["error"] is not None:
            raise result["error"]
        return result["ok"]

    def start_inventory(self):
        if self._inventory_running:
            messagebox.showinfo("Inventario em andamento",
                                "Ja existe um inventario em execucao. Aguarde a conclusao.", parent=self)
            return
        if self._sync_running:
            messagebox.showinfo("Sincronizacao em andamento",
                                "Aguarde o envio dos inventarios pendentes concluir.", parent=self)
            return

        try:
            device_config = self.load_device_config()
        except InventoryError as e:
            messagebox.showerror(e.title, e.message, parent=self)
            return

        client = self._prompt_client_name()
        if client is None:
            return
        iatr = self._prompt_iatr()
        if iatr is None:
            return

        self._inventory_running = True
        self.show_loading("inventory")
        self.update_loading_status("Coletando informacoes do computador...")
        try:
            threading.Thread(
                target=self._inventory_worker,
                args=(device_config, client, iatr),
                daemon=True,
            ).start()
        except Exception as e:
            self._finish_inventory("error", "Aviso Fatal", f"Nao foi possivel iniciar o inventario: {e}")

    def _inventory_worker(self, device_config, client, iatr):
        try:
            outcome = self._run_inventory(device_config, client, iatr)
        except InventoryError as e:
            outcome = ("error", e.title, e.message)
        except Exception as e:
            outcome = ("error", "Erro inesperado no inventario", f"{type(e).__name__}: {e}")
        self.after(0, lambda: self._finish_inventory(*outcome))

    def _reprovision_from_worker(self, device_config, auth_message):
        result = {"ok": False, "error": None}
        done = threading.Event()

        def run_prompt():
            try:
                self.hide_loading()
                notice = (
                    f"A credencial deste dispositivo foi recusada pelo servidor ({auth_message}).\n"
                    "Informe um novo codigo de ativacao autorizado para concluir o envio."
                )
                ok = self._ensure_device_provisioned(
                    device_config, initial_notice=notice, initial_is_error=True
                )
                result["ok"] = ok
                if ok:
                    self.show_loading("inventory")
            except InventoryError as e:
                result["error"] = e
            except Exception as e:
                result["error"] = InventoryError("Falha na reativacao", str(e))
            finally:
                done.set()

        self.after(0, run_prompt)
        done.wait()
        if result["error"] is not None:
            raise result["error"]
        return result["ok"]

    def _run_inventory(self, device_config, client, iatr):
        employee = device_config["employee_name"]
        device_id = device_config["device_id"]
        api_base_url = device_config["api_base_url"]

        def set_status(msg):
            try:
                self.after(0, lambda m=msg: self.update_loading_status(m))
            except tk.TclError:
                pass

        try:
            from src.collectors.orchestrator import collect_full_snapshot
            from src.core.report_exporter import export_txt
        except Exception as e:
            raise InventoryError(
                "Falha na coleta",
                f"Nao foi possivel carregar o IT Diagnostic Tool.\nPasta esperada:\n{IT_TOOL_PATH}\n\nDetalhes: {e}"
            )

        from api_client import (
            ApiConnectivitySession,
            AuthenticationError,
            DuplicateIATRError,
            NON_RETRYABLE_AUTH_ERRORS,
            delete_device_credential,
            is_network_runtime_error,
            save_pending_inventory,
            send_inventory,
        )

        # 1) Coleta ANTES de configurar qualquer IP temporario para preservar
        # a configuracao de rede real do computador no relatorio TXT.
        set_status("Coletando informacoes do computador...")
        try:
            snapshot = collect_full_snapshot(include_public_ip=False, run_connectivity_probe=False)
        except Exception as e:
            raise InventoryError("Falha na coleta", f"Erro ao coletar as informacoes do computador.\n\nDetalhes: {e}")

        computer_name = str(getattr(snapshot.system, "hostname", "") or "").strip()
        if not computer_name or computer_name == "Desconhecido":
            computer_name = os.environ.get("COMPUTERNAME", "").strip() or computer_name

        try:
            with tempfile.TemporaryDirectory(prefix="shark_inventario_") as tmp_dir:
                txt_path = export_txt(snapshot, Path(tmp_dir) / "relatorio.txt")
                report_content = Path(txt_path).read_text(encoding="utf-8")
        except Exception as e:
            raise InventoryError("Falha ao gerar TXT", f"Erro ao gerar o relatorio TXT.\n\nDetalhes: {e}")

        if not report_content.strip():
            raise InventoryError("Falha ao gerar TXT", "O relatorio TXT gerado esta vazio.")

        def queue_to_hd(motivo, extra_note=None):
            saved_path = save_pending_inventory(
                self.base_path,
                iatr=iatr,
                report_content=report_content,
                computer_name=computer_name,
                client_name=client,
                employee_name=employee,
                device_id=device_id,
                allow_clone=False,
            )
            details = (
                f"Motivo: {motivo}\n\n"
                f"O inventario foi salvo com seguranca na fila do HD:\n"
                f"Pendentes\\{saved_path.name}\n\n"
                f"Cliente: {client}\n"
                f"IATR: {iatr}\n"
                f"Computador: {computer_name}\n\n"
                "Assim que o computador tiver acesso ao servidor SHARK-API, "
                "o Shark enviara automaticamente os inventarios pendentes."
            )
            if extra_note:
                details += f"\n\n{extra_note}"
            return ("warning", "Inventario salvo na fila do HD", details)

        def send(allow_clone):
            reprovision_attempted = False
            while True:
                try:
                    return send_inventory(
                        iatr=iatr,
                        report_content=report_content,
                        computer_name=computer_name,
                        client_name=client,
                        employee_name=employee,
                        allow_clone=allow_clone,
                        device_id=device_id,
                        api_base_url=api_base_url,
                        base_path=self.base_path,
                    )
                except DuplicateIATRError:
                    raise
                except AuthenticationError as auth_err:
                    delete_device_credential(device_id)
                    if auth_err.code in NON_RETRYABLE_AUTH_ERRORS:
                        raise InventoryError(
                            "Dispositivo nao autorizado",
                            f"{auth_err.message}\n\nO relatorio nao foi enviado."
                        )
                    if reprovision_attempted:
                        raise InventoryError(
                            "Credencial recusada",
                            f"{auth_err.message}\n\nO relatorio nao foi enviado."
                        )
                    reprovision_attempted = True
                    if self._reprovision_from_worker(device_config, auth_err.message):
                        continue
                    raise InventoryError(
                        "Envio cancelado",
                        "O dispositivo precisa estar provisionado para enviar inventarios ao servidor."
                    )
                except ValueError as e:
                    raise InventoryError("Dados invalidos para envio", f"{e}\n\nO relatorio nao foi enviado.")
                except RuntimeError as e:
                    if is_network_runtime_error(e):
                        raise
                    raise InventoryError("Falha no envio a API", f"{e}\n\nO relatorio nao foi registrado.")

        used_temp_ip = False
        temp_ip = None
        result = None

        set_status("Conectando ao servidor SHARK-API...")
        with ApiConnectivitySession(
            api_base_url,
            temp_ip_start=device_config["temp_ip_start"],
            temp_ip_end=device_config["temp_ip_end"],
            on_status=set_status,
        ) as net:
            if not net.connected:
                return queue_to_hd(
                    f"Nao foi possivel conectar ao servidor SHARK-API ({api_base_url}), nem via rota temporaria."
                )

            set_status("Validando dispositivo no servidor...")
            try:
                if not self._ensure_device_provisioned_in_worker(device_config, allow_interactive=True):
                    return (
                        "warning",
                        "Envio cancelado",
                        "O dispositivo precisa estar provisionado para enviar inventarios ao servidor.",
                    )
            except RuntimeError as net_err:
                if is_network_runtime_error(net_err):
                    return queue_to_hd(str(net_err))
                raise

            set_status("Enviando inventario para o servidor SHARK-API...")
            try:
                result = send(False)
            except DuplicateIATRError as dup:
                if iatr == DONATION_IATR:
                    raise InventoryError(
                        "IATR duplicado",
                        f"A API recusou o IATR de doacao {DONATION_IATR} como duplicado.\n"
                        "Nenhum clone foi criado. Verifique a configuracao do servidor."
                    )
                if not self._confirm_clone(iatr, dup.message):
                    return ("warning", "Clone cancelado",
                            f"O IATR {iatr} ja esta cadastrado.\n\n"
                            "O envio foi cancelado e nenhum registro existente foi alterado.")
                try:
                    result = send(True)
                except DuplicateIATRError as dup2:
                    raise InventoryError("IATR duplicado", f"{dup2.message}\n\nO clone nao foi registrado.")
                except RuntimeError as net_err:
                    if is_network_runtime_error(net_err):
                        msg = str(net_err)
                        if msg.startswith("Tempo limite"):
                            raise InventoryError(
                                "Falha de conexao com a API",
                                f"{msg}\n\nNao foi possivel confirmar o registro do clone no servidor ({api_base_url}). "
                                "Verifique no servidor antes de enviar novamente."
                            )
                        return queue_to_hd(msg)
                    raise
            except RuntimeError as net_err:
                if is_network_runtime_error(net_err):
                    msg = str(net_err)
                    extra = (
                        "Caso o servidor ja tenha recebido este envio antes do tempo limite, "
                        "o reenvio automatico detectara o IATR duplicado sem sobrescrever."
                        if msg.startswith("Tempo limite") else None
                    )
                    return queue_to_hd(msg, extra_note=extra)
                raise

            used_temp_ip = net.used_temp_ip
            temp_ip = net.source_ip

        relatorio = result.get("relatorio") if isinstance(result, dict) else None
        if not isinstance(relatorio, dict) or not relatorio.get("nome"):
            return ("warning", "Inventario enviado - resposta incompleta",
                    "A API confirmou o recebimento, mas nao retornou o nome do relatorio.\n"
                    "Verifique o registro no servidor.")

        server_name = relatorio.get("nome")
        is_clone = bool(relatorio.get("is_clone")) and iatr != DONATION_IATR
        server_path = relatorio.get("caminho") or "-"
        tipo = "Doacao" if iatr == DONATION_IATR else ("Clone" if is_clone else "Normal")

        summary = (
            f"Funcionario: {employee}\n"
            f"Cliente: {client}\n"
            f"IATR: {iatr} ({tipo})\n"
            f"Computador: {computer_name}\n\n"
            f"Arquivo no servidor:\n{server_name}\n{server_path}"
        )
        if used_temp_ip and temp_ip:
            summary += f"\n\nConexao: rota temporaria ({temp_ip}) utilizada e removida automaticamente."

        return (
            "info",
            "Inventario enviado com sucesso",
            "Inventário enviado e armazenado com sucesso no servidor SHARK-API!\n\n"
            f"{summary}"
        )

    def _confirm_clone(self, iatr, api_message, extra_context=""):
        prefix = f"{extra_context}\n\n" if extra_context else ""
        return self._ask_yes_no_from_worker(
            "IATR duplicado",
            f"{prefix}{api_message}\n\nIATR: {iatr}\n\n"
            "Deseja registrar este inventario como CLONE?\n\n"
            "Sim: o relatorio sera armazenado em \"Clonados\".\n"
            "Nao: o envio sera cancelado sem alterar os registros existentes.",
            icon="warning",
            default="no",
        )

    def _finish_inventory(self, kind, title, message):
        self.hide_loading()
        self._inventory_running = False
        self._refresh_pending_banner()
        if kind == "info":
            messagebox.showinfo(title, message, parent=self)
        elif kind == "warning":
            messagebox.showwarning(title, message, parent=self)
        else:
            messagebox.showerror(title, message, parent=self)

        if kind == "info":
            try:
                from api_client import list_pending_inventories
                if list_pending_inventories(self.base_path):
                    self.after(300, lambda: self.start_pending_sync(silent_if_offline=True))
            except Exception:
                pass

    def _refresh_pending_banner(self, syncing=False):
        banner = getattr(self, "_pending_banner", None)
        if banner is None:
            return
        try:
            from api_client import list_pending_inventories
            count = len(list_pending_inventories(self.base_path))
        except Exception:
            count = 0

        try:
            if count <= 0 and not syncing:
                banner.pack_forget()
                return
            if syncing:
                self._pending_label.config(text=f"Enviando {count} inventario(s) pendente(s)...")
                self._pending_btn.config(state="disabled")
            else:
                self._pending_label.config(text=f"{count} inventario(s) pendente(s) na fila do HD")
                self._pending_btn.config(state="normal")
            if not banner.winfo_manager():
                banner.pack(pady=(12, 0))
        except tk.TclError:
            pass

    def start_pending_sync(self, silent_if_offline=False):
        if self._sync_running or self._inventory_running:
            return

        try:
            from api_client import list_pending_inventories
            pending = list_pending_inventories(self.base_path)
        except Exception:
            return

        if not pending:
            self._refresh_pending_banner()
            if not silent_if_offline:
                messagebox.showinfo(
                    "Fila de pendentes",
                    "Nao ha inventarios pendentes na fila do HD.",
                    parent=self,
                )
            return

        try:
            device_config = self.load_device_config()
        except InventoryError as e:
            if not silent_if_offline:
                messagebox.showerror(e.title, e.message, parent=self)
            return

        self._sync_running = True
        self._refresh_pending_banner(syncing=True)
        try:
            threading.Thread(
                target=self._pending_sync_worker,
                args=(device_config, silent_if_offline),
                daemon=True,
            ).start()
        except Exception as e:
            self._sync_running = False
            self._refresh_pending_banner(syncing=False)
            if not silent_if_offline:
                messagebox.showerror("Fila de pendentes", f"Nao foi possivel iniciar o envio: {e}", parent=self)

    def _pending_sync_worker(self, device_config, silent_if_offline):
        from api_client import (
            ApiConnectivitySession,
            AuthenticationError,
            DuplicateIATRError,
            NON_RETRYABLE_AUTH_ERRORS,
            delete_device_credential,
            is_network_runtime_error,
            list_pending_inventories,
            load_pending_inventory,
            remove_pending_inventory,
            send_inventory,
        )

        sent = 0
        skipped = 0
        errors = []
        used_temp_ip = False
        temp_ip = None
        offline = False

        api_base_url = device_config["api_base_url"]
        device_id = device_config["device_id"]
        employee = device_config["employee_name"]

        try:
            with ApiConnectivitySession(
                api_base_url,
                temp_ip_start=device_config["temp_ip_start"],
                temp_ip_end=device_config["temp_ip_end"],
            ) as net:
                if not net.connected:
                    offline = True
                else:
                    used_temp_ip = net.used_temp_ip
                    temp_ip = net.source_ip

                    try:
                        provisioned = self._ensure_device_provisioned_in_worker(
                            device_config, allow_interactive=not silent_if_offline
                        )
                    except RuntimeError as net_err:
                        if is_network_runtime_error(net_err):
                            offline = True
                            provisioned = False
                        else:
                            raise

                    if not offline and not provisioned:
                        if not silent_if_offline:
                            errors.append("Dispositivo nao provisionado para envio.")
                    elif not offline:
                        for item_path in list_pending_inventories(self.base_path):
                            try:
                                record = load_pending_inventory(item_path)
                            except Exception as exc:
                                errors.append(f"{item_path.name}: {exc}")
                                continue

                            iatr = record["iatr"]
                            client_name = record["client_name"]
                            computer_name = record["computer_name"]
                            report_content = record["report_content"]
                            allow_clone = bool(record.get("allow_clone", False))

                            def try_send(clone_flag):
                                return send_inventory(
                                    iatr=iatr,
                                    report_content=report_content,
                                    computer_name=computer_name,
                                    client_name=client_name,
                                    employee_name=employee,
                                    allow_clone=clone_flag,
                                    device_id=device_id,
                                    api_base_url=api_base_url,
                                    base_path=self.base_path,
                                )

                            try:
                                try_send(allow_clone)
                                remove_pending_inventory(item_path)
                                sent += 1
                            except DuplicateIATRError as dup:
                                if iatr == DONATION_IATR:
                                    errors.append(f"{item_path.name}: IATR {DONATION_IATR} recusado como duplicado.")
                                    continue
                                ctx = f"Inventario pendente ({client_name} / {computer_name}):"
                                if self._confirm_clone(iatr, dup.message, extra_context=ctx):
                                    try:
                                        try_send(True)
                                        remove_pending_inventory(item_path)
                                        sent += 1
                                    except RuntimeError as net_err:
                                        if is_network_runtime_error(net_err):
                                            offline = True
                                            break
                                        errors.append(f"{item_path.name}: {net_err}")
                                    except Exception as exc:
                                        errors.append(f"{item_path.name}: {exc}")
                                else:
                                    remover = self._ask_yes_no_from_worker(
                                        "Remover da fila?",
                                        f"O inventario pendente (Cliente: {client_name}, IATR: {iatr}, Computador: {computer_name}) "
                                        "nao foi registrado como clone.\n\n"
                                        "Deseja remove-lo da fila de pendentes do HD?",
                                        icon="question",
                                        default="no",
                                    )
                                    if remover:
                                        remove_pending_inventory(item_path)
                                    else:
                                        skipped += 1
                            except AuthenticationError as auth_err:
                                delete_device_credential(device_id)
                                if auth_err.code in NON_RETRYABLE_AUTH_ERRORS:
                                    errors.append(f"Dispositivo nao autorizado: {auth_err.message}")
                                    break
                                if not silent_if_offline and self._reprovision_from_worker(device_config, auth_err.message):
                                    try:
                                        try_send(allow_clone)
                                        remove_pending_inventory(item_path)
                                        sent += 1
                                        continue
                                    except Exception as exc:
                                        errors.append(f"{item_path.name}: {exc}")
                                        continue
                                errors.append(f"Credencial recusada: {auth_err.message}")
                                break
                            except RuntimeError as net_err:
                                if is_network_runtime_error(net_err):
                                    offline = True
                                    break
                                errors.append(f"{item_path.name}: {net_err}")
                            except Exception as exc:
                                errors.append(f"{item_path.name}: {exc}")
        except InventoryError as inv_err:
            errors.append(inv_err.message)
        except Exception as exc:
            errors.append(str(exc))

        def finish_sync():
            self._sync_running = False
            self._refresh_pending_banner(syncing=False)

            remaining = len(list_pending_inventories(self.base_path))
            if offline and sent == 0 and not errors:
                if not silent_if_offline:
                    messagebox.showwarning(
                        "Servidor inacessivel",
                        f"Nao foi possivel conectar ao servidor SHARK-API ({api_base_url}).\n\n"
                        f"Os {remaining} inventario(s) continuam salvos com seguranca na pasta Pendentes.",
                        parent=self,
                    )
                return

            if sent > 0 or errors or (not silent_if_offline):
                parts = []
                if sent > 0:
                    parts.append(f"{sent} inventario(s) pendente(s) enviado(s) com sucesso para o servidor.")
                if skipped > 0:
                    parts.append(f"{skipped} item(ns) mantido(s) na fila.")
                if remaining > 0 and not skipped:
                    parts.append(f"Restam {remaining} item(ns) na pasta Pendentes.")
                if used_temp_ip and temp_ip:
                    parts.append(f"Rota temporaria ({temp_ip}) utilizada e removida automaticamente.")
                if errors:
                    parts.append("Ocorrencias:\n- " + "\n- ".join(errors[:5]))

                title = "Sincronizacao de pendentes"
                text = "\n\n".join(parts) if parts else "Fila processada."
                if errors:
                    messagebox.showwarning(title, text, parent=self)
                else:
                    messagebox.showinfo(title, text, parent=self)

        try:
            self.after(0, finish_sync)
        except tk.TclError:
            pass

    def execute_action(self, script_key):
        if script_key == "reports":
            try:
                self.open_report_manager()
            except Exception as e:
                messagebox.showerror(
                    "Gerenciador de Relatorios",
                    f"Nao foi possivel abrir a janela: {e}",
                    parent=self,
                )
            return

        if script_key == "inventory":
            try:
                self.start_inventory()
            except Exception as e:
                self._inventory_running = False
                self.hide_loading()
                messagebox.showerror("Aviso Fatal", f"Ocorreu um erro: {e}")
            return

        try:
            code = self.scripts.get(script_key)
            if code:
                self.show_loading(script_key)

                def run_task():
                    try:
                        run_powershell(code)
                    except Exception as e:
                        self.after(0, lambda: messagebox.showerror("Aviso Fatal", f"Ocorreu um erro: {e}"))
                    finally:
                        self.after(0, self.hide_loading)

                thread = threading.Thread(target=run_task, daemon=True)
                thread.start()
            else:
                messagebox.showwarning("Erro", f"Script '{script_key}' nao encontrado!")
        except Exception as e:
            messagebox.showerror("Aviso Fatal", f"Ocorreu um erro: {e}")

    def open_report_manager(self):
        """Abre o gerenciador autenticado de relatorios do servidor."""
        if getattr(self, "_report_manager_window", None):
            try:
                if self._report_manager_window.winfo_exists():
                    self._report_manager_window.lift()
                    self._report_manager_window.focus_force()
                    return
            except tk.TclError:
                pass

        try:
            device_config = self.load_device_config()
        except InventoryError as e:
            messagebox.showerror(e.title, e.message, parent=self)
            return
        except Exception as e:
            messagebox.showerror(
                "Gerenciador de Relatorios",
                f"Nao foi possivel validar o dispositivo: {e}",
                parent=self,
            )
            return

        window = tk.Toplevel(self)
        self._report_manager_window = window
        window.title("SharkApp - Gerenciador de Relatorios")
        window.geometry("920x580")
        window.minsize(760, 440)
        window.configure(bg="#0d1117")
        window.transient(self)

        state = {
            "path": "",
            "root": "normal",
            "ready": False,
            "loading": True,
            "items": {},
            "all_folder_items": [],
            "search_query": "",
            "search_after_id": None,
            "request_seq": 0,
        }
        session_state = {
            "session": None,
            "connecting": True,
            "closed": False,
            "lock": threading.Lock(),
        }

        def close_report_manager():
            if state["search_after_id"] is not None:
                try:
                    window.after_cancel(state["search_after_id"])
                except tk.TclError:
                    pass
                state["search_after_id"] = None

            sess_to_close = None
            with session_state["lock"]:
                session_state["closed"] = True
                if not session_state["connecting"] and session_state["session"] is not None:
                    sess_to_close = session_state["session"]
                    session_state["session"] = None

            if sess_to_close is not None:
                try:
                    threading.Thread(target=sess_to_close.close, daemon=False).start()
                except Exception:
                    try:
                        sess_to_close.close()
                    except Exception:
                        pass

            try:
                if window.winfo_exists():
                    window.destroy()
            except tk.TclError:
                pass
            if getattr(self, "_report_manager_window", None) is window:
                self._report_manager_window = None

        window.protocol("WM_DELETE_WINDOW", close_report_manager)

        icon_path = self._resource_path("icon3.ico")
        if icon_path and os.path.exists(icon_path):
            try:
                window.iconbitmap(icon_path)
            except tk.TclError:
                pass
        window.update_idletasks()
        set_dark_titlebar(window)
        self._apply_window_icon(window)

        if not getattr(self, "_report_manager_style_ready", False):
            style = ttk.Style(self)
            try:
                if style.theme_use() != "clam":
                    style.theme_use("clam")
            except tk.TclError:
                pass

            style.configure(
                "Shark.Treeview",
                background="#22272e",
                fieldbackground="#22272e",
                foreground="#e6edf3",
                rowheight=26,
                bordercolor="#30363d",
                lightcolor="#30363d",
                darkcolor="#30363d",
                borderwidth=1,
                relief="solid",
                font=("Segoe UI", 9),
            )
            style.map(
                "Shark.Treeview",
                background=[("selected", "#2563eb")],
                foreground=[("selected", "#ffffff")],
            )
            style.configure(
                "Shark.Treeview.Heading",
                background="#161b22",
                foreground="#8b949e",
                bordercolor="#30363d",
                lightcolor="#30363d",
                darkcolor="#30363d",
                borderwidth=1,
                relief="solid",
                font=("Segoe UI", 8, "bold"),
                padding=(6, 4),
            )
            style.map(
                "Shark.Treeview.Heading",
                background=[("active", "#1f242c")],
                foreground=[("active", "#f0f6fc")],
            )
            style.configure(
                "Shark.Vertical.TScrollbar",
                background="#30363d",
                troughcolor="#161b22",
                bordercolor="#161b22",
                arrowcolor="#8b949e",
                darkcolor="#30363d",
                lightcolor="#30363d",
                relief="flat",
                width=10,
            )
            style.configure(
                "Shark.TCombobox",
                fieldbackground="#161b22",
                background="#21262d",
                foreground="#e6edf3",
                arrowcolor="#8b949e",
                bordercolor="#30363d",
                lightcolor="#30363d",
                darkcolor="#30363d",
                padding=(6, 3),
                font=("Segoe UI", 9),
            )
            style.map(
                "Shark.TCombobox",
                fieldbackground=[("readonly", "#161b22"), ("disabled", "#141920")],
                foreground=[("readonly", "#e6edf3"), ("disabled", "#6e7681")],
                selectbackground=[("readonly", "#161b22")],
                selectforeground=[("readonly", "#e6edf3")],
            )
            self.option_add("*TCombobox*Listbox.background", "#1c2128")
            self.option_add("*TCombobox*Listbox.foreground", "#e6edf3")
            self.option_add("*TCombobox*Listbox.selectBackground", "#2563eb")
            self.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")
            self._report_manager_style_ready = True

        if not hasattr(self, "_has_mdl2_font"):
            try:
                self._has_mdl2_font = "Segoe MDL2 Assets" in tkfont.families(window)
            except Exception:
                self._has_mdl2_font = False
        has_mdl2 = self._has_mdl2_font

        icon_font = ("Segoe MDL2 Assets", 10) if has_mdl2 else ("Segoe UI Symbol", 10)
        search_icon_font = ("Segoe MDL2 Assets", 9) if has_mdl2 else ("Segoe UI Symbol", 9)
        icons = {
            "search": "\uE721" if has_mdl2 else "\u2315",
            "clear": "\uE711" if has_mdl2 else "\u00D7",
            "back": "\uE72B" if has_mdl2 else "\u2190",
            "refresh": "\uE72C" if has_mdl2 else "\u21BB",
            "move": "\uE8DE" if has_mdl2 else "\u21C4",
            "rename": "\uE70F" if has_mdl2 else "\u270E",
            "remove": "\uE74D" if has_mdl2 else "\u2715",
        }

        header = tk.Frame(window, bg="#141920", padx=14, pady=8)
        header.pack(fill="x")

        title_wrap = tk.Frame(header, bg="#141920")
        title_wrap.pack(side="left")

        tk.Label(
            title_wrap, text="GERENCIADOR DE RELATORIOS",
            font=("Segoe UI", 11, "bold"), fg="#f3f4f6", bg="#141920",
        ).pack(side="left")

        tk.Label(
            title_wrap, text="  \u00B7  SHARK-API",
            font=("Segoe UI", 8), fg="#6e7681", bg="#141920",
        ).pack(side="left", pady=(1, 0))

        path_label = tk.Label(
            header, text="Relatorios /", font=("Segoe UI", 8, "bold"),
            fg="#8b949e", bg="#141920", anchor="e",
        )
        path_label.pack(side="right", fill="x", expand=True, padx=(12, 0))

        tk.Frame(window, bg="#21262d", height=1).pack(fill="x")

        toolbar = tk.Frame(window, bg="#0d1117", padx=14, pady=7)
        toolbar.pack(fill="x")

        def get_root_label(root_name, rel_path):
            if root_name == "permanent":
                return "Relatorios Permanentes"
            if rel_path == "Legado" or rel_path.startswith("Legado/"):
                return "Legado"
            return "Relatorios"

        root_var = tk.StringVar(value="Relatorios")
        root_selector = ttk.Combobox(
            toolbar, textvariable=root_var,
            values=("Relatorios", "Relatorios Permanentes", "Legado"),
            state="readonly", width=20, style="Shark.TCombobox",
        )
        root_selector.pack(side="left", padx=(0, 8))

        search_box = tk.Frame(
            toolbar, bg="#161b22",
            highlightthickness=1, highlightbackground="#30363d", highlightcolor="#2563eb",
        )
        search_box.pack(side="left", padx=(0, 8))

        search_icon_btn = tk.Button(
            search_box, text=icons["search"], font=search_icon_font,
            bg="#161b22", fg="#8b949e", activebackground="#161b22",
            activeforeground="#e6edf3", relief="flat", bd=0,
            padx=6, pady=2, cursor="hand2",
        )
        search_icon_btn.pack(side="left")

        search_placeholder = "Pesquisar IATR..."
        search_placeholder_active = [True]
        search_var = tk.StringVar(value=search_placeholder)
        search_entry = tk.Entry(
            search_box, textvariable=search_var,
            font=("Segoe UI", 9), bg="#161b22", fg="#6e7681",
            disabledbackground="#161b22", disabledforeground="#6e7681",
            insertbackground="#e6edf3", relief="flat", bd=0, width=22,
        )
        search_entry.pack(side="left", ipady=3)

        clear_search_btn = tk.Button(
            search_box, text=icons["clear"], font=search_icon_font,
            bg="#161b22", fg="#6e7681", activebackground="#161b22",
            activeforeground="#e6edf3", relief="flat", bd=0,
            padx=6, pady=2, cursor="hand2",
        )
        clear_search_btn.pack(side="left")

        def get_search_text():
            if search_placeholder_active[0]:
                return ""
            return search_var.get().strip()

        def reset_search_input():
            search_placeholder_active[0] = True
            search_var.set(search_placeholder)
            search_entry.config(fg="#6e7681")

        def on_search_focus_in(event=None):
            if search_placeholder_active[0]:
                search_placeholder_active[0] = False
                search_var.set("")
                search_entry.config(fg="#e6edf3")

        def on_search_focus_out(event=None):
            if not search_var.get().strip():
                reset_search_input()

        search_entry.bind("<FocusIn>", on_search_focus_in)
        search_entry.bind("<FocusOut>", on_search_focus_out)

        def change_root(event=None):
            if not state["ready"] or state["loading"]:
                root_var.set(get_root_label(state["root"], state["path"]))
                return
            if state["search_after_id"] is not None:
                try:
                    window.after_cancel(state["search_after_id"])
                except tk.TclError:
                    pass
                state["search_after_id"] = None
            state["search_query"] = ""
            reset_search_input()
            selected_root = root_var.get()
            if selected_root == "Relatorios Permanentes":
                state["root"] = "permanent"
                state["path"] = ""
            elif selected_root == "Legado":
                state["root"] = "normal"
                state["path"] = "Legado"
            else:
                state["root"] = "normal"
                state["path"] = ""
            load_folder()

        root_selector.bind("<<ComboboxSelected>>", change_root)

        footer_sep = tk.Frame(window, bg="#21262d", height=1)
        footer_sep.pack(fill="x", side="bottom")

        footer = tk.Frame(window, bg="#141920", padx=14, pady=5)
        footer.pack(fill="x", side="bottom")

        status = tk.Label(
            footer, text="Conectando ao servidor SHARK-API...",
            font=("Segoe UI", 8), fg="#8b949e", bg="#141920",
            anchor="w",
        )
        status.pack(side="left", fill="x", expand=True)

        table_frame = tk.Frame(window, bg="#0d1117", padx=14, pady=2)
        table_frame.pack(fill="both", expand=True)

        table_border = tk.Frame(
            table_frame, bg="#22272e",
            highlightthickness=1, highlightbackground="#30363d",
        )
        table_border.pack(fill="both", expand=True)

        columns = ("type", "size", "modified")
        tree = ttk.Treeview(
            table_border, columns=columns,
            show="tree headings", selectmode="browse",
            style="Shark.Treeview",
        )
        tree.heading("#0", text="Nome", anchor="w")
        tree.heading("type", text="Tipo", anchor="center")
        tree.heading("size", text="Tamanho", anchor="e")
        tree.heading("modified", text="Modificado em", anchor="center")
        tree.column("#0", width=450, minwidth=220)
        tree.column("type", width=85, anchor="center", stretch=False)
        tree.column("size", width=80, anchor="e", stretch=False)
        tree.column("modified", width=140, anchor="center", stretch=False)

        tree.tag_configure("evenrow", background="#262c34")
        tree.tag_configure("oddrow", background="#20252c")
        tree.tag_configure("folder", foreground="#93c5fd")

        scrollbar = ttk.Scrollbar(
            table_border, orient="vertical", command=tree.yview,
            style="Shark.Vertical.TScrollbar",
        )
        tree.configure(yscrollcommand=scrollbar.set)
        tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        def update_path_label():
            if state["search_query"]:
                path_label.config(text=f'Pesquisa: "{state["search_query"]}"')
                return
            caminho = state["path"]
            raiz_nome = get_root_label(state["root"], caminho)
            root_var.set(raiz_nome)
            if raiz_nome == "Legado":
                sub = caminho[len("Legado"):].lstrip("/")
                path_label.config(
                    text="Legado /" + (sub.replace("/", " / ") if sub else "")
                )
            else:
                path_label.config(
                    text=raiz_nome + " /" + (
                        caminho.replace("/", " / ") if caminho else ""
                    )
                )

        def resolve_item_location(item):
            if item.get("search_path"):
                return item["search_path"], item.get("search_root", state["root"])
            nome = item.get("name", "")
            rel = f"{state['path']}/{nome}" if state["path"] else nome
            return rel, state["root"]

        def populate_tree(items, is_search=False):
            state["items"] = {}
            children = tree.get_children()
            if children:
                tree.delete(*children)

            row_idx = 0
            for index, item in enumerate(items):
                nome = item.get("name", "")
                tipo = item.get("type", "")
                if tipo not in ("directory", "file"):
                    continue

                item_entry = dict(item)
                if is_search and "path" in item_entry:
                    item_entry["search_path"] = item_entry["path"]
                    item_entry["search_root"] = item_entry.get("root", state["root"])

                item_key = str(index)
                state["items"][item_key] = item_entry
                tamanho = item_entry.get("size", "")
                if isinstance(tamanho, (int, float)):
                    tamanho = (
                        f"{tamanho / 1024:.1f} KB"
                        if tamanho >= 1024 else f"{tamanho} B"
                    )

                stripe = "evenrow" if row_idx % 2 == 0 else "oddrow"
                tags = (stripe, "folder") if tipo == "directory" else (stripe,)
                if tipo == "directory":
                    display_name = f"\u25B8 {nome}"
                elif is_search and item_entry.get("location"):
                    display_name = f"{nome}   \u2014   {item_entry['location']}"
                else:
                    display_name = nome

                tree.insert(
                    "", "end", iid=item_key, text=display_name,
                    tags=tags,
                    values=(
                        "Pasta" if tipo == "directory" else "TXT",
                        tamanho if tipo == "file" else "",
                        format_report_date(item_entry.get("modifiedAt", "")),
                    ),
                )
                row_idx += 1

        def finish_loading(result, error, requested_path, requested_root, req_seq):
            if req_seq != state["request_seq"]:
                return
            state["loading"] = False
            try:
                if not window.winfo_exists():
                    return
            except tk.TclError:
                return

            refresh_button.config(state="normal")
            back_button.config(
                state="normal" if (state["path"] or state["search_query"]) else "disabled"
            )

            if error is not None:
                status.config(text="Falha ao consultar o servidor.")
                messagebox.showerror(
                    "Erro ao listar relatorios", str(error), parent=window
                )
                return

            if state["path"] != requested_path or state["root"] != requested_root or state["search_query"]:
                return

            items = result.get("items", [])
            state["all_folder_items"] = items
            populate_tree(items, is_search=False)
            status.config(text=f"{len(state['items'])} item(ns)")

        def load_folder():
            state["search_query"] = ""
            state["request_seq"] += 1
            req_seq = state["request_seq"]
            state["loading"] = True
            requested_path = state["path"]
            requested_root = state["root"]
            update_path_label()
            status.config(text="Consultando servidor SHARK-API...")
            refresh_button.config(state="disabled")
            back_button.config(state="normal" if requested_path else "disabled")

            def worker():
                result = None
                error = None
                try:
                    from api_client import list_reports
                    result = list_reports(
                        device_id=device_config["device_id"],
                        root=requested_root,
                        path=requested_path,
                        api_base_url=device_config["api_base_url"],
                        base_path=self.base_path,
                    )
                except Exception as exc:
                    error = exc

                try:
                    self.after(
                        0,
                        lambda: finish_loading(result, error, requested_path, requested_root, req_seq),
                    )
                except tk.TclError:
                    pass

            try:
                threading.Thread(target=worker, daemon=True).start()
            except Exception as exc:
                state["loading"] = False
                refresh_button.config(state="normal")
                status.config(text="Nao foi possivel iniciar a consulta.")
                messagebox.showerror("Erro", str(exc), parent=window)

        def finish_search(result, error, query, req_seq, local_fallback=False):
            if req_seq != state["request_seq"]:
                return
            state["loading"] = False
            try:
                if not window.winfo_exists():
                    return
            except tk.TclError:
                return

            refresh_button.config(state="normal")
            back_button.config(
                state="normal" if (state["path"] or state["search_query"]) else "disabled"
            )

            if error is not None:
                status.config(text="Falha na pesquisa.")
                messagebox.showerror("Erro ao pesquisar", str(error), parent=window)
                return

            if state["search_query"] != query:
                return

            items = result.get("items", []) if isinstance(result, dict) else []
            populate_tree(items, is_search=True)
            if local_fallback:
                status.config(
                    text=f'{len(state["items"])} resultado(s) na pasta atual (reinicie o servidor para busca global)'
                )
            else:
                status.config(text=f'{len(state["items"])} resultado(s) para "{query}"')

        def run_search(query):
            query = (query or "").strip()
            if not query:
                clear_search()
                return

            state["search_query"] = query
            state["request_seq"] += 1
            req_seq = state["request_seq"]
            state["loading"] = True
            update_path_label()
            status.config(text=f'Pesquisando "{query}" no servidor SHARK-API...')
            refresh_button.config(state="disabled")
            back_button.config(state="normal")

            def worker():
                result = None
                error = None
                local_fallback = False
                try:
                    from api_client import search_reports
                    result = search_reports(
                        device_id=device_config["device_id"],
                        query=query,
                        root="all",
                        scope="all",
                        api_base_url=device_config["api_base_url"],
                        base_path=self.base_path,
                    )
                except Exception as exc:
                    if "HTTP 404" in str(exc):
                        local_fallback = True
                        q_low = query.lower()
                        filtered = [
                            it for it in state.get("all_folder_items", [])
                            if q_low in str(it.get("name", "")).lower()
                        ]
                        result = {"query": query, "items": filtered}
                    else:
                        error = exc

                try:
                    self.after(
                        0,
                        lambda: finish_search(result, error, query, req_seq, local_fallback=local_fallback),
                    )
                except tk.TclError:
                    pass

            try:
                threading.Thread(target=worker, daemon=True).start()
            except Exception as exc:
                state["loading"] = False
                refresh_button.config(state="normal")
                status.config(text="Nao foi possivel iniciar a pesquisa.")
                messagebox.showerror("Erro", str(exc), parent=window)

        def clear_search():
            if not state["ready"]:
                return
            if state["search_after_id"] is not None:
                try:
                    window.after_cancel(state["search_after_id"])
                except tk.TclError:
                    pass
                state["search_after_id"] = None
            was_searching = bool(state["search_query"])
            state["search_query"] = ""
            reset_search_input()
            if was_searching:
                load_folder()
            else:
                update_path_label()

        def refresh_view():
            if not state["ready"]:
                return
            if state["search_query"]:
                run_search(state["search_query"])
            else:
                load_folder()

        def on_search_key_release(event=None):
            if not state["ready"]:
                return
            if event and event.keysym in (
                "Return", "KP_Enter", "Escape", "Shift_L", "Shift_R",
                "Control_L", "Control_R", "Alt_L", "Alt_R", "Tab",
                "Left", "Right", "Up", "Down", "Home", "End",
            ):
                return
            if state["search_after_id"] is not None:
                try:
                    window.after_cancel(state["search_after_id"])
                except tk.TclError:
                    pass
                state["search_after_id"] = None
            q = get_search_text()
            if not q:
                if state["search_query"]:
                    state["search_query"] = ""
                    load_folder()
                return
            if len(q) >= 2:
                state["search_after_id"] = window.after(350, lambda query=q: run_search(query))

        def on_search_submit(event=None):
            if not state["ready"]:
                return
            if state["search_after_id"] is not None:
                try:
                    window.after_cancel(state["search_after_id"])
                except tk.TclError:
                    pass
                state["search_after_id"] = None
            q = get_search_text()
            if q:
                run_search(q)
            else:
                clear_search()

        search_entry.bind("<KeyRelease>", on_search_key_release)
        search_entry.bind("<Return>", on_search_submit)
        search_entry.bind("<KP_Enter>", on_search_submit)
        search_entry.bind("<Escape>", lambda e: clear_search())
        search_icon_btn.config(command=on_search_submit)
        clear_search_btn.config(command=clear_search)
        attach_tooltip(search_icon_btn, "Pesquisar IATR ou nome")
        attach_tooltip(clear_search_btn, "Limpar pesquisa")

        def open_report_file(relative_path, file_root=None):
            target_root = file_root or state["root"]
            viewer = tk.Toplevel(window)
            viewer.title("SharkApp - Editar Relatorio")
            viewer.geometry("1000x720")
            viewer.minsize(700, 450)
            viewer.configure(bg="#111418")
            viewer.transient(window)
            viewer.update_idletasks()
            set_dark_titlebar(viewer)
            self._apply_window_icon(viewer)

            file_state = {
                "original_content": "",
                "loading": False,
                "saving": False,
            }

            toolbar_view = tk.Frame(viewer, bg="#1e242c", padx=16, pady=12)
            toolbar_view.pack(fill="x")

            tk.Label(
                toolbar_view, text=relative_path,
                font=("Segoe UI", 10, "bold"), fg="#f3f4f6",
                bg="#1e242c", anchor="w",
            ).pack(side="left", fill="x", expand=True)

            text_frame = tk.Frame(viewer, bg="#111418", padx=12, pady=12)
            text_frame.pack(fill="both", expand=True)

            report_text = tk.Text(
                text_frame, wrap="none", font=("Consolas", 10),
                bg="#0d1117", fg="#e5e7eb", insertbackground="#ffffff",
                relief="flat", padx=12, pady=12, state="disabled", undo=True,
            )

            vertical_scroll = ttk.Scrollbar(
                text_frame, orient="vertical", command=report_text.yview
            )
            horizontal_scroll = ttk.Scrollbar(
                text_frame, orient="horizontal", command=report_text.xview
            )
            report_text.configure(
                yscrollcommand=vertical_scroll.set,
                xscrollcommand=horizontal_scroll.set,
            )
            report_text.grid(row=0, column=0, sticky="nsew")
            vertical_scroll.grid(row=0, column=1, sticky="ns")
            horizontal_scroll.grid(row=1, column=0, sticky="ew")
            text_frame.rowconfigure(0, weight=1)
            text_frame.columnconfigure(0, weight=1)

            viewer_status = tk.Label(
                viewer, text="Preparando relatorio...",
                font=("Segoe UI", 9), fg="#9ca3af", bg="#111418",
                anchor="w", padx=16, pady=6,
            )
            viewer_status.pack(fill="x")

            def finish_file_loading(result, error):
                try:
                    if not viewer.winfo_exists():
                        return
                except tk.TclError:
                    return

                file_state["loading"] = False
                reload_button.config(state="normal")
                save_button.config(state="normal")

                if error is not None:
                    viewer_status.config(text="Falha ao carregar o relatorio.")
                    messagebox.showerror(
                        "Erro ao abrir relatorio", str(error), parent=viewer
                    )
                    return

                content = result.get("content", "")
                if not isinstance(content, str):
                    content = str(content)

                report_text.config(state="normal")
                report_text.delete("1.0", "end")
                report_text.insert("1.0", content)
                file_state["original_content"] = content
                viewer_status.config(
                    text=f"Relatorio carregado. {len(content)} caracteres. Edicao habilitada."
                )

            def load_file():
                if not viewer.winfo_exists():
                    return
                if file_state["loading"] or file_state["saving"]:
                    return

                current_content = report_text.get("1.0", "end-1c")
                original_content = file_state["original_content"]
                if current_content != original_content:
                    confirmar = messagebox.askyesno(
                        "Alteracoes nao salvas",
                        "Existem alteracoes que ainda nao foram salvas. Deseja descarta-las e carregar novamente?",
                        parent=viewer,
                    )
                    if not confirmar:
                        return

                file_state["loading"] = True
                reload_button.config(state="disabled")
                save_button.config(state="disabled")
                viewer_status.config(text="Consultando relatorio no servidor SHARK-API...")

                def worker():
                    result = None
                    error = None
                    try:
                        from api_client import get_report_file
                        result = get_report_file(
                            device_id=device_config["device_id"],
                            path=relative_path,
                            root=target_root,
                            api_base_url=device_config["api_base_url"],
                            base_path=self.base_path,
                        )
                    except Exception as exc:
                        error = exc

                    try:
                        self.after(0, lambda: finish_file_loading(result, error))
                    except tk.TclError:
                        pass

                try:
                    threading.Thread(target=worker, daemon=True).start()
                except Exception as exc:
                    file_state["loading"] = False
                    reload_button.config(state="normal")
                    save_button.config(state="normal")
                    viewer_status.config(text="Nao foi possivel iniciar a leitura.")
                    messagebox.showerror("Erro", str(exc), parent=viewer)

            def finish_file_saving(content, error):
                try:
                    if not viewer.winfo_exists():
                        return
                except tk.TclError:
                    return

                file_state["saving"] = False
                reload_button.config(state="normal")
                save_button.config(state="normal")

                if error is not None:
                    viewer_status.config(text="Falha ao salvar. Suas alteracoes continuam na tela.")
                    messagebox.showerror(
                        "Erro ao salvar relatorio", str(error), parent=viewer
                    )
                    return

                file_state["original_content"] = content
                viewer_status.config(text="Relatorio salvo com sucesso no servidor SHARK-API.")
                messagebox.showinfo(
                    "Salvamento concluido",
                    "O relatorio foi salvo no servidor.",
                    parent=viewer,
                )

            def save_file():
                if file_state["loading"] or file_state["saving"]:
                    return

                content = report_text.get("1.0", "end-1c")
                if content == file_state["original_content"]:
                    viewer_status.config(text="Nenhuma alteracao para salvar.")
                    return

                file_state["saving"] = True
                save_button.config(state="disabled")
                reload_button.config(state="disabled")
                viewer_status.config(text="Salvando relatorio no servidor SHARK-API...")

                def worker():
                    error = None
                    try:
                        from api_client import save_report_file
                        save_report_file(
                            device_id=device_config["device_id"],
                            path=relative_path,
                            content=content,
                            root=target_root,
                            api_base_url=device_config["api_base_url"],
                            base_path=self.base_path,
                        )
                    except Exception as exc:
                        error = exc

                    try:
                        self.after(0, lambda: finish_file_saving(content, error))
                    except tk.TclError:
                        pass

                try:
                    threading.Thread(target=worker, daemon=True).start()
                except Exception as exc:
                    file_state["saving"] = False
                    save_button.config(state="normal")
                    reload_button.config(state="normal")
                    viewer_status.config(text="Nao foi possivel iniciar o salvamento.")
                    messagebox.showerror("Erro", str(exc), parent=viewer)

            save_button = tk.Button(
                toolbar_view, text="Salvar", command=save_file,
                font=("Segoe UI", 9, "bold"), bg="#16a34a",
                fg="#ffffff", relief="flat", padx=14, pady=7, cursor="hand2",
            )
            save_button.pack(side="right", padx=(8, 0))

            reload_button = tk.Button(
                toolbar_view, text="Atualizar", command=load_file,
                font=("Segoe UI", 9, "bold"), bg="#2563eb",
                fg="#ffffff", relief="flat", padx=14, pady=7, cursor="hand2",
            )
            reload_button.pack(side="right", padx=(8, 0))

            tk.Button(
                toolbar_view, text="Fechar", command=viewer.destroy,
                font=("Segoe UI", 9, "bold"), bg="#334155",
                fg="#ffffff", relief="flat", padx=14, pady=7, cursor="hand2",
            ).pack(side="right")

            load_file()

        def open_selected(event=None):
            if not state["ready"]:
                return
            selecionados = tree.selection()
            if not selecionados:
                return
            item = state["items"].get(selecionados[0])
            if not item:
                return

            nome = item.get("name", "")
            if not nome:
                return

            if item.get("type") == "directory":
                state["path"] = f"{state['path']}/{nome}" if state["path"] else nome
                load_folder()
                return

            if item.get("type") == "file":
                relative_path, target_root = resolve_item_location(item)
                open_report_file(relative_path, file_root=target_root)

        def go_back():
            if state["search_query"]:
                clear_search()
                return
            if not state["path"] or state["loading"]:
                return
            partes = state["path"].split("/")
            state["path"] = "/".join(partes[:-1])
            load_folder()

        def choose_new_report_name():
            if state["loading"]:
                return

            selecionados = tree.selection()
            if not selecionados:
                messagebox.showwarning(
                    "Renomear", "Selecione um arquivo ou pasta primeiro.", parent=window
                )
                return

            item = state["items"].get(selecionados[0])
            item_type = item.get("type") if item else None
            if item_type not in ("file", "directory"):
                messagebox.showwarning(
                    "Renomear", "Selecione um arquivo ou pasta valido.", parent=window
                )
                return

            is_directory = item_type == "directory"
            nome = item.get("name", "")
            if not nome:
                return

            # Pastas e arquivos sem extensao TXT mantem o nome completo;
            # arquivos TXT mostram o nome sem a extensao para facilitar a edicao.
            is_txt = (not is_directory) and nome.lower().endswith(".txt")
            initial_value = os.path.splitext(nome)[0] if is_txt else nome
            prompt = (
                "Digite o novo nome da pasta:" if is_directory
                else "Digite o novo nome do arquivo:"
            )

            novo_nome = simpledialog.askstring(
                "Renomear pasta" if is_directory else "Renomear relatorio", prompt,
                initialvalue=initial_value, parent=window,
            )
            if novo_nome is None:
                return

            novo_nome = novo_nome.strip()
            if not novo_nome:
                messagebox.showwarning(
                    "Renomear relatorio", "Informe um nome valido.", parent=window
                )
                return

            if any(ch in novo_nome for ch in '\\/:*?"<>|'):
                messagebox.showwarning(
                    "Renomear",
                    'O nome nao pode conter os caracteres \\ / : * ? " < > |',
                    parent=window,
                )
                return

            if is_txt and not novo_nome.lower().endswith(".txt"):
                novo_nome += ".txt"

            if novo_nome == nome:
                return

            source_path, source_root = resolve_item_location(item)
            rename_button.config(state="disabled")
            status.config(
                text="Renomeando pasta no servidor SHARK-API..." if is_directory
                else "Renomeando arquivo no servidor SHARK-API..."
            )

            def worker():
                error = None
                try:
                    from api_client import rename_report_file
                    rename_report_file(
                        device_id=device_config["device_id"],
                        source_path=source_path,
                        new_name=novo_nome,
                        root=source_root,
                        api_base_url=device_config["api_base_url"],
                        base_path=self.base_path,
                    )
                except Exception as exc:
                    error = exc

                def finish_rename():
                    try:
                        if not window.winfo_exists():
                            return
                    except tk.TclError:
                        return

                    rename_button.config(state="normal")
                    if error is not None:
                        status.config(text="Falha ao renomear.")
                        messagebox.showerror(
                            "Erro ao renomear", str(error), parent=window
                        )
                        return

                    status.config(
                        text="Pasta renomeada com sucesso no servidor." if is_directory
                        else "Relatorio renomeado com sucesso no servidor."
                    )
                    refresh_view()

                try:
                    self.after(0, finish_rename)
                except tk.TclError:
                    pass

            try:
                threading.Thread(target=worker, daemon=True).start()
            except Exception as exc:
                rename_button.config(state="normal")
                status.config(text="Nao foi possivel iniciar a renomeacao.")
                messagebox.showerror("Erro", str(exc), parent=window)

        # --------------------------------------------------------------
        # NOVO: REMOVER RELATORIO TXT PERMANENTEMENTE DO SERVIDOR
        # --------------------------------------------------------------
        def choose_remove_report():
            if state["loading"]:
                return

            selecionados = tree.selection()
            if not selecionados:
                messagebox.showwarning(
                    "Remover relatorio",
                    "Selecione um arquivo TXT primeiro.",
                    parent=window,
                )
                return

            item = state["items"].get(selecionados[0])
            if not item or item.get("type") != "file":
                messagebox.showwarning(
                    "Remover relatorio",
                    "A remocao esta disponivel somente para arquivos TXT.",
                    parent=window,
                )
                return

            nome = item.get("name", "")
            if not nome.lower().endswith(".txt"):
                messagebox.showwarning(
                    "Remover relatorio",
                    "Somente arquivos TXT podem ser removidos.",
                    parent=window,
                )
                return

            source_path, source_root = resolve_item_location(item)

            confirmar = messagebox.askyesno(
                "Confirmar remocao",
                f"Tem certeza de que deseja remover este relatorio?\n\n"
                f"Arquivo: {nome}\n\n"
                "O arquivo sera excluido permanentemente do servidor "
                "SHARK-API e nao podera ser recuperado.\n\n"
                "Deseja continuar?",
                icon="warning",
                default="no",
                parent=window,
            )

            if not confirmar:
                return

            state["loading"] = True
            remove_button.config(state="disabled")
            rename_button.config(state="disabled")
            move_button.config(state="disabled")
            refresh_button.config(state="disabled")
            back_button.config(state="disabled")
            root_selector.config(state="disabled")
            status.config(text="Removendo relatorio do servidor SHARK-API...")

            def worker():
                error = None
                try:
                    from api_client import delete_report_file
                    delete_report_file(
                        device_id=device_config["device_id"],
                        path=source_path,
                        root=source_root,
                        api_base_url=device_config["api_base_url"],
                        base_path=self.base_path,
                    )
                except Exception as exc:
                    error = exc

                def finish_remove():
                    try:
                        if not window.winfo_exists():
                            return
                    except tk.TclError:
                        return

                    state["loading"] = False
                    remove_button.config(state="normal")
                    rename_button.config(state="normal")
                    move_button.config(state="normal")
                    refresh_button.config(state="normal")
                    back_button.config(
                        state="normal" if (state["path"] or state["search_query"]) else "disabled"
                    )
                    root_selector.config(state="readonly")

                    if error is not None:
                        status.config(text="Falha ao remover o relatorio.")
                        messagebox.showerror(
                            "Erro ao remover relatorio",
                            str(error),
                            parent=window,
                        )
                        return

                    status.config(
                        text="Relatorio removido permanentemente do servidor."
                    )
                    refresh_view()
                    messagebox.showinfo(
                        "Remocao concluida",
                        f"O relatorio '{nome}' foi removido do servidor SHARK-API.",
                        parent=window,
                    )

                try:
                    self.after(0, finish_remove)
                except tk.TclError:
                    pass

            try:
                threading.Thread(target=worker, daemon=True).start()
            except Exception as exc:
                state["loading"] = False
                remove_button.config(state="normal")
                rename_button.config(state="normal")
                move_button.config(state="normal")
                refresh_button.config(state="normal")
                back_button.config(
                    state="normal" if (state["path"] or state["search_query"]) else "disabled"
                )
                root_selector.config(state="readonly")
                status.config(text="Nao foi possivel iniciar a remocao.")
                messagebox.showerror("Erro", str(exc), parent=window)

        def choose_destination_and_move():
            if state["loading"]:
                return

            selecionados = tree.selection()
            if not selecionados:
                messagebox.showwarning(
                    "Mover", "Selecione um arquivo ou pasta primeiro.", parent=window
                )
                return

            item = state["items"].get(selecionados[0])
            item_type = item.get("type") if item else None
            if item_type not in ("file", "directory"):
                messagebox.showwarning(
                    "Mover", "Selecione um arquivo ou pasta valido.", parent=window
                )
                return

            is_directory = item_type == "directory"
            nome = item.get("name", "")
            if not nome:
                return

            if not is_directory and not nome.lower().endswith(".txt"):
                messagebox.showwarning(
                    "Mover", "Somente arquivos TXT e pastas podem ser movidos.", parent=window
                )
                return

            source_path, source_root = resolve_item_location(item)

            destination_window = tk.Toplevel(window)
            destination_window.title("SharkApp - Escolher destino")
            destination_window.geometry("600x440")
            destination_window.minsize(480, 340)
            destination_window.configure(bg="#0d1117")
            destination_window.transient(window)
            destination_window.grab_set()
            destination_window.update_idletasks()
            set_dark_titlebar(destination_window)
            self._apply_window_icon(destination_window)

            initial_dest_label = get_root_label(source_root, source_path)
            destination_state = {
                "root": source_root,
                "path": "Legado" if initial_dest_label == "Legado" else "",
                "loading": False,
                "items": {},
            }

            top = tk.Frame(destination_window, bg="#141920", padx=14, pady=9)
            top.pack(fill="x")

            tk.Label(
                top, text="Escolha a pasta de destino",
                font=("Segoe UI", 10, "bold"), fg="#f3f4f6", bg="#141920",
            ).pack(anchor="w")

            tk.Label(
                top, text=f"Pasta: {nome}" if is_directory else f"Arquivo: {nome}",
                font=("Segoe UI", 8), fg="#9ca3af", bg="#141920",
            ).pack(anchor="w", pady=(2, 6))

            destination_root_var = tk.StringVar(value=initial_dest_label)
            destination_selector = ttk.Combobox(
                top, textvariable=destination_root_var,
                values=("Relatorios", "Relatorios Permanentes", "Legado"),
                state="readonly", width=26, style="Shark.TCombobox",
            )
            destination_selector.pack(anchor="w")

            tk.Frame(destination_window, bg="#21262d", height=1).pack(fill="x")

            destination_path_label = tk.Label(
                destination_window, text="Relatorios /",
                font=("Segoe UI", 8, "bold"), fg="#8b949e",
                bg="#0d1117", anchor="w", padx=14, pady=5,
            )
            destination_path_label.pack(fill="x")

            destination_tree_frame = tk.Frame(destination_window, bg="#0d1117", padx=14, pady=2)
            destination_tree_frame.pack(fill="both", expand=True)

            destination_border = tk.Frame(
                destination_tree_frame, bg="#22272e",
                highlightthickness=1, highlightbackground="#30363d",
            )
            destination_border.pack(fill="both", expand=True)

            destination_tree = ttk.Treeview(
                destination_border, columns=("type",),
                show="tree headings", selectmode="browse",
                style="Shark.Treeview",
            )
            destination_tree.heading("#0", text="Pasta", anchor="w")
            destination_tree.heading("type", text="Tipo", anchor="center")
            destination_tree.column("#0", width=400)
            destination_tree.column("type", width=85, anchor="center", stretch=False)

            destination_tree.tag_configure("evenrow", background="#262c34")
            destination_tree.tag_configure("oddrow", background="#20252c")
            destination_tree.tag_configure("folder", foreground="#93c5fd")

            destination_scroll = ttk.Scrollbar(
                destination_border, orient="vertical", command=destination_tree.yview,
                style="Shark.Vertical.TScrollbar",
            )
            destination_tree.configure(yscrollcommand=destination_scroll.set)
            destination_tree.pack(side="left", fill="both", expand=True)
            destination_scroll.pack(side="right", fill="y")

            destination_status = tk.Label(
                destination_window, text="Carregando pastas...",
                font=("Segoe UI", 8), fg="#8b949e", bg="#0d1117",
                anchor="w", padx=14, pady=4,
            )
            destination_status.pack(fill="x")

            def update_destination_path():
                caminho = destination_state["path"]
                raiz = get_root_label(destination_state["root"], caminho)
                destination_root_var.set(raiz)
                if raiz == "Legado":
                    sub = caminho[len("Legado"):].lstrip("/")
                    destination_path_label.config(
                        text="Legado /" + (sub.replace("/", " / ") if sub else "")
                    )
                else:
                    destination_path_label.config(
                        text=raiz + " /" + (caminho.replace("/", " / ") if caminho else "")
                    )

            def finish_destination_loading(result, error, requested_root, requested_path):
                destination_state["loading"] = False
                try:
                    if not destination_window.winfo_exists():
                        return
                except tk.TclError:
                    return

                if (
                    destination_state["root"] != requested_root
                    or destination_state["path"] != requested_path
                ):
                    return

                for child in destination_tree.get_children():
                    destination_tree.delete(child)
                destination_state["items"] = {}

                if error is not None:
                    destination_status.config(text="Nao foi possivel consultar esta raiz.")
                    messagebox.showerror(
                        "Destino indisponivel", str(error), parent=destination_window
                    )
                    return

                row_idx = 0
                for index, entry in enumerate(result.get("items", [])):
                    if entry.get("type") != "directory":
                        continue
                    key = str(index)
                    destination_state["items"][key] = entry
                    stripe = "evenrow" if row_idx % 2 == 0 else "oddrow"
                    destination_tree.insert(
                        "", "end", iid=key,
                        text=f'\u25B8 {entry.get("name", "")}',
                        tags=(stripe, "folder"),
                        values=("Pasta",),
                    )
                    row_idx += 1

                destination_status.config(
                    text=(
                        f"{len(destination_state['items'])} pasta(s) encontrada(s). "
                        "A pasta atual e o destino selecionado."
                    )
                )

            def load_destination_folder():
                if destination_state["loading"]:
                    return
                destination_state["loading"] = True
                requested_root = destination_state["root"]
                requested_path = destination_state["path"]
                update_destination_path()
                destination_status.config(text="Consultando pastas no servidor...")
                use_destination_button.config(state="disabled")
                destination_back_button.config(state="normal" if requested_path else "disabled")

                def worker():
                    result = None
                    error = None
                    try:
                        from api_client import list_reports
                        result = list_reports(
                            device_id=device_config["device_id"],
                            root=requested_root,
                            path=requested_path,
                            api_base_url=device_config["api_base_url"],
                            base_path=self.base_path,
                        )
                    except Exception as exc:
                        error = exc

                    try:
                        self.after(
                            0,
                            lambda: (
                                use_destination_button.config(state="normal"),
                                finish_destination_loading(result, error, requested_root, requested_path),
                            ),
                        )
                    except tk.TclError:
                        pass

                try:
                    threading.Thread(target=worker, daemon=True).start()
                except Exception as exc:
                    destination_state["loading"] = False
                    use_destination_button.config(state="normal")
                    destination_status.config(text="Nao foi possivel iniciar a consulta.")
                    messagebox.showerror("Erro", str(exc), parent=destination_window)

            def change_destination_root(event=None):
                if destination_state["loading"]:
                    destination_root_var.set(
                        get_root_label(destination_state["root"], destination_state["path"])
                    )
                    return
                selected_dest = destination_root_var.get()
                if selected_dest == "Relatorios Permanentes":
                    destination_state["root"] = "permanent"
                    destination_state["path"] = ""
                elif selected_dest == "Legado":
                    destination_state["root"] = "normal"
                    destination_state["path"] = "Legado"
                else:
                    destination_state["root"] = "normal"
                    destination_state["path"] = ""
                load_destination_folder()

            def open_destination_folder(event=None):
                selected = destination_tree.selection()
                if not selected:
                    return
                entry = destination_state["items"].get(selected[0])
                if not entry:
                    return
                folder_name = entry.get("name", "")
                destination_state["path"] = (
                    f"{destination_state['path']}/{folder_name}"
                    if destination_state["path"] else folder_name
                )
                load_destination_folder()

            def destination_go_back():
                if not destination_state["path"] or destination_state["loading"]:
                    return
                parts = destination_state["path"].split("/")
                destination_state["path"] = "/".join(parts[:-1])
                load_destination_folder()

            def execute_move():
                if destination_state["loading"]:
                    return
                destination_root = destination_state["root"]
                destination_path = destination_state["path"]
                source_parent = source_path.rsplit("/", 1)[0] if "/" in source_path else ""

                if source_root == destination_root and source_parent == destination_path:
                    messagebox.showinfo(
                        "Mover pasta" if is_directory else "Mover relatorio",
                        "A pasta ja esta neste local." if is_directory else "O arquivo ja esta nesta pasta.",
                        parent=destination_window,
                    )
                    return

                if is_directory and source_root == destination_root:
                    src_norm = source_path.strip("/").lower()
                    dst_norm = destination_path.strip("/").lower()
                    if dst_norm == src_norm or dst_norm.startswith(src_norm + "/"):
                        messagebox.showwarning(
                            "Mover pasta",
                            "Nao e possivel mover uma pasta para dentro dela mesma.",
                            parent=destination_window,
                        )
                        return

                use_destination_button.config(state="disabled")
                destination_back_button.config(state="disabled")
                destination_selector.config(state="disabled")
                destination_status.config(
                    text="Movendo pasta no servidor SHARK-API..." if is_directory
                    else "Movendo arquivo no servidor SHARK-API..."
                )

                def worker():
                    error = None
                    try:
                        from api_client import move_report_file
                        move_report_file(
                            device_id=device_config["device_id"],
                            source_path=source_path,
                            destination_path=destination_path,
                            source_root=source_root,
                            destination_root=destination_root,
                            api_base_url=device_config["api_base_url"],
                            base_path=self.base_path,
                        )
                    except Exception as exc:
                        error = exc

                    def finish_move():
                        try:
                            if not destination_window.winfo_exists():
                                return
                        except tk.TclError:
                            return

                        if error is not None:
                            use_destination_button.config(state="normal")
                            destination_back_button.config(
                                state="normal" if destination_state["path"] else "disabled"
                            )
                            destination_selector.config(state="readonly")
                            destination_status.config(
                                text="Falha ao mover a pasta." if is_directory else "Falha ao mover o relatorio."
                            )
                            messagebox.showerror(
                                "Erro ao mover pasta" if is_directory else "Erro ao mover relatorio",
                                str(error),
                                parent=destination_window,
                            )
                            return

                        destination_window.destroy()
                        status.config(
                            text="Pasta movida com sucesso no servidor." if is_directory
                            else "Relatorio movido com sucesso no servidor."
                        )
                        refresh_view()
                        messagebox.showinfo(
                            "Movimentacao concluida",
                            "A pasta foi movida para o destino escolhido." if is_directory
                            else "O relatorio foi movido para a pasta escolhida.",
                            parent=window,
                        )

                    try:
                        self.after(0, finish_move)
                    except tk.TclError:
                        pass

                try:
                    threading.Thread(target=worker, daemon=True).start()
                except Exception as exc:
                    use_destination_button.config(state="normal")
                    destination_back_button.config(
                        state="normal" if destination_state["path"] else "disabled"
                    )
                    destination_selector.config(state="readonly")
                    destination_status.config(text="Nao foi possivel iniciar a movimentacao.")
                    messagebox.showerror("Erro", str(exc), parent=destination_window)

            destination_selector.bind("<<ComboboxSelected>>", change_destination_root)
            destination_tree.bind("<Double-1>", open_destination_folder)

            tk.Frame(destination_window, bg="#21262d", height=1).pack(fill="x", side="bottom")
            bottom = tk.Frame(destination_window, bg="#141920", padx=14, pady=7)
            bottom.pack(fill="x", side="bottom")

            destination_back_button = tk.Button(
                bottom, text=icons["back"], command=destination_go_back,
                font=icon_font, bg="#334155", fg="#ffffff",
                activebackground="#475569", activeforeground="#ffffff",
                relief="flat", bd=0, width=3, pady=3, cursor="hand2", state="disabled",
            )
            destination_back_button.pack(side="left")
            attach_tooltip(destination_back_button, "Voltar")
            bind_button_hover(destination_back_button, "#334155", "#475569")

            dest_cancel_btn = tk.Button(
                bottom, text="Cancelar", command=destination_window.destroy,
                font=("Segoe UI", 8, "bold"), bg="#475569", fg="#ffffff",
                activebackground="#334155", activeforeground="#ffffff",
                relief="flat", bd=0, padx=12, pady=4, cursor="hand2",
            )
            dest_cancel_btn.pack(side="right", padx=(6, 0))
            bind_button_hover(dest_cancel_btn, "#475569", "#334155")

            use_destination_button = tk.Button(
                bottom, text="Mover para esta pasta", command=execute_move,
                font=("Segoe UI", 8, "bold"), bg="#16a34a", fg="#ffffff",
                activebackground="#15803d", activeforeground="#ffffff",
                relief="flat", bd=0, padx=12, pady=4, cursor="hand2",
            )
            use_destination_button.pack(side="right")
            bind_button_hover(use_destination_button, "#16a34a", "#15803d")
            load_destination_folder()

        tree.bind("<Double-1>", open_selected)

        # Botoes de acao enxutos com icones (mantendo as cores originais)
        remove_button = tk.Button(
            toolbar, text=icons["remove"], command=choose_remove_report,
            font=icon_font, bg="#dc2626", fg="#ffffff",
            activebackground="#b91c1c", activeforeground="#ffffff",
            relief="flat", bd=0, width=3, pady=3, cursor="hand2",
        )
        remove_button.pack(side="right", padx=(5, 0))
        attach_tooltip(remove_button, "Remover")
        bind_button_hover(remove_button, "#dc2626", "#b91c1c")

        rename_button = tk.Button(
            toolbar, text=icons["rename"], command=choose_new_report_name,
            font=icon_font, bg="#7c3aed", fg="#ffffff",
            activebackground="#6d28d9", activeforeground="#ffffff",
            relief="flat", bd=0, width=3, pady=3, cursor="hand2",
        )
        rename_button.pack(side="right", padx=(5, 0))
        attach_tooltip(rename_button, "Renomear")
        bind_button_hover(rename_button, "#7c3aed", "#6d28d9")

        move_button = tk.Button(
            toolbar, text=icons["move"], command=choose_destination_and_move,
            font=icon_font, bg="#16a34a", fg="#ffffff",
            activebackground="#15803d", activeforeground="#ffffff",
            relief="flat", bd=0, width=3, pady=3, cursor="hand2",
        )
        move_button.pack(side="right", padx=(5, 0))
        attach_tooltip(move_button, "Mover")
        bind_button_hover(move_button, "#16a34a", "#15803d")

        refresh_button = tk.Button(
            toolbar, text=icons["refresh"], command=refresh_view,
            font=icon_font, bg="#2563eb", fg="#ffffff",
            activebackground="#1d4ed8", activeforeground="#ffffff",
            relief="flat", bd=0, width=3, pady=3, cursor="hand2",
        )
        refresh_button.pack(side="right", padx=(5, 0))
        attach_tooltip(refresh_button, "Atualizar")
        bind_button_hover(refresh_button, "#2563eb", "#1d4ed8")

        back_button = tk.Button(
            toolbar, text=icons["back"], command=go_back,
            font=icon_font, bg="#334155", fg="#ffffff",
            activebackground="#475569", activeforeground="#ffffff",
            relief="flat", bd=0, width=3, pady=3, cursor="hand2", state="disabled",
        )
        back_button.pack(side="right", padx=(5, 0))
        attach_tooltip(back_button, "Voltar")
        bind_button_hover(back_button, "#334155", "#475569")

        close_btn = tk.Button(
            footer, text="Fechar", command=close_report_manager,
            font=("Segoe UI", 8, "bold"), bg="#334155", fg="#ffffff",
            activebackground="#475569", activeforeground="#ffffff",
            relief="flat", bd=0, padx=12, pady=3, cursor="hand2",
        )
        close_btn.pack(side="right")
        bind_button_hover(close_btn, "#334155", "#475569")

        root_selector.config(state="disabled")
        search_entry.config(state="disabled")
        search_icon_btn.config(state="disabled")
        clear_search_btn.config(state="disabled")
        remove_button.config(state="disabled")
        rename_button.config(state="disabled")
        move_button.config(state="disabled")
        refresh_button.config(state="disabled")
        back_button.config(state="disabled")

        def set_controls_ready():
            root_selector.config(state="readonly")
            search_entry.config(state="normal")
            search_icon_btn.config(state="normal")
            clear_search_btn.config(state="normal")
            remove_button.config(state="normal")
            rename_button.config(state="normal")
            move_button.config(state="normal")
            refresh_button.config(state="normal")

        def on_connect_done(connected, prov_ok, error):
            try:
                if session_state["closed"] or not window.winfo_exists():
                    return
            except tk.TclError:
                return

            if error is not None:
                close_report_manager()
                if isinstance(error, InventoryError):
                    messagebox.showerror(error.title, error.message, parent=self)
                else:
                    messagebox.showerror(
                        "Gerenciador de Relatorios",
                        f"Nao foi possivel validar o dispositivo: {error}",
                        parent=self,
                    )
                return

            if not connected:
                close_report_manager()
                messagebox.showerror(
                    "Falha de conexao com a API",
                    f"Nao foi possivel conectar ao servidor SHARK-API ({device_config['api_base_url']}).\n"
                    "Verifique a rede ou se o servidor esta ativo.",
                    parent=self,
                )
                return

            if not prov_ok:
                close_report_manager()
                return

            state["ready"] = True
            state["loading"] = False
            set_controls_ready()
            load_folder()

        def update_connect_status(msg):
            def apply_msg():
                try:
                    if not session_state["closed"] and window.winfo_exists():
                        status.config(text=msg)
                except tk.TclError:
                    pass
            try:
                self.after(0, apply_msg)
            except tk.TclError:
                pass

        def connect_worker():
            net_session = None
            connected = False
            prov_ok = False
            error = None
            was_closed = False
            try:
                from api_client import ApiConnectivitySession
                net_session = ApiConnectivitySession(
                    device_config["api_base_url"],
                    temp_ip_start=device_config["temp_ip_start"],
                    temp_ip_end=device_config["temp_ip_end"],
                    on_status=update_connect_status,
                )
                net_session.enter()
                with session_state["lock"]:
                    session_state["session"] = net_session
                    if session_state["closed"]:
                        return
                connected = bool(net_session.connected)
                if connected:
                    update_connect_status("Validando dispositivo...")
                    prov_ok = bool(
                        self._ensure_device_provisioned_in_worker(
                            device_config, allow_interactive=True
                        )
                    )
            except Exception as exc:
                error = exc
            finally:
                sess_to_close = None
                with session_state["lock"]:
                    session_state["connecting"] = False
                    was_closed = session_state["closed"]
                    if was_closed or error is not None or not connected or not prov_ok:
                        sess_to_close = session_state["session"] or net_session
                        session_state["session"] = None
                if sess_to_close is not None:
                    try:
                        sess_to_close.close()
                    except Exception:
                        pass

            if not was_closed:
                try:
                    self.after(0, lambda: on_connect_done(connected, prov_ok, error))
                except tk.TclError:
                    pass

        threading.Thread(target=connect_worker, daemon=True).start()

    def build_ui(self):
        main_container = tk.Frame(self, bg="#111418")
        main_container.pack(fill="both", expand=True)

        canvas = tk.Canvas(main_container, bg="#111418", highlightthickness=0)

        sb_width = 10
        sb_canvas = tk.Canvas(main_container, width=sb_width, bg="#0d0f12", highlightthickness=0, bd=0)
        sb_thumb_id = sb_canvas.create_rectangle(0, 0, sb_width, 50, fill="#334155", outline="", tags="thumb")
        sb_dragging = [False]
        sb_drag_y = [0]

        def sb_update_thumb(*args):
            if len(args) == 2:
                top, bottom = float(args[0]), float(args[1])
                sb_h = sb_canvas.winfo_height()
                y1 = int(top * sb_h)
                y2 = int(bottom * sb_h)
                if y2 - y1 < 20:
                    y2 = y1 + 20
                sb_canvas.coords(sb_thumb_id, 1, y1, sb_width - 1, y2)
                if top <= 0.0 and bottom >= 1.0:
                    sb_canvas.itemconfig(sb_thumb_id, state="hidden")
                else:
                    sb_canvas.itemconfig(sb_thumb_id, state="normal")

        def sb_on_press(event):
            tx1, ty1, tx2, ty2 = sb_canvas.coords(sb_thumb_id)
            if ty1 <= event.y <= ty2:
                sb_dragging[0] = True
                sb_drag_y[0] = event.y - ty1
            else:
                sb_h = sb_canvas.winfo_height()
                fraction = event.y / sb_h
                canvas.yview_moveto(fraction)

        def sb_on_drag(event):
            if sb_dragging[0]:
                sb_h = sb_canvas.winfo_height()
                new_top = (event.y - sb_drag_y[0]) / sb_h
                canvas.yview_moveto(max(0.0, min(1.0, new_top)))

        def sb_on_release(event):
            sb_dragging[0] = False

        def sb_on_enter(event):
            sb_canvas.itemconfig(sb_thumb_id, fill="#475569")

        def sb_on_leave(event):
            sb_canvas.itemconfig(sb_thumb_id, fill="#334155")

        sb_canvas.bind("<ButtonPress-1>", sb_on_press)
        sb_canvas.bind("<B1-Motion>", sb_on_drag)
        sb_canvas.bind("<ButtonRelease-1>", sb_on_release)
        sb_canvas.bind("<Enter>", sb_on_enter)
        sb_canvas.bind("<Leave>", sb_on_leave)

        scrollable_frame = tk.Frame(canvas, bg="#111418")
        scrollable_frame.bind(
            "<Configure>",
            lambda e: canvas.configure(scrollregion=canvas.bbox("all"))
        )

        canvas_window = canvas.create_window((0, 0), window=scrollable_frame, anchor="nw")

        def draw_bg_texture(event):
            canvas.delete("bg_dots")
            w, h = event.width, event.height
            spacing = 30
            for x in range(0, w, spacing):
                for y in range(0, h, spacing):
                    offset = (spacing // 2) if (y // spacing) % 2 else 0
                    canvas.create_oval(
                        x + offset, y, x + offset + 2, y + 2,
                        fill="#1a1e24", outline="", tags="bg_dots"
                    )
            canvas.tag_lower("bg_dots")
            canvas.itemconfig(canvas_window, width=event.width)
            if hasattr(self, 'buttons_list') and self.buttons_list:
                available_width = event.width - 40
                cols = max(1, available_width // 220)
                for idx, btn in enumerate(self.buttons_list):
                    btn.grid(row=idx // cols, column=idx % cols, padx=10, pady=10)

        canvas.bind("<Configure>", draw_bg_texture)
        canvas.pack(side="left", fill="both", expand=True)
        sb_canvas.pack(side="right", fill="y")
        canvas.configure(yscrollcommand=sb_update_thumb)

        def _on_mousewheel(event):
            canvas.yview_scroll(int(-1*(event.delta/120)), "units")
        self.bind_all("<MouseWheel>", _on_mousewheel)

        header = tk.Frame(scrollable_frame, bg="#111418")
        header.pack(pady=(40, 20), fill="x")

        title_row = tk.Frame(header, bg="#111418")
        title_row.pack()

        if self.header_icon:
            icon_lbl = tk.Label(title_row, image=self.header_icon, bg="#111418")
            icon_lbl.image = self.header_icon
            icon_lbl.pack(side="left", padx=(0, 15))

        title_lbl = tk.Label(title_row, text="SHARKAPP", font=("Segoe UI Light", 32), fg="#f3f4f6", bg="#111418")
        title_lbl.pack(side="left")

        sub_lbl = tk.Label(header, text="IT WORKSTATION & INVENTORY SUITE", font=("Segoe UI", 10, "bold"), fg="#8b949e", bg="#111418")
        sub_lbl.pack(pady=(5, 15))

        admin_lbl = tk.Label(header, text="🟢 RUNNING AS ADMIN", font=("Segoe UI", 9, "bold"), fg="#10b981", bg="#1e293b", padx=15, pady=5, relief="flat")
        admin_lbl.pack()

        self._pending_banner = tk.Frame(
            header, bg="#2d2111", highlightthickness=1, highlightbackground="#b45309", padx=14, pady=8
        )
        self._pending_label = tk.Label(
            self._pending_banner, text="", font=("Segoe UI", 9, "bold"),
            fg="#fde68a", bg="#2d2111"
        )
        self._pending_label.pack(side="left", padx=(0, 12))
        self._pending_btn = tk.Button(
            self._pending_banner, text="Enviar pendentes agora",
            command=lambda: self.start_pending_sync(silent_if_offline=False),
            font=("Segoe UI", 9, "bold"), bg="#d97706", fg="#ffffff",
            activebackground="#b45309", activeforeground="#ffffff",
            relief="flat", padx=12, pady=4, cursor="hand2"
        )
        self._pending_btn.pack(side="left")

        grid_wrapper = tk.Frame(scrollable_frame, bg="#111418")
        grid_wrapper.pack(expand=True, pady=10)
        self.buttons_list = []

        buttons = [
            ("🔑", "Ativação (BIOS)", "Obtem a chave contida na BIOS e ativa o Windows automaticamente.", "bios_key"),
            ("🔄", "Atualizar Aplicativos", "Atualiza o Windows e todos os programas pendentes usando Winget.", "winget"),
            ("🧰", "Reparar Sistema", "Usa SFC e DISM para encontrar e corrigir arquivos vitais do sistema corrompidos.", "sfc"),
            ("💽", "Verificar Disco", "Inicia a verificação por problemas no sistema de arquivos ou setores defeituosos.", "chkdsk"),
            ("🌐", "Diagnóstico de Rede", "Libera, renova IP e faz uma limpeza completa no cache de registro DNS.", "network"),
            ("📋", "Criar Inventário", "Gera um relatório minucioso dos componentes de hardware da máquina atual no servidor.", "inventory"),
            ("⚙️", "Chris Titus Tool", "Inicia uma ferramenta utilitária e avançada para debloat, tweaks e instalações essenciais.", "titus"),
            ("R", "Gerenciar Relatorios", "Visualiza e gerencia os relatorios da equipe no servidor.", "reports"),
        ]

        for idx, (icon, title, desc, action) in enumerate(buttons):
            num = idx + 1
            btn = CustomButton(
                grid_wrapper, num, icon, title, desc,
                lambda a=action: self.execute_action(a)
            )
            self.buttons_list.append(btn)
            self.bind(str(num), lambda e, a=action: self.execute_action(a))
            self.bind(f"<KP_{num}>", lambda e, a=action: self.execute_action(a))


if __name__ == "__main__":
    app = SharkApp()
    app.mainloop()
