"""Coletor de Armazenamento: partições, uso de disco, taxa de I/O e SMART."""

from __future__ import annotations

import time
from typing import Any

import psutil

from src.models import PartitionInfo, PhysicalDiskInfo, StorageInfo
from src.utils.formatters import clean_str
from src.utils.subprocess_runner import run_powershell_json

try:
    import winreg
except ImportError:  # pragma: no cover
    winreg = None  # type: ignore[assignment]

_LAST_IO_SAMPLE: tuple[float, int, int] | None = None


def _map_media_type(value: Any, bus_type: str = "") -> str:
    if value is None:
        return "SSD/NVMe" if "NVMe" in bus_type else "Desconhecido"
    text = str(value).strip()
    num_map = {
        "0": "Não especificado",
        "3": "HDD",
        "4": "SSD",
        "5": "SCM",
    }
    if text in num_map:
        return "NVMe SSD" if num_map[text] == "SSD" and "NVMe" in bus_type else num_map[text]
    upper = text.upper()
    if upper == "SSD" and "NVME" in bus_type.upper():
        return "NVMe SSD"
    if upper in {"HDD", "SSD", "SCM"}:
        return upper
    if "SOLID STATE" in upper:
        return "SSD"
    if "FIXED HARD DISK" in upper:
        return "Disco Fixo"
    return text or "Desconhecido"


def _map_bus_type(value: Any) -> str:
    if value is None:
        return "Desconhecido"
    text = str(value).strip()
    num_map = {
        "1": "SCSI",
        "2": "ATAPI",
        "3": "ATA",
        "7": "USB",
        "8": "RAID",
        "9": "iSCSI",
        "10": "SAS",
        "11": "SATA",
        "12": "SD",
        "14": "Virtual",
        "17": "NVMe",
    }
    return num_map.get(text, text or "Desconhecido")


def _map_health_status(value: Any) -> str:
    if value is None:
        return "Desconhecido"
    text = str(value).strip()
    num_map = {
        "0": "Healthy",
        "1": "Warning",
        "2": "Unhealthy",
    }
    mapped = num_map.get(text, text)
    pt_map = {
        "Healthy": "Saudável",
        "Warning": "Atenção",
        "Unhealthy": "Crítico",
        "OK": "Saudável",
    }
    return pt_map.get(mapped, mapped)


def _read_registry_disk_fallback() -> list[PhysicalDiskInfo]:
    """Fallback básico via Registro quando PowerShell/CIM de storage estiver indisponível."""
    disks: list[PhysicalDiskInfo] = []
    if winreg is None:
        return disks
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Services\disk\Enum") as key:
            count, _ = winreg.QueryValueEx(key, "Count")
            for idx in range(int(count)):
                try:
                    raw = str(winreg.QueryValueEx(key, str(idx))[0])
                except OSError:
                    continue
                upper = raw.upper()
                bus = "NVMe" if "NVME" in upper else ("USB" if "USBSTOR" in upper else "SATA/SCSI")
                # Extrai nome amigável removendo marcadores SCSI/Ven/Prod
                parts = raw.split("\\")
                raw_model = parts[1] if len(parts) > 1 else raw
                tokens = [
                    tok
                    for tok in raw_model.replace("&", " ").replace("_", " ").split()
                    if tok.upper() not in {"DISK", "VEN", "PROD", "NVME"}
                ]
                model = " ".join(tokens).strip() or raw_model
                disks.append(
                    PhysicalDiskInfo(
                        device_id=str(idx),
                        friendly_name=model or f"Disco {idx}",
                        model=model or f"Disco {idx}",
                        media_type="NVMe SSD" if bus == "NVMe" else "Desconhecido",
                        bus_type=bus,
                        health_status="Indisponível",
                        operational_status="Desconhecido",
                        smart_available=False,
                        smart_notes="CIM/Storage API indisponível no ambiente atual; identificado via Registro.",
                    )
                )
    except OSError:
        pass
    return disks


