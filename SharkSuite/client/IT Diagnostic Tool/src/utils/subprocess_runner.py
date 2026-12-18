"""Execução segura e silenciosa de comandos Windows e scripts PowerShell."""

from __future__ import annotations

import json
import locale
import subprocess
import sys
from dataclasses import dataclass
from typing import Any


CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


@dataclass
class CommandResult:
    """Resultado padronizado da execução de um comando externo."""

    returncode: int
    stdout: str
    stderr: str
    timed_out: bool = False
    error: str = ""

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out and not self.error


def _decode_bytes(data: bytes | None, prefer_oem: bool = False) -> str:
    if not data:
        return ""
    encodings = ["utf-8", "cp850", "cp1252", locale.getpreferredencoding(False) or "utf-8"]
    if prefer_oem:
        encodings = ["cp850", "cp437", "utf-8", "cp1252"]
    for enc in encodings:
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def run_subprocess(
    args: list[str],
    timeout: int = 8,
    prefer_oem: bool = False,
) -> CommandResult:
    """Executa comando nativo sem abrir janela de console no Windows."""
    kwargs: dict[str, Any] = {
        "capture_output": True,
        "timeout": timeout,
    }
    if sys.platform.startswith("win"):
        kwargs["creationflags"] = CREATE_NO_WINDOW

    try:
        completed = subprocess.run(args, **kwargs)
        return CommandResult(
            returncode=completed.returncode,
            stdout=_decode_bytes(completed.stdout, prefer_oem=prefer_oem),
            stderr=_decode_bytes(completed.stderr, prefer_oem=prefer_oem),
        )
    except subprocess.TimeoutExpired:
        return CommandResult(
            returncode=-1,
            stdout="",
            stderr="",
            timed_out=True,
            error=f"Tempo limite excedido ({timeout}s).",
        )
    except OSError as exc:
        return CommandResult(
            returncode=-1,
            stdout="",
            stderr="",
            error=str(exc),
        )


def run_powershell(script: str, timeout: int = 10) -> CommandResult:
    """Executa um script PowerShell garantindo saída em UTF-8."""
    wrapped = (
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
        "$OutputEncoding = [System.Text.Encoding]::UTF8; "
        + script
    )
    return run_subprocess(
        [
            "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            wrapped,
        ],
        timeout=timeout,
        prefer_oem=False,
    )


def run_powershell_json(script: str, timeout: int = 10) -> Any:
    """Executa script PowerShell esperando JSON e retorna dict/list ou None."""
    result = run_powershell(script, timeout=timeout)
    if not result.ok or not result.stdout.strip():
        return None
    raw = result.stdout.strip()
    # Alguns scripts podem emitir linhas antes do JSON; tenta extrair a partir do primeiro { ou [
    start_obj = raw.find("{")
    start_arr = raw.find("[")
    candidates = [i for i in (start_obj, start_arr) if i != -1]
    if not candidates:
        return None
    raw = raw[min(candidates):]
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None
