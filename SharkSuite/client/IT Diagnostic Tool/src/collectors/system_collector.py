"""Coletor de informações do Sistema Operacional, máquina e segurança básica."""

from __future__ import annotations

import getpass
import platform
import socket
import time
from datetime import datetime
from typing import Any

import psutil

from src.models import SecurityStatus, SystemInfo
from src.utils.formatters import clean_str, format_uptime
from src.utils.subprocess_runner import run_powershell_json

try:
    import winreg
except ImportError:  # pragma: no cover
    winreg = None  # type: ignore[assignment]


def _read_registry_system() -> dict[str, str]:
    """Lê dados básicos do Windows e placa/modelo diretamente do Registro."""
    data: dict[str, str] = {}
    if winreg is None:
        return data

    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\Windows NT\CurrentVersion",
        ) as key:
            for name in ("ProductName", "DisplayVersion", "ReleaseId", "CurrentBuild", "CurrentBuildNumber", "EditionID", "UBR"):
                try:
                    val, _ = winreg.QueryValueEx(key, name)
                    data[name] = str(val)
                except OSError:
                    pass
    except OSError:
        pass

    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"HARDWARE\DESCRIPTION\System\BIOS",
        ) as key:
            for name in ("SystemManufacturer", "SystemProductName", "BaseBoardManufacturer", "BaseBoardProduct"):
                try:
                    val, _ = winreg.QueryValueEx(key, name)
                    data[name] = str(val)
                except OSError:
                    pass
    except OSError:
        pass

    return data


def _normalize_windows_name(raw_name: str, build_str: str, edition: str = "") -> str:
    """Corrige o bug conhecido do Registro onde Windows 11 reporta 'Windows 10'."""
    name = raw_name.strip() if raw_name else "Windows"
    try:
        build_num = int("".join(ch for ch in str(build_str).split(".")[0] if ch.isdigit()) or "0")
    except ValueError:
        build_num = 0

    if build_num >= 22000 and "Windows 10" in name:
        name = name.replace("Windows 10", "Windows 11")
    if name.startswith("Microsoft "):
        name = name[len("Microsoft "):]
    if edition and edition.lower() not in name.lower() and "windows" in name.lower():
        # Evita duplicar se já está incluso
        pass
    return name


def _query_system_cim() -> dict[str, Any]:
    """Coleta OS, computador e indicadores básicos de segurança via PowerShell CIM."""
    script = r"""
$ErrorActionPreference = 'SilentlyContinue'
$os = Get-CimInstance Win32_OperatingSystem | Select-Object -First 1 Caption, Version, BuildNumber, OSArchitecture, LastBootUpTime
$cs = Get-CimInstance Win32_ComputerSystem | Select-Object -First 1 Manufacturer, Model, SystemType
$bios = Get-CimInstance Win32_BIOS | Select-Object -First 1 SerialNumber
$def = $null
try { $def = (Get-MpComputerStatus).RealTimeProtectionEnabled } catch {}
$secBoot = $null
try { $secBoot = Confirm-SecureBootUEFI } catch {}
$tpm = $null
try { $tpm = (Get-Tpm).TpmPresent } catch {}
$bl = $null
try {
    $vol = Get-BitLockerVolume -MountPoint $env:SystemDrive
    if ($vol) { $bl = ($vol.ProtectionStatus -eq 'On' -or $vol.ProtectionStatus -eq 1) }
} catch {}
[PSCustomObject]@{
    OS = $os
    CS = $cs
    BIOS = $bios
    Defender = $def
    SecureBoot = $secBoot
    TPM = $tpm
    BitLocker = $bl
} | ConvertTo-Json -Depth 3
"""
    result = run_powershell_json(script, timeout=8)
    return result if isinstance(result, dict) else {}


def collect_system_info() -> SystemInfo:
    """Coleta informações completas do sistema operacional e host."""
    info = SystemInfo()
    info.hostname = socket.gethostname() or platform.node() or "Desconhecido"
    try:
        info.username = getpass.getuser()
    except Exception:
        info.username = "Desconhecido"

    arch = platform.machine() or platform.architecture()[0]
    info.architecture = "64-bit (x64)" if "64" in arch and "ARM" not in arch.upper() else arch

    boot_ts = psutil.boot_time()
    uptime_secs = max(0.0, time.time() - boot_ts)
    info.uptime_seconds = uptime_secs
    info.uptime_formatted = format_uptime(uptime_secs)
    info.boot_time = datetime.fromtimestamp(boot_ts).strftime("%d/%m/%Y %H:%M:%S")

    reg = _read_registry_system()
    build = reg.get("CurrentBuild") or reg.get("CurrentBuildNumber") or platform.version().split(".")[-1]
    ubr = reg.get("UBR", "")
    display_ver = reg.get("DisplayVersion") or reg.get("ReleaseId") or ""
    raw_name = reg.get("ProductName") or f"Windows {platform.release()}"

    info.os_edition = clean_str(reg.get("EditionID"), "")
    info.os_version = display_ver or platform.release()
    info.os_build = f"{build}.{ubr}" if build and ubr else build
    info.os_name = _normalize_windows_name(raw_name, build, info.os_edition)
    info.manufacturer = clean_str(reg.get("SystemManufacturer") or reg.get("BaseBoardManufacturer"), "Indisponível")
    info.model = clean_str(reg.get("SystemProductName") or reg.get("BaseBoardProduct"), "Indisponível")

    cim = _query_system_cim()
    if cim:
        os_obj = cim.get("OS") or {}
        cs_obj = cim.get("CS") or {}
        bios_obj = cim.get("BIOS") or {}

        if isinstance(os_obj, dict):
            cim_build = str(os_obj.get("BuildNumber") or build)
            cim_caption = clean_str(os_obj.get("Caption"), "")
            if cim_caption:
                info.os_name = _normalize_windows_name(cim_caption, cim_build)
            if os_obj.get("OSArchitecture"):
                info.architecture = clean_str(os_obj.get("OSArchitecture"), info.architecture)
            if cim_build and not info.os_build:
                info.os_build = cim_build

        if isinstance(cs_obj, dict):
            mfr = clean_str(cs_obj.get("Manufacturer"), "")
            mdl = clean_str(cs_obj.get("Model"), "")
            if mfr:
                info.manufacturer = mfr
            if mdl:
                info.model = mdl

        if isinstance(bios_obj, dict):
            sn = clean_str(bios_obj.get("SerialNumber"), "")
            if sn:
                info.serial_number = sn

        info.security = SecurityStatus(
            defender_enabled=cim.get("Defender") if isinstance(cim.get("Defender"), bool) else None,
            secure_boot=cim.get("SecureBoot") if isinstance(cim.get("SecureBoot"), bool) else None,
            tpm_present=cim.get("TPM") if isinstance(cim.get("TPM"), bool) else None,
            bitlocker_protected=cim.get("BitLocker") if isinstance(cim.get("BitLocker"), bool) else None,
        )

    return info