def _query_physical_disks_powershell() -> list[dict[str, Any]]:
    """Consulta discos físicos, confiabilidade e previsão de falha SMART via PowerShell."""
    script = r"""
$ErrorActionPreference = 'SilentlyContinue'
$predictList = @()
try {
    $predictList = @(Get-CimInstance -Namespace root\wmi -ClassName MSStorageDriver_FailurePredictStatus |
        Select-Object InstanceName, PredictFailure, Reason)
} catch {}

$physList = @()
try {
    $physList = @(Get-PhysicalDisk | ForEach-Object {
        $rel = $null
        try { $rel = $_ | Get-StorageReliabilityCounter } catch {}
        [PSCustomObject]@{
            DeviceId = $_.DeviceId
            FriendlyName = $_.FriendlyName
            Model = $_.Model
            SerialNumber = $_.SerialNumber
            MediaType = [string]$_.MediaType
            BusType = [string]$_.BusType
            Size = $_.Size
            HealthStatus = [string]$_.HealthStatus
            OperationalStatus = [string]$_.OperationalStatus
            Temperature = if ($rel) { $rel.Temperature } else { $null }
            Wear = if ($rel) { $rel.Wear } else { $null }
            PowerOnHours = if ($rel) { $rel.PowerOnHours } else { $null }
            ReadErrorsTotal = if ($rel) { $rel.ReadErrorsTotal } else { $null }
            WriteErrorsTotal = if ($rel) { $rel.WriteErrorsTotal } else { $null }
        }
    })
} catch {}

if (-not $physList -or $physList.Count -eq 0) {
    try {
        $physList = @(Get-CimInstance Win32_DiskDrive | ForEach-Object {
            [PSCustomObject]@{
                DeviceId = $_.Index
                FriendlyName = $_.Caption
                Model = $_.Model
                SerialNumber = $_.SerialNumber
                MediaType = [string]$_.MediaType
                BusType = [string]$_.InterfaceType
                Size = $_.Size
                HealthStatus = [string]$_.Status
                OperationalStatus = [string]$_.Status
                Temperature = $null
                Wear = $null
                PowerOnHours = $null
                ReadErrorsTotal = $null
                WriteErrorsTotal = $null
            }
        })
    } catch {}
}

[PSCustomObject]@{
    Disks = @($physList)
    Predict = @($predictList)
} | ConvertTo-Json -Depth 4
"""
    data = run_powershell_json(script, timeout=10)
    if not isinstance(data, dict):
        return []
    disks = data.get("Disks") or []
    predicts = data.get("Predict") or []
    if isinstance(disks, dict):
        disks = [disks]
    if isinstance(predicts, dict):
        predicts = [predicts]

    # Tenta associar PredictFailure pelo nome/índice quando disponível
    for idx, d in enumerate(disks):
        if not isinstance(d, dict):
            continue
        model_tokens = [tok.lower() for tok in str(d.get("FriendlyName") or d.get("Model") or "").split() if len(tok) > 3]
        matched_predict = None
        for p in predicts:
            if not isinstance(p, dict):
                continue
            inst = str(p.get("InstanceName") or "").lower()
            if model_tokens and any(tok in inst for tok in model_tokens):
                matched_predict = p.get("PredictFailure")
                break
        if matched_predict is None and idx < len(predicts) and isinstance(predicts[idx], dict):
            matched_predict = predicts[idx].get("PredictFailure")
        d["PredictFailure"] = matched_predict

    return [d for d in disks if isinstance(d, dict)]


