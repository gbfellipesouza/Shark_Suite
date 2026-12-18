"""Testes para utilitários de formatação."""

from src.utils.formatters import (
    clean_str,
    decode_wmi_date,
    format_bytes,
    format_frequency,
    format_speed_mbps,
    format_uptime,
    resolve_ram_manufacturer,
    smbios_memory_type_name,
)


def test_format_bytes():
    assert format_bytes(512) == "512 B"
    assert format_bytes(1024) == "1.0 KB"
    assert format_bytes(16 * 1024**3) == "16.0 GB"
    assert format_bytes(None) == "Indisponível"


def test_format_uptime():
    assert format_uptime(45) == "0m 45s"
    assert format_uptime(3660) == "1h 1m"
    assert format_uptime(2 * 86400 + 3 * 3600 + 15 * 60) == "2d 3h 15m"
    assert format_uptime(-1) == "Indisponível"


def test_format_frequency_and_speed():
    assert format_frequency(2400) == "2.40 GHz"
    assert format_frequency(800) == "800 MHz"
    assert format_speed_mbps(1000) == "1 Gbps"
    assert format_speed_mbps(2500) == "2.5 Gbps"
    assert format_speed_mbps(100) == "100 Mbps"


def test_clean_and_wmi_helpers():
    assert clean_str("  To Be Filled By O.E.M. ") == "Indisponível"
    assert clean_str("LENOVO") == "LENOVO"
    assert decode_wmi_date("20250412000000.000000+000") == "12/04/2025"
    assert smbios_memory_type_name(26) == "DDR4"
    assert smbios_memory_type_name(34) == "DDR5"


def test_resolve_ram_manufacturer():
    assert resolve_ram_manufacturer("Smart Modular", "SF4641G8CK8I8HLSBG") == "Smart Modular"
    assert resolve_ram_manufacturer("0198", "KF432C16BB/8") == "Kingston"
    assert resolve_ram_manufacturer("80AD", "") == "SK Hynix"
    assert resolve_ram_manufacturer("Unknown", "CMK16GX4M2B3200C16") == "Corsair"
    assert resolve_ram_manufacturer("0000", "SF4641G8CK8I8HLSBG") == "Smart Modular"

