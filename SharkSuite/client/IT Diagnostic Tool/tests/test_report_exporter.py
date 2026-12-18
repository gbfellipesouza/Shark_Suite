"""Testes dos exportadores de relatório (TXT, CSV e HTML)."""

from pathlib import Path

from src.core.diagnostics import run_diagnostics
from src.core.report_exporter import export_csv, export_html, export_reports, export_txt
from src.models import (
    CPUInfo,
    GPUInfo,
    HardwareInfo,
    NetworkAdapterInfo,
    NetworkInfo,
    PartitionInfo,
    PhysicalDiskInfo,
    RAMInfo,
    StorageInfo,
    SystemInfo,
    SystemSnapshot,
)


def _sample_snapshot() -> SystemSnapshot:
    snap = SystemSnapshot(
        system=SystemInfo(hostname="<PC-ADMIN>", os_name="Windows 11 Pro", os_version="24H2", os_build="26100"),
        hardware=HardwareInfo(
            cpu=CPUInfo(name="Intel Core i7-12700", physical_cores=12, logical_cores=20, usage_percent=35.0),
            ram=RAMInfo(total_bytes=16 * 1024**3, used_bytes=8 * 1024**3, available_bytes=8 * 1024**3, usage_percent=50.0),
            gpus=[GPUInfo(name="NVIDIA RTX 3060", vram_bytes=12 * 1024**3, driver_version="560.70")],
        ),
        storage=StorageInfo(
            partitions=[PartitionInfo(mountpoint="C:\\", fstype="NTFS", total_bytes=500 * 1024**3, used_bytes=250 * 1024**3, free_bytes=250 * 1024**3, usage_percent=50.0)],
            physical_disks=[PhysicalDiskInfo(friendly_name="Samsung SSD 980", media_type="NVMe SSD", bus_type="NVMe", size_bytes=500 * 1024**3, health_status="Saudável")],
        ),
        network=NetworkInfo(
            adapters=[NetworkAdapterInfo(name="Ethernet", is_up=True, ipv4_addresses=["198.51.100.10"], gateways=["198.51.100.1"], dns_servers=["1.1.1.1"])],
            primary_ip="198.51.100.10",
            primary_gateway="198.51.100.1",
            primary_dns=["1.1.1.1"],
            internet_connected=True,
        ),
    )
    snap.diagnostic = run_diagnostics(snap)
    return snap


def test_export_txt_csv_html(tmp_path: Path):
    snap = _sample_snapshot()
    created = export_reports(snap, tmp_path, ["txt", "csv", "html"], base_name="relatorio_teste")
    assert len(created) == 3

    txt_content = (tmp_path / "relatorio_teste.txt").read_text(encoding="utf-8")
    assert "IT DIAGNOSTIC TOOL" in txt_content
    assert "Intel Core i7-12700" in txt_content
    assert "Samsung SSD 980" in txt_content

    csv_bytes = (tmp_path / "relatorio_teste.csv").read_bytes()
    assert csv_bytes.startswith(b"\xef\xbb\xbf")  # UTF-8 BOM para Excel
    csv_text = csv_bytes.decode("utf-8-sig")
    assert "Categoria;Item;Valor;Detalhes;Status" in csv_text
    assert "NVIDIA RTX 3060" in csv_text

    html_content = (tmp_path / "relatorio_teste.html").read_text(encoding="utf-8")
    assert "<!DOCTYPE html>" in html_content
    # Garante escape HTML de caracteres especiais no hostname
    assert "&lt;PC-ADMIN&gt;" in html_content
    assert "<PC-ADMIN>" not in html_content
