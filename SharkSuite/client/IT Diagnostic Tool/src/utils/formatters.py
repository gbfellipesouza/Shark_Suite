"""Funções utilitárias de formatação de métricas e strings."""

from __future__ import annotations

from typing import Any


def format_bytes(num_bytes: int | float | None, precision: int = 1) -> str:
    """Converte bytes para unidade legível (B, KB, MB, GB, TB)."""
    if num_bytes is None or num_bytes < 0:
        return "Indisponível"
    value = float(num_bytes)
    units = ("B", "KB", "MB", "GB", "TB", "PB")
    for unit in units:
        if value < 1024.0 or unit == units[-1]:
            if unit == "B":
                return f"{int(value)} {unit}"
            return f"{value:.{precision}f} {unit}"
        value /= 1024.0
    return f"{value:.{precision}f} PB"


def format_uptime(seconds: float | int | None) -> str:
    """Formata segundos de atividade em formato compacto (ex: '2d 5h 18m')."""
    if seconds is None or seconds < 0:
        return "Indisponível"
    total = int(seconds)
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)

    parts: list[str] = []
    if days > 0:
        parts.append(f"{days}d")
    if hours > 0 or days > 0:
        parts.append(f"{hours}h")
    parts.append(f"{minutes}m")
    if days == 0 and hours == 0 and minutes == 0:
        parts.append(f"{secs}s")
    return " ".join(parts)


def format_frequency(mhz: float | int | None) -> str:
    """Formata frequência em MHz ou GHz."""
    if not mhz or mhz <= 0:
        return "Indisponível"
    if mhz >= 1000:
        return f"{mhz / 1000:.2f} GHz"
    return f"{int(round(mhz))} MHz"


def format_speed_mbps(mbps: int | float | None) -> str:
    """Formata velocidade de link de rede."""
    if not mbps or mbps <= 0:
        return "Indisponível"
    if mbps >= 1000:
        gbps = mbps / 1000
        return f"{gbps:.1f} Gbps" if gbps % 1 else f"{int(gbps)} Gbps"
    return f"{int(round(mbps))} Mbps"


def clean_str(value: Any, fallback: str = "Indisponível") -> str:
    """Normaliza strings vazias ou nulas vindas do WMI/PowerShell."""
    if value is None:
        return fallback
    text = str(value).strip()
    if not text or text.lower() in {"none", "null", "to be filled by o.e.m.", "default string", "system serial number"}:
        return fallback
    return text


def decode_wmi_date(raw_date: str | None) -> str:
    """Converte data WMI (YYYYMMDD...) ou ISO para DD/MM/AAAA."""
    if not raw_date:
        return ""
    text = str(raw_date).strip()
    # Ex: 20240315000000.000000+000
    digits = "".join(ch for ch in text[:8] if ch.isdigit())
    if len(digits) == 8:
        year, month, day = digits[0:4], digits[4:6], digits[6:8]
        return f"{day}/{month}/{year}"
    return text


def smbios_memory_type_name(code: int | None) -> str:
    """Mapeia código SMBIOSMemoryType para padrão DDR legível."""
    mapping = {
        20: "DDR",
        21: "DDR2",
        24: "DDR3",
        26: "DDR4",
        30: "LPDDR4",
        34: "DDR5",
        35: "LPDDR5",
    }
    if code is None:
        return "RAM"
    return mapping.get(int(code), "RAM")


def resolve_ram_manufacturer(raw_manufacturer: str | None, part_number: str | None = None) -> str:
    """Normaliza fabricante de RAM, decodificando códigos JEDEC ou prefixos de Part Number."""
    raw = (raw_manufacturer or "").strip()
    part = (part_number or "").strip().upper()

    jedec_map = {
        "0198": "Kingston",
        "029E": "Corsair",
        "04CB": "ADATA",
        "04EF": "Team Group",
        "014F": "Transcend",
        "06C1": "ASint",
        "075D": "Apacer",
        "02FE": "Elpida",
        "017A": "Apacer",
        "802C": "Micron",
        "80AD": "SK Hynix",
        "80CE": "Samsung",
        "859B": "Crucial",
        "8551": "Qimonda",
        "830B": "Nanya",
        "04CD": "G.Skill",
        "8634": "Smart Modular",
        "0094": "Smart Modular",
    }

    norm_hex = raw.upper().removeprefix("0X")
    if norm_hex in jedec_map:
        return jedec_map[norm_hex]

    generic_values = {
        "",
        "unknown",
        "undefined",
        "desconhecido",
        "indisponível",
        "0000",
        "ffff",
        "none",
        "null",
        "not specified",
        "to be filled by o.e.m.",
    }
    if raw.lower() not in generic_values and not (len(norm_hex) == 4 and all(c in "0123456789ABCDEF" for c in norm_hex)):
        return raw

    part_prefixes = (
        (("KF", "KVR", "HX", "KHX", "KCP", "CBD"), "Kingston"),
        (("CMK", "CMW", "CMT", "CMV", "CMH", "CMSX"), "Corsair"),
        (("CT", "BL", "BLS", "BLE"), "Crucial"),
        (("M378", "M471", "M393"), "Samsung"),
        (("HMA", "HMT", "HMC", "HMAA"), "SK Hynix"),
        (("MT40", "MT8", "MT16", "MTA"), "Micron"),
        (("AX4", "AX5", "AD4", "AD5", "AO"), "ADATA"),
        (("F3-", "F4-", "F5-"), "G.Skill"),
        (("TED", "TLZ", "TPD", "TF"), "Team Group"),
        (("SF464", "SF264", "SG564"), "Smart Modular"),
    )
    for prefixes, brand in part_prefixes:
        if any(part.startswith(p) for p in prefixes):
            return brand

    return "Desconhecido"
