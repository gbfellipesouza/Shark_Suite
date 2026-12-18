"""Coletor de Hardware: CPU, Memória RAM, Placa-mãe/BIOS e GPU."""

from __future__ import annotations

import platform
import shutil
from typing import Any

import psutil

from src.models import CPUInfo, GPUInfo, HardwareInfo, MemoryModuleInfo, MotherboardInfo, RAMInfo
from src.utils.formatters import (
    clean_str,
    decode_wmi_date,
    resolve_ram_manufacturer,
    smbios_memory_type_name,
)
from src.utils.subprocess_runner import run_powershell_json, run_subprocess

try:
    import winreg
except ImportError:  # pragma: no cover
    winreg = None  # type: ignore[assignment]


def _ensure_list(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    if isinstance(value, dict):
        return [value]
    return []


def _read_registry_hardware() -> dict[str, Any]:
    """Fallback direto via Registro do Windows para CPU, Placa-mãe, BIOS e GPU ativa."""
    result: dict[str, Any] = {"gpus": []}
    if winreg is None:
        return result

    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
        ) as key:
            for field in ("ProcessorNameString", "VendorIdentifier", "~MHz"):
                try:
                    val, _ = winreg.QueryValueEx(key, field)
                    result[f"cpu_{field}"] = val
                except OSError:
                    pass
    except OSError:
        pass

    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"HARDWARE\DESCRIPTION\System\BIOS",
        ) as key:
            for field in (
                "BaseBoardManufacturer",
                "BaseBoardProduct",
                "BaseBoardVersion",
                "BIOSVendor",
                "BIOSVersion",
                "BIOSReleaseDate",
            ):
                try:
                    val, _ = winreg.QueryValueEx(key, field)
                    result[field] = str(val)
                except OSError:
                    pass
    except OSError:
        pass

    # Mapeia placa(s) de vídeo ativa(s) em DEVICEMAP\VIDEO
    seen_names: set[str] = set()
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DEVICEMAP\VIDEO") as vid_map:
            idx = 0
            while True:
                try:
                    val_name, val_data, _ = winreg.EnumValue(vid_map, idx)
                    idx += 1
                except OSError:
                    break
                if not val_name.startswith(r"\Device\Video") or not isinstance(val_data, str):
                    continue
                if "basicdisplay" in val_data.lower():
                    continue
                marker = "\\Registry\\Machine\\"
                lower_data = val_data.lower()
                pos = lower_data.find(marker.lower())
                if pos == -1:
                    continue
                sub_path = val_data[pos + len(marker):]
                try:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, sub_path) as gpu_key:
                        name = ""
                        driver_ver = ""
                        provider = ""
                        vram = 0
                        try:
                            name = str(winreg.QueryValueEx(gpu_key, "DriverDesc")[0]).strip()
                        except OSError:
                            pass
                        if not name or name in seen_names:
                            continue
                        seen_names.add(name)
                        try:
                            driver_ver = str(winreg.QueryValueEx(gpu_key, "DriverVersion")[0]).strip()
                        except OSError:
                            pass
                        try:
                            provider = str(winreg.QueryValueEx(gpu_key, "ProviderName")[0]).strip()
                        except OSError:
                            pass
                        for vram_key in ("HardwareInformation.qwMemorySize", "HardwareInformation.MemorySize"):
                            try:
                                raw_vram, _ = winreg.QueryValueEx(gpu_key, vram_key)
                                if isinstance(raw_vram, int) and raw_vram > 0:
                                    vram = raw_vram
                                    break
                                if isinstance(raw_vram, bytes) and len(raw_vram) in (4, 8):
                                    vram = int.from_bytes(raw_vram, byteorder="little", signed=False)
                                    if vram > 0:
                                        break
                            except OSError:
                                pass
                        result["gpus"].append(
                            {
                                "Name": name,
                                "Vendor": provider,
                                "DriverVersion": driver_ver,
                                "VRAM": vram,
                            }
                        )
                except OSError:
                    continue
    except OSError:
        pass

    return result


