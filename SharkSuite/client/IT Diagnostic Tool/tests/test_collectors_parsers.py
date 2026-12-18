"""Testes para parsers de rede, storage e normalização de sistema."""

from src.collectors.network_collector import parse_ipconfig_output, parse_ping_output
from src.collectors.orchestrator import collect_full_snapshot
from src.collectors.storage_collector import _map_bus_type, _map_health_status, _map_media_type
from src.collectors.system_collector import _normalize_windows_name


def test_normalize_windows_name():
    assert _normalize_windows_name("Windows 10 Pro", "26300") == "Windows 11 Pro"
    assert _normalize_windows_name("Microsoft Windows 11 Home", "22631") == "Windows 11 Home"
    assert _normalize_windows_name("Windows 10 Pro", "19045") == "Windows 10 Pro"


def test_storage_mappers():
    assert _map_bus_type("17") == "NVMe"
    assert _map_media_type("4", "NVMe") == "NVMe SSD"
    assert _map_media_type("3", "SATA") == "HDD"
    assert _map_health_status("Healthy") == "Saudável"
    assert _map_health_status("2") == "Crítico"


def test_parse_ipconfig_ptbr():
    sample = """
Configuração de IP do Windows

   Nome do host. . . . . . . . . . . . . . . . : workstation-01

Adaptador Ethernet Ethernet 2:

   Sufixo DNS específico de conexão. . . . . . :
   Descrição . . . . . . . . . . . . . . . . . : Realtek PCIe GbE Family Controller
   Endereço Físico . . . . . . . . . . . . . . : 04-D9-C8-65-A4-1A
   DHCP Habilitado . . . . . . . . . . . . . . : Sim
   Endereço IPv4. . . . . . . .  . . . . . . . : 198.51.100.39(Preferencial)
   Máscara de Sub-rede . . . . . . . . . . . . : 255.255.255.0
   Gateway Padrão. . . . . . . . . . . . . . . : fe80::1%19
                                                 198.51.100.1
   Servidores DNS. . . . . . . . . . . . . . . : 1.1.1.1
                                                 8.8.8.8
"""
    parsed = parse_ipconfig_output(sample)
    assert "Ethernet 2" in parsed
    eth = parsed["Ethernet 2"]
    assert eth["description"] == "Realtek PCIe GbE Family Controller"
    assert eth["mac"] == "04:D9:C8:65:A4:1A"
    assert eth["dhcp"] is True
    assert eth["ipv4"] == ["198.51.100.39"]
    assert eth["masks"] == ["255.255.255.0"]
    assert "198.51.100.1" in eth["gateways"]
    assert eth["dns"] == ["1.1.1.1", "8.8.8.8"]


def test_parse_ping_ptbr_and_english():
    pt_output = """
Disparando 8.8.8.8 com 32 bytes de dados:
Resposta de 8.8.8.8: bytes=32 tempo=12ms TTL=118
Resposta de 8.8.8.8: bytes=32 tempo=14ms TTL=118

Estatísticas do Ping para 8.8.8.8:
    Pacotes: Enviados = 2, Recebidos = 2, Perdidos = 0 (0% de perda),
Aproximar um número redondo de vezes em milissegundos:
    Mínimo = 12ms, Máximo = 14ms, Média = 13ms
"""
    res_pt = parse_ping_output("8.8.8.8", pt_output, returncode=0)
    assert res_pt.success is True
    assert res_pt.sent == 2
    assert res_pt.received == 2
    assert res_pt.packet_loss_percent == 0.0
    assert res_pt.min_ms == 12.0
    assert res_pt.avg_ms == 13.0
    assert res_pt.max_ms == 14.0

    en_output = """
Pinging dns.google [8.8.8.8] with 32 bytes of data:
Ping statistics for 8.8.8.8:
    Packets: Sent = 4, Received = 3, Lost = 1 (25% loss),
Approximate round trip times in milli-seconds:
    Minimum = 10ms, Maximum = 22ms, Average = 15ms
"""
    res_en = parse_ping_output("dns.google", en_output, returncode=0)
    assert res_en.success is True
    assert res_en.resolved_ip == "8.8.8.8"
    assert res_en.packet_loss_percent == 25.0
    assert res_en.avg_ms == 15.0


def test_collect_full_snapshot_smoke():
    snap = collect_full_snapshot(include_public_ip=False, run_connectivity_probe=False)
    assert snap.system.hostname
    assert snap.hardware.cpu.logical_cores >= 1
    assert snap.hardware.ram.total_bytes > 0
    assert len(snap.storage.partitions) >= 1
    assert 0 <= snap.diagnostic.score <= 100