def _to_int_or_none(val: Any) -> int | None:
    if val is None or val == "":
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def _to_float_or_none(val: Any) -> float | None:
    if val is None or val == "":
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def collect_storage_info() -> StorageInfo:
    """Coleta partições lógicas, I/O e discos físicos com atributos SMART."""
    global _LAST_IO_SAMPLE
    storage = StorageInfo()

    # --- Partições lógicas (psutil) ---
    for part in psutil.disk_partitions(all=False):
        if "cdrom" in part.opts.lower() or not part.fstype:
            continue
        try:
            usage = psutil.disk_usage(part.mountpoint)
        except (OSError, PermissionError):
            continue

        p_info = PartitionInfo(
            device=part.device,
            mountpoint=part.mountpoint,
            fstype=part.fstype,
            opts=part.opts,
            total_bytes=int(usage.total),
            used_bytes=int(usage.used),
            free_bytes=int(usage.free),
            usage_percent=float(usage.percent),
        )
        storage.partitions.append(p_info)
        storage.total_space_bytes += p_info.total_bytes
        storage.total_used_bytes += p_info.used_bytes
        storage.total_free_bytes += p_info.free_bytes

    if storage.total_space_bytes > 0:
        storage.overall_usage_percent = round(
            (storage.total_used_bytes / storage.total_space_bytes) * 100.0, 1
        )

    # --- Taxas de leitura/escrita (psutil) ---
    try:
        io = psutil.disk_io_counters()
        if io:
            now = time.monotonic()
            storage.read_bytes_total = int(io.read_bytes)
            storage.write_bytes_total = int(io.write_bytes)
            if _LAST_IO_SAMPLE is not None:
                prev_ts, prev_r, prev_w = _LAST_IO_SAMPLE
                dt = max(0.1, now - prev_ts)
                storage.read_rate_mbps = round(max(0, io.read_bytes - prev_r) / (1024 * 1024) / dt, 2)
                storage.write_rate_mbps = round(max(0, io.write_bytes - prev_w) / (1024 * 1024) / dt, 2)
            _LAST_IO_SAMPLE = (now, int(io.read_bytes), int(io.write_bytes))
    except Exception:
        pass

    # --- Discos físicos e SMART ---
    raw_disks = _query_physical_disks_powershell()
    if raw_disks:
        for d in raw_disks:
            bus = _map_bus_type(d.get("BusType"))
            media = _map_media_type(d.get("MediaType"), bus)
            temp = _to_float_or_none(d.get("Temperature"))
            if temp is not None and (temp <= 0 or temp > 120):
                temp = None
            wear = _to_int_or_none(d.get("Wear"))
            poh = _to_int_or_none(d.get("PowerOnHours"))
            r_err = _to_int_or_none(d.get("ReadErrorsTotal"))
            w_err = _to_int_or_none(d.get("WriteErrorsTotal"))
            pred = d.get("PredictFailure") if isinstance(d.get("PredictFailure"), bool) else None
            health = _map_health_status(d.get("HealthStatus"))

            smart_available = any(x is not None for x in (temp, wear, poh, r_err, w_err, pred))
            if smart_available:
                notes_parts = []
                if pred is True:
                    notes_parts.append("Alerta SMART: falha prevista pelo controlador")
                elif pred is False:
                    notes_parts.append("Previsão de falha SMART: Negativa")
                if temp is not None:
                    notes_parts.append(f"Temp: {temp:.0f}°C")
                if wear is not None:
                    notes_parts.append(f"Desgaste: {wear}%")
                if poh is not None:
                    notes_parts.append(f"Horas ligado: {poh}h")
                smart_notes = " • ".join(notes_parts)
            else:
                smart_notes = (
                    "Status geral obtido; métricas SMART detalhadas (temperatura/desgaste) "
                    "não expostas pelo controlador ou requerem elevação."
                )

            storage.physical_disks.append(
                PhysicalDiskInfo(
                    device_id=str(d.get("DeviceId") or ""),
                    friendly_name=clean_str(d.get("FriendlyName") or d.get("Model"), "Disco físico"),
                    model=clean_str(d.get("Model") or d.get("FriendlyName"), "Desconhecido"),
                    serial_number=clean_str(d.get("SerialNumber"), "Indisponível"),
                    media_type=media,
                    bus_type=bus,
                    size_bytes=int(d.get("Size") or 0),
                    health_status=health,
                    operational_status=clean_str(d.get("OperationalStatus"), "Desconhecido"),
                    smart_available=smart_available,
                    predict_failure=pred,
                    temperature_c=temp,
                    wear_percent=wear,
                    power_on_hours=poh,
                    read_errors=r_err,
                    write_errors=w_err,
                    smart_notes=smart_notes,
                )
            )
    else:
        storage.physical_disks = _read_registry_disk_fallback()

    return storage
