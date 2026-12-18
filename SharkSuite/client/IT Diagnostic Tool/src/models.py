"""Modelos de dados tipados para o IT Diagnostic Tool."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal


Severity = Literal["ok", "warning", "critical"]


@dataclass
class SecurityStatus:
    """Indicadores básicos de segurança do Windows quando disponíveis."""

    defender_enabled: bool | None = None
    secure_boot: bool | None = None
    tpm_present: bool | None = None
    bitlocker_protected: bool | None = None


@dataclass
class SystemInfo:
    """Informações do sistema operacional, máquina e tempo de atividade."""

    hostname: str = "Desconhecido"
    username: str = "Desconhecido"
    os_name: str = "Windows"
    os_edition: str = ""
    os_version: str = ""
    os_build: str = ""
    architecture: str = ""
    boot_time: str = ""
    uptime_seconds: float = 0.0
    uptime_formatted: str = "0m"
    manufacturer: str = "Indisponível"
    model: str = "Indisponível"
    serial_number: str = "Indisponível"
    security: SecurityStatus = field(default_factory=SecurityStatus)


@dataclass
class CPUInfo:
    """Métricas e especificações do processador."""

    name: str = "Processador não identificado"
    manufacturer: str = "Desconhecido"
    physical_cores: int = 0
    logical_cores: int = 0
    current_freq_mhz: float = 0.0
    max_freq_mhz: float = 0.0
    usage_percent: float = 0.0
    per_core_percent: list[float] = field(default_factory=list)
    temperature_c: float | None = None
    process_count: int = 0
    thread_count: int = 0


@dataclass
class MemoryModuleInfo:
    """Representa um pente físico de memória RAM."""

    slot: str = "Slot"
    manufacturer: str = "Desconhecido"
    capacity_bytes: int = 0
    speed_mhz: int = 0
    memory_type: str = "RAM"
    part_number: str = ""
    serial_number: str = ""


@dataclass
class RAMInfo:
    """Uso e composição da memória RAM e swap."""

    total_bytes: int = 0
    available_bytes: int = 0
    used_bytes: int = 0
    usage_percent: float = 0.0
    swap_total_bytes: int = 0
    swap_used_bytes: int = 0
    swap_percent: float = 0.0
    modules: list[MemoryModuleInfo] = field(default_factory=list)


@dataclass
class MotherboardInfo:
    """Informações da placa-mãe e firmware BIOS/UEFI."""

    manufacturer: str = "Indisponível"
    product: str = "Indisponível"
    version: str = ""
    serial_number: str = "Indisponível"
    bios_vendor: str = "Indisponível"
    bios_version: str = "Indisponível"
    bios_date: str = ""


@dataclass
class GPUInfo:
    """Especificações de adaptador gráfico / placa de vídeo."""

    name: str = "Adaptador gráfico não identificado"
    vendor: str = "Desconhecido"
    vram_bytes: int = 0
    driver_version: str = "Indisponível"
    driver_date: str = ""
    video_processor: str = ""
    resolution: str = ""
    status: str = "OK"
    temperature_c: float | None = None


@dataclass
class HardwareInfo:
    """Agrupamento completo do módulo de Hardware."""

    cpu: CPUInfo = field(default_factory=CPUInfo)
    ram: RAMInfo = field(default_factory=RAMInfo)
    motherboard: MotherboardInfo = field(default_factory=MotherboardInfo)
    gpus: list[GPUInfo] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass
class PhysicalDiskInfo:
    """Disco físico e atributos SMART quando disponíveis."""

    device_id: str = ""
    friendly_name: str = "Disco físico"
    model: str = "Desconhecido"
    serial_number: str = "Indisponível"
    media_type: str = "Desconhecido"
    bus_type: str = "Desconhecido"
    size_bytes: int = 0
    health_status: str = "Desconhecido"
    operational_status: str = "Desconhecido"
    smart_available: bool = False
    predict_failure: bool | None = None
    temperature_c: float | None = None
    wear_percent: int | None = None
    power_on_hours: int | None = None
    read_errors: int | None = None
    write_errors: int | None = None
    smart_notes: str = "Dados SMART detalhados indisponíveis para este controlador."


@dataclass
class PartitionInfo:
    """Volume lógico ou partição montada."""

    device: str = ""
    mountpoint: str = ""
    fstype: str = ""
    opts: str = ""
    total_bytes: int = 0
    used_bytes: int = 0
    free_bytes: int = 0
    usage_percent: float = 0.0


@dataclass
class StorageInfo:
    """Agrupamento completo do módulo de Armazenamento."""

    physical_disks: list[PhysicalDiskInfo] = field(default_factory=list)
    partitions: list[PartitionInfo] = field(default_factory=list)
    read_bytes_total: int = 0
    write_bytes_total: int = 0
    read_rate_mbps: float = 0.0
    write_rate_mbps: float = 0.0
    total_space_bytes: int = 0
    total_used_bytes: int = 0
    total_free_bytes: int = 0
    overall_usage_percent: float = 0.0


@dataclass
class NetworkAdapterInfo:
    """Interface de rede e suas configurações IP."""

    name: str = ""
    description: str = ""
    mac_address: str = ""
    is_up: bool = False
    speed_mbps: int = 0
    ipv4_addresses: list[str] = field(default_factory=list)
    ipv4_masks: list[str] = field(default_factory=list)
    ipv6_addresses: list[str] = field(default_factory=list)
    gateways: list[str] = field(default_factory=list)
    dns_servers: list[str] = field(default_factory=list)
    dhcp_enabled: bool | None = None
    mtu: int = 0


@dataclass
class PingResult:
    """Resultado de um teste de ping ICMP."""

    target: str = ""
    resolved_ip: str = ""
    success: bool = False
    sent: int = 0
    received: int = 0
    lost: int = 0
    packet_loss_percent: float = 100.0
    min_ms: float | None = None
    avg_ms: float | None = None
    max_ms: float | None = None
    raw_output: str = ""
    error_message: str = ""


@dataclass
class NetworkInfo:
    """Agrupamento completo do módulo de Rede."""

    adapters: list[NetworkAdapterInfo] = field(default_factory=list)
    primary_adapter_name: str = "Nenhum"
    primary_ip: str = "Indisponível"
    primary_gateway: str = "Indisponível"
    primary_dns: list[str] = field(default_factory=list)
    public_ip: str = "Não verificado"
    internet_connected: bool = False
    dns_working: bool = False
    default_ping: PingResult | None = None
    bytes_sent: int = 0
    bytes_recv: int = 0


@dataclass
class DiagnosticFinding:
    """Item individual produzido pelo motor de diagnóstico."""

    id: str
    category: str
    title: str
    severity: Severity
    metric_value: str
    description: str
    recommendation: str

    @property
    def status_label(self) -> str:
        return {
            "ok": "OK",
            "warning": "Atenção",
            "critical": "Crítico",
        }.get(self.severity, "OK")


@dataclass
class DiagnosticReport:
    """Resultado consolidado do diagnóstico da máquina."""

    score: int = 100
    status_label: str = "Excelente"
    critical_count: int = 0
    warning_count: int = 0
    ok_count: int = 0
    findings: list[DiagnosticFinding] = field(default_factory=list)
    generated_at: str = field(default_factory=lambda: datetime.now().strftime("%d/%m/%Y %H:%M:%S"))


@dataclass
class SystemSnapshot:
    """Fotografia completa de todos os módulos do sistema."""

    collected_at: str = field(default_factory=lambda: datetime.now().strftime("%d/%m/%Y %H:%M:%S"))
    collection_duration_ms: int = 0
    system: SystemInfo = field(default_factory=SystemInfo)
    hardware: HardwareInfo = field(default_factory=HardwareInfo)
    storage: StorageInfo = field(default_factory=StorageInfo)
    network: NetworkInfo = field(default_factory=NetworkInfo)
    diagnostic: DiagnosticReport = field(default_factory=DiagnosticReport)