def _read_registry_gpu_vram_map() -> dict[str, int]:
    """Lê qwMemorySize (64-bit) na classe Display para evitar o limite de 4GB do Win32_VideoController."""
    vram_map: dict[str, int] = {}
    if winreg is None:
        return vram_map
    class_path = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, class_path) as cls_key:
            idx = 0
            while True:
                try:
                    sub_name = winreg.EnumKey(cls_key, idx)
                    idx += 1
                except OSError:
                    break
                if not sub_name.isdigit():
                    continue
                try:
                    with winreg.OpenKey(cls_key, sub_name) as sk:
                        desc = str(winreg.QueryValueEx(sk, "DriverDesc")[0]).strip()
                        for vram_key in ("HardwareInformation.qwMemorySize", "HardwareInformation.MemorySize"):
                            try:
                                raw_val, _ = winreg.QueryValueEx(sk, vram_key)
                                parsed = 0
                                if isinstance(raw_val, int):
                                    parsed = raw_val
                                elif isinstance(raw_val, bytes) and len(raw_val) in (4, 8):
                                    parsed = int.from_bytes(raw_val, "little", signed=False)
                                if parsed > vram_map.get(desc.lower(), 0):
                                    vram_map[desc.lower()] = parsed
                                if parsed > 0:
                                    break
                            except OSError:
                                pass
                except OSError:
                    continue
    except OSError:
        pass
    return vram_map


def _query_hardware_wmi_library() -> dict[str, Any] | None:
    """Tenta coletar via biblioteca Python `wmi` (com CoInitialize seguro para threads)."""
    try:
        import pythoncom  # type: ignore
        import wmi  # type: ignore
    except ImportError:
        return None

    initialized = False
    try:
        pythoncom.CoInitialize()
        initialized = True
        conn = wmi.WMI()
        cpus = [
            {
                "Name": getattr(c, "Name", None),
                "Manufacturer": getattr(c, "Manufacturer", None),
                "NumberOfCores": getattr(c, "NumberOfCores", None),
                "NumberOfLogicalProcessors": getattr(c, "NumberOfLogicalProcessors", None),
                "MaxClockSpeed": getattr(c, "MaxClockSpeed", None),
                "CurrentClockSpeed": getattr(c, "CurrentClockSpeed", None),
            }
            for c in conn.Win32_Processor()
        ]
        mems = [
            {
                "DeviceLocator": getattr(m, "DeviceLocator", None),
                "BankLabel": getattr(m, "BankLabel", None),
                "Manufacturer": getattr(m, "Manufacturer", None),
                "Capacity": getattr(m, "Capacity", None),
                "ConfiguredClockSpeed": getattr(m, "ConfiguredClockSpeed", None),
                "Speed": getattr(m, "Speed", None),
                "SMBIOSMemoryType": getattr(m, "SMBIOSMemoryType", None),
                "PartNumber": getattr(m, "PartNumber", None),
                "SerialNumber": getattr(m, "SerialNumber", None),
            }
            for m in conn.Win32_PhysicalMemory()
        ]
        boards = [
            {
                "Manufacturer": getattr(b, "Manufacturer", None),
                "Product": getattr(b, "Product", None),
                "Version": getattr(b, "Version", None),
                "SerialNumber": getattr(b, "SerialNumber", None),
            }
            for b in conn.Win32_BaseBoard()
        ]
        bioses = [
            {
                "Manufacturer": getattr(bi, "Manufacturer", None),
                "SMBIOSBIOSVersion": getattr(bi, "SMBIOSBIOSVersion", None),
                "ReleaseDate": getattr(bi, "ReleaseDate", None),
            }
            for bi in conn.Win32_BIOS()
        ]
        gpus = [
            {
                "Name": getattr(g, "Name", None),
                "AdapterCompatibility": getattr(g, "AdapterCompatibility", None),
                "AdapterRAM": getattr(g, "AdapterRAM", None),
                "DriverVersion": getattr(g, "DriverVersion", None),
                "DriverDate": getattr(g, "DriverDate", None),
                "VideoProcessor": getattr(g, "VideoProcessor", None),
                "CurrentHorizontalResolution": getattr(g, "CurrentHorizontalResolution", None),
                "CurrentVerticalResolution": getattr(g, "CurrentVerticalResolution", None),
                "Status": getattr(g, "Status", None),
            }
            for g in conn.Win32_VideoController()
        ]
        return {
            "CPU": cpus,
            "Memory": mems,
            "BaseBoard": boards,
            "BIOS": bioses,
            "GPU": gpus,
        }
    except Exception:
        return None
    finally:
        if initialized:
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass


