"""Testes do motor de diagnóstico automatizado."""

from src.core.diagnostics import run_diagnostics
from src.models import (
    CPUInfo,
    HardwareInfo,
    NetworkAdapterInfo,
    NetworkInfo,
    PartitionInfo,
    PhysicalDiskInfo,
    PingResult,
    RAMInfo,
    StorageInfo,
    SystemInfo,
    SystemSnapshot,
)


def _healthy_snapshot() -> SystemSnapshot:
    return SystemSnapshot(
        system=SystemInfo(hostname="PC-TEST", os_name="Windows 11 Pro", uptime_seconds=3600, uptime_formatted="1h 0m"),
        hardware=HardwareInfo(
            cpu=CPUInfo(name="Core i7", physical_cores=8, logical_cores=16, usage_percent=22.0, temperature_c=48.0),
            ram=RAMInfo(total_bytes=16 * 1024**3, used_bytes=6 * 1024**3, available_bytes=10 * 1024**3, usage_percent=37.5),
        ),
        storage=StorageInfo(
            partitions=[PartitionInfo(mountpoint="C:\\", fstype="NTFS", total_bytes=500 * 1024**3, used_bytes=200 * 1024**3, free_bytes=300 * 1024**3, usage_percent=40.0)],
            physical_disks=[PhysicalDiskInfo(friendly_name="NVMe 500GB", health_status="Saudável", predict_failure=False, temperature_c=40.0, wear_percent=5)],
        ),
        network=NetworkInfo(
            adapters=[NetworkAdapterInfo(name="Ethernet", is_up=True, ipv4_addresses=["198.51.100.50"], gateways=["198.51.100.1"], dns_servers=["1.1.1.1"])],
            primary_ip="198.51.100.50",
            primary_gateway="198.51.100.1",
            primary_dns=["1.1.1.1"],
            internet_connected=True,
            dns_working=True,
            default_ping=PingResult(target="8.8.8.8", success=True, sent=2, received=2, lost=0, packet_loss_percent=0.0, avg_ms=14.0),
        ),
    )


def test_diagnostics_healthy_system():
    report = run_diagnostics(_healthy_snapshot())
    assert report.score == 100
    assert report.status_label == "Excelente"
    assert report.critical_count == 0
    assert report.warning_count == 0
    assert report.ok_count >= 5


def test_diagnostics_critical_issues():
    snap = _healthy_snapshot()
    snap.hardware.cpu.usage_percent = 96.0
    snap.hardware.ram.usage_percent = 93.0
    snap.storage.partitions[0].usage_percent = 95.0
    snap.storage.partitions[0].free_bytes = 5 * 1024**3
    snap.storage.physical_disks[0].predict_failure = True
    snap.storage.physical_disks[0].health_status = "Crítico"
    snap.network.adapters[0].is_up = False

    report = run_diagnostics(snap)
    assert report.score < 50
    assert report.status_label == "Crítico"
    assert report.critical_count >= 4
    assert report.findings[0].severity == "critical"


def test_diagnostics_warnings():
    snap = _healthy_snapshot()
    snap.system.uptime_seconds = 20 * 86400
    snap.network.default_ping = PingResult(
        target="8.8.8.8",
        success=True,
        sent=4,
        received=4,
        lost=0,
        packet_loss_percent=0.0,
        avg_ms=185.0,
    )
    report = run_diagnostics(snap)
    assert 75 <= report.score < 100
    assert report.warning_count == 2