def _query_hardware_cim() -> dict[str, Any]:
    """Consulta PowerShell Get-CimInstance em lote para CPU, RAM física, placa-mãe, BIOS e GPU."""
    script = r"""
$ErrorActionPreference = 'SilentlyContinue'
$cpu = Get-CimInstance Win32_Processor | Select-Object Name, Manufacturer, NumberOfCores, NumberOfLogicalProcessors, MaxClockSpeed, CurrentClockSpeed
$mem = Get-CimInstance Win32_PhysicalMemory | Select-Object DeviceLocator, BankLabel, Manufacturer, Capacity, ConfiguredClockSpeed, Speed, SMBIOSMemoryType, PartNumber, SerialNumber
$board = Get-CimInstance Win32_BaseBoard | Select-Object Manufacturer, Product, Version, SerialNumber
$bios = Get-CimInstance Win32_BIOS | Select-Object Manufacturer, SMBIOSBIOSVersion, ReleaseDate
$gpu = Get-CimInstance Win32_VideoController | Select-Object Name, AdapterCompatibility, AdapterRAM, DriverVersion, DriverDate, VideoProcessor, CurrentHorizontalResolution, CurrentVerticalResolution, Status
$tempK = $null
try {
    $tz = Get-CimInstance -Namespace root\wmi -ClassName MSAcpi_ThermalZoneTemperature | Select-Object -First 1 CurrentTemperature
    if ($tz -and $tz.CurrentTemperature) { $tempK = $tz.CurrentTemperature }
} catch {}
[PSCustomObject]@{
    CPU = @($cpu)
    Memory = @($mem)
    BaseBoard = @($board)
    BIOS = @($bios)
    GPU = @($gpu)
    ThermalRaw = $tempK
} | ConvertTo-Json -Depth 4
"""
    data = run_powershell_json(script, timeout=10)
    return data if isinstance(data, dict) else {}


def _query_nvidia_smi() -> dict[str, dict[str, Any]]:
    """Consulta opcional via nvidia-smi para VRAM exata e temperatura de GPUs NVIDIA."""
    if not shutil.which("nvidia-smi"):
        return {}
    res = run_subprocess(
        [
            "nvidia-smi",
            "--query-gpu=name,memory.total,temperature.gpu,driver_version",
            "--format=csv,noheader,nounits",
        ],
        timeout=4,
    )
    if not res.ok or not res.stdout.strip():
        return {}
    gpus: dict[str, dict[str, Any]] = {}
    for line in res.stdout.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 4:
            name = parts[0]
            try:
                vram_bytes = int(float(parts[1])) * 1024 * 1024
            except ValueError:
                vram_bytes = 0
            try:
                temp_c: float | None = float(parts[2])
            except ValueError:
                temp_c = None
            gpus[name.lower()] = {
                "vram_bytes": vram_bytes,
                "temperature_c": temp_c,
                "driver_version": parts[3],
            }
    return gpus


def collect_hardware_info(sample_interval: float = 0.25) -> HardwareInfo:
    """Coleta CPU, RAM, Placa-mãe/BIOS e GPU combinando psutil, WMI/CIM e fallback Registro."""
    hw = HardwareInfo()
    reg = _read_registry_hardware()
    vram_reg_map = _read_registry_gpu_vram_map()

    # Prefere PowerShell CIM em lote (rápido e sem lock COM) ou biblioteca WMI
    cim = _query_hardware_cim()
    if not cim:
        wmi_data = _query_hardware_wmi_library()
        if wmi_data:
            cim = wmi_data
        else:
            hw.notes.append("WMI/CIM indisponível no ambiente atual; utilizando fallback via psutil e Registro.")

    # --- CPU ---
    cpu = CPUInfo()
    cpu.physical_cores = psutil.cpu_count(logical=False) or 0
    cpu.logical_cores = psutil.cpu_count(logical=True) or 0

    try:
        freq = psutil.cpu_freq()
        if freq:
            cpu.current_freq_mhz = float(freq.current or 0.0)
            cpu.max_freq_mhz = float(freq.max or 0.0)
    except Exception:
        pass

    # Medição geral e por núcleo
    cpu.usage_percent = float(psutil.cpu_percent(interval=sample_interval))
    cpu.per_core_percent = [float(x) for x in psutil.cpu_percent(interval=None, percpu=True)]

    try:
        pids = psutil.pids()
        cpu.process_count = len(pids)
    except Exception:
        cpu.process_count = 0

    cpu_list = _ensure_list(cim.get("CPU"))
    if cpu_list:
        c0 = cpu_list[0]
        cpu.name = clean_str(c0.get("Name"), clean_str(reg.get("cpu_ProcessorNameString"), platform.processor()))
        cpu.manufacturer = clean_str(c0.get("Manufacturer"), clean_str(reg.get("cpu_VendorIdentifier"), "Desconhecido"))
        cpu.physical_cores = int(c0.get("NumberOfCores") or cpu.physical_cores)
        cpu.logical_cores = int(c0.get("NumberOfLogicalProcessors") or cpu.logical_cores)
        if c0.get("MaxClockSpeed") and cpu.max_freq_mhz <= 0:
            cpu.max_freq_mhz = float(c0["MaxClockSpeed"])
        if c0.get("CurrentClockSpeed") and cpu.current_freq_mhz <= 0:
            cpu.current_freq_mhz = float(c0["CurrentClockSpeed"])
    else:
        cpu.name = clean_str(reg.get("cpu_ProcessorNameString"), platform.processor() or "CPU não identificada")
        cpu.manufacturer = clean_str(reg.get("cpu_VendorIdentifier"), "Desconhecido")
        if cpu.max_freq_mhz <= 0 and reg.get("cpu_~MHz"):
            try:
                cpu.max_freq_mhz = float(reg["cpu_~MHz"])
            except (TypeError, ValueError):
                pass

    thermal_raw = cim.get("ThermalRaw")
    if isinstance(thermal_raw, (int, float)) and thermal_raw > 2000:
        # MSAcpi_ThermalZoneTemperature está em décimos de Kelvin
        celsius = (float(thermal_raw) / 10.0) - 273.15
        if 5.0 <= celsius <= 125.0:
            cpu.temperature_c = round(celsius, 1)

    hw.cpu = cpu

    # --- RAM ---
    vm = psutil.virtual_memory()
    swap_total = 0
    swap_used = 0
    swap_pct = 0.0
    try:
        sm = psutil.swap_memory()
        swap_total = int(sm.total)
        swap_used = int(sm.used)
        swap_pct = float(sm.percent)
    except Exception:
        pass
    ram = RAMInfo(
        total_bytes=int(vm.total),
        available_bytes=int(vm.available),
        used_bytes=int(vm.used),
        usage_percent=float(vm.percent),
        swap_total_bytes=swap_total,
        swap_used_bytes=swap_used,
        swap_percent=swap_pct,
    )
    for idx, mod in enumerate(_ensure_list(cim.get("Memory")), start=1):
        try:
            cap = int(mod.get("Capacity") or 0)
        except (TypeError, ValueError):
            cap = 0
        try:
            spd = int(mod.get("ConfiguredClockSpeed") or mod.get("Speed") or 0)
        except (TypeError, ValueError):
            spd = 0
        try:
            smbios_code = int(mod.get("SMBIOSMemoryType")) if mod.get("SMBIOSMemoryType") is not None else None
        except (TypeError, ValueError):
            smbios_code = None

        part_num = clean_str(mod.get("PartNumber"), "")
        raw_mfr = mod.get("Manufacturer")
        brand = resolve_ram_manufacturer(str(raw_mfr) if raw_mfr is not None else None, part_num)

        ram.modules.append(
            MemoryModuleInfo(
                slot=clean_str(mod.get("DeviceLocator") or mod.get("BankLabel"), f"Slot {idx}"),
                manufacturer=brand,
                capacity_bytes=cap,
                speed_mhz=spd,
                memory_type=smbios_memory_type_name(smbios_code),
                part_number=part_num,
                serial_number=clean_str(mod.get("SerialNumber"), ""),
            )
        )
    hw.ram = ram

    # --- Placa-mãe & BIOS ---
    mb = MotherboardInfo()
    boards = _ensure_list(cim.get("BaseBoard"))
    if boards:
        b0 = boards[0]
        mb.manufacturer = clean_str(b0.get("Manufacturer"), clean_str(reg.get("BaseBoardManufacturer"), "Indisponível"))
        mb.product = clean_str(b0.get("Product"), clean_str(reg.get("BaseBoardProduct"), "Indisponível"))
        mb.version = clean_str(b0.get("Version"), clean_str(reg.get("BaseBoardVersion"), ""))
        mb.serial_number = clean_str(b0.get("SerialNumber"), "Indisponível")
    else:
        mb.manufacturer = clean_str(reg.get("BaseBoardManufacturer"), "Indisponível")
        mb.product = clean_str(reg.get("BaseBoardProduct"), "Indisponível")
        mb.version = clean_str(reg.get("BaseBoardVersion"), "")

    bioses = _ensure_list(cim.get("BIOS"))
    if bioses:
        bi0 = bioses[0]
        mb.bios_vendor = clean_str(bi0.get("Manufacturer"), clean_str(reg.get("BIOSVendor"), "Indisponível"))
        mb.bios_version = clean_str(bi0.get("SMBIOSBIOSVersion"), clean_str(reg.get("BIOSVersion"), "Indisponível"))
        mb.bios_date = decode_wmi_date(str(bi0.get("ReleaseDate") or "")) or clean_str(reg.get("BIOSReleaseDate"), "")
    else:
        mb.bios_vendor = clean_str(reg.get("BIOSVendor"), "Indisponível")
        mb.bios_version = clean_str(reg.get("BIOSVersion"), "Indisponível")
        mb.bios_date = clean_str(reg.get("BIOSReleaseDate"), "")

    hw.motherboard = mb

    # --- GPU ---
    nvidia_map = _query_nvidia_smi()
    gpu_entries = _ensure_list(cim.get("GPU"))
    if gpu_entries:
        for g in gpu_entries:
            g_name = clean_str(g.get("Name"), "Adaptador gráfico")
            vram = int(g.get("AdapterRAM") or 0) if str(g.get("AdapterRAM") or "").isdigit() else 0
            # Usa qwMemorySize do Registro para corrigir limite de 4GB do AdapterRAM
            reg_vram = vram_reg_map.get(g_name.lower(), 0)
            if reg_vram > vram:
                vram = reg_vram

            temp_c: float | None = None
            nv_info = nvidia_map.get(g_name.lower())
            if nv_info:
                if nv_info["vram_bytes"] > vram:
                    vram = nv_info["vram_bytes"]
                temp_c = nv_info["temperature_c"]

            h_res = g.get("CurrentHorizontalResolution")
            v_res = g.get("CurrentVerticalResolution")
            resolution = f"{h_res}x{v_res}" if h_res and v_res else ""

            hw.gpus.append(
                GPUInfo(
                    name=g_name,
                    vendor=clean_str(g.get("AdapterCompatibility"), "Desconhecido"),
                    vram_bytes=vram,
                    driver_version=clean_str(g.get("DriverVersion"), "Indisponível"),
                    driver_date=decode_wmi_date(str(g.get("DriverDate") or "")),
                    video_processor=clean_str(g.get("VideoProcessor"), ""),
                    resolution=resolution,
                    status=clean_str(g.get("Status"), "OK"),
                    temperature_c=temp_c,
                )
            )
    else:
        for rg in reg.get("gpus", []):
            g_name = clean_str(rg.get("Name"), "Adaptador gráfico")
            vram = int(rg.get("VRAM") or 0)
            temp_c = None
            nv_info = nvidia_map.get(g_name.lower())
            if nv_info:
                if nv_info["vram_bytes"] > vram:
                    vram = nv_info["vram_bytes"]
                temp_c = nv_info["temperature_c"]
            hw.gpus.append(
                GPUInfo(
                    name=g_name,
                    vendor=clean_str(rg.get("Vendor"), "Desconhecido"),
                    vram_bytes=vram,
                    driver_version=clean_str(rg.get("DriverVersion"), "Indisponível"),
                    status="OK",
                    temperature_c=temp_c,
                )
            )

    return hw
