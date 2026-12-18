"""Coletor de Rede: adaptadores, IP, gateway, DNS, ping e conectividade."""

from __future__ import annotations

import ipaddress
import re
import socket
import urllib.request
from typing import Any

import psutil

from src.models import NetworkAdapterInfo, NetworkInfo, PingResult
from src.utils.formatters import clean_str
from src.utils.subprocess_runner import run_powershell_json, run_subprocess


def _is_valid_ipv4(value: str) -> bool:
    try:
        ip = ipaddress.IPv4Address(value.strip())
        return not ip.is_unspecified
    except ipaddress.AddressValueError:
        return False


def parse_ipconfig_output(text: str) -> dict[str, dict[str, Any]]:
    """Faz parsing bilíngue (PT-BR e EN-US) da saída do comando `ipconfig /all`."""
    adapters: dict[str, dict[str, Any]] = {}
    current_name: str | None = None
    last_field: str | None = None

    pt_prefixes = (
        "adaptador de rede sem fio ",
        "adaptador ethernet ",
        "adaptador de túnel ",
        "adaptador de tunel ",
        "adaptador desconhecido ",
        "adaptador ppp ",
    )
    en_header_re = re.compile(r"^[^\s].*?adapter\s+(.+):$", re.IGNORECASE)

    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        stripped = line.strip()
        if not stripped:
            last_field = None
            continue

        # Novo bloco de adaptador (não começa com espaço)
        if not raw_line.startswith((" ", "\t")):
            low_stripped = stripped.lower()
            matched_name: str | None = None
            if stripped.endswith(":"):
                for prefix in pt_prefixes:
                    if low_stripped.startswith(prefix):
                        matched_name = stripped[len(prefix):-1].strip()
                        break
                if matched_name is None:
                    m_en = en_header_re.match(stripped)
                    if m_en:
                        matched_name = m_en.group(1).strip()
                    elif low_stripped.startswith("adaptador "):
                        matched_name = stripped.split(" ", 2)[-1][:-1].strip()
            current_name = matched_name
            if current_name and current_name not in adapters:
                adapters[current_name] = {
                    "description": "",
                    "mac": "",
                    "ipv4": [],
                    "masks": [],
                    "gateways": [],
                    "dns": [],
                    "dhcp": None,
                }
            last_field = None
            continue

        if current_name is None:
            continue

        entry = adapters[current_name]

        if ":" in stripped:
            key_part, val_part = stripped.split(":", 1)
            key_norm = key_part.replace(".", "").strip().lower()
            val = val_part.strip()
            # Remove sufixos como "(Preferencial)" ou "(Preferred)"
            val_clean = re.sub(r"\s*\([^)]*\)\s*$", "", val).strip()

            if "descri" in key_norm:
                entry["description"] = val
                last_field = "description"
            elif ("endere" in key_norm and "f" in key_norm) or "physical address" in key_norm:
                entry["mac"] = val_clean.replace("-", ":")
                last_field = "mac"
            elif "dhcp habilitado" in key_norm or "dhcp enabled" in key_norm:
                entry["dhcp"] = val_clean.lower() in {"sim", "yes", "true"}
                last_field = "dhcp"
            elif "ipv4" in key_norm:
                if _is_valid_ipv4(val_clean):
                    entry["ipv4"].append(val_clean)
                last_field = "ipv4"
            elif "sub-rede" in key_norm or "subnet mask" in key_norm:
                if _is_valid_ipv4(val_clean):
                    entry["masks"].append(val_clean)
                last_field = "masks"
            elif "gateway" in key_norm:
                if val_clean:
                    entry["gateways"].append(val_clean)
                last_field = "gateways"
            elif "servidores dns" in key_norm or "servidor dns" in key_norm or "dns servers" in key_norm:
                if val_clean:
                    entry["dns"].append(val_clean)
                last_field = "dns"
            else:
                last_field = None
        else:
            # Linha de continuação (ex: segundo gateway ou segundo servidor DNS)
            val_clean = re.sub(r"\s*\([^)]*\)\s*$", "", stripped).strip()
            if last_field in ("gateways", "dns") and val_clean:
                entry[last_field].append(val_clean)

    return adapters


def parse_ping_output(target: str, output: str, returncode: int = 0) -> PingResult:
    """Interpreta saída do `ping.exe` do Windows em Português ou Inglês."""
    res = PingResult(target=target, raw_output=output.strip())
    if not output.strip():
        res.error_message = "Sem saída do comando ping."
        return res

    ip_match = re.search(r"\[([0-9a-fA-F:\.]+)\]", output)
    if ip_match:
        res.resolved_ip = ip_match.group(1)
    elif _is_valid_ipv4(target):
        res.resolved_ip = target

    # Estatísticas de pacotes (PT: Enviados = 4, Recebidos = 4, Perdidos = 0 / EN: Sent = 4, Received = 4, Lost = 0)
    pkt_match = re.search(
        r"(?:Enviados|Sent)\s*=\s*(\d+)\s*,\s*(?:Recebidos|Received)\s*=\s*(\d+)\s*,\s*(?:Perdidos|Lost)\s*=\s*(\d+)",
        output,
        re.IGNORECASE,
    )
    if pkt_match:
        res.sent = int(pkt_match.group(1))
        res.received = int(pkt_match.group(2))
        res.lost = int(pkt_match.group(3))
        if res.sent > 0:
            res.packet_loss_percent = round((res.lost / res.sent) * 100.0, 1)

    # Latências (PT: Mínimo = 10ms, Máximo = 12ms, Média = 11ms / EN: Minimum = ..., Maximum = ..., Average = ...)
    lat_match = re.search(
        r"(?:M[ií]nimo|Minimum)\s*=\s*(\d+)\s*ms\s*,\s*(?:M[aá]ximo|Maximum)\s*=\s*(\d+)\s*ms\s*,\s*(?:M[eé]dia|Average)\s*=\s*(\d+)\s*ms",
        output,
        re.IGNORECASE,
    )
    if lat_match:
        res.min_ms = float(lat_match.group(1))
        res.max_ms = float(lat_match.group(2))
        res.avg_ms = float(lat_match.group(3))

    res.success = res.received > 0 and (returncode == 0 or res.avg_ms is not None)
    if not res.success and not res.error_message:
        first_err = next((ln.strip() for ln in output.splitlines() if ln.strip()), "Falha no ping")
        res.error_message = first_err
    return res


def run_ping(target: str, count: int = 4, timeout_ms: int = 1200) -> PingResult:
    """Executa comando ping nativo do Windows e retorna métricas estruturadas."""
    clean_target = target.strip()
    if not clean_target:
        return PingResult(target=target, error_message="Host/IP de destino vazio.")

    cmd_res = run_subprocess(
        ["ping", "-n", str(count), "-w", str(timeout_ms), clean_target],
        timeout=max(5, int((count * timeout_ms) / 1000) + 4),
        prefer_oem=True,
    )
    if cmd_res.timed_out:
        return PingResult(target=clean_target, error_message=cmd_res.error)
    if cmd_res.error and not cmd_res.stdout:
        return PingResult(target=clean_target, error_message=cmd_res.error)

    return parse_ping_output(clean_target, cmd_res.stdout or cmd_res.stderr, cmd_res.returncode)


def check_dns_resolution(hostname: str = "www.google.com") -> bool:
    """Verifica se a resolução DNS do sistema está operacional."""
    try:
        infos = socket.getaddrinfo(hostname, 443, type=socket.SOCK_STREAM)
        return len(infos) > 0
    except OSError:
        return False


def fetch_public_ip(timeout: float = 2.5) -> str:
    """Obtém o IP público externo com timeout curto e tratamento de falha offline."""
    for url in ("https://api.ipify.org", "https://checkip.amazonaws.com"):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "IT-Diagnostic-Tool/1.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                ip_txt = resp.read().decode("utf-8", errors="ignore").strip()
                if ip_txt:
                    return ip_txt
        except Exception:
            continue
    return "Indisponível"


def _query_network_cim() -> dict[str, dict[str, Any]]:
    """Consulta Get-NetIPConfiguration via PowerShell para gateway, DNS e DHCP."""
    script = r"""
$ErrorActionPreference = 'SilentlyContinue'
$configs = Get-NetIPConfiguration | ForEach-Object {
    $dhcp = $null
    try {
        $ipif = Get-NetIPInterface -InterfaceIndex $_.InterfaceIndex -AddressFamily IPv4
        if ($ipif) { $dhcp = ($ipif.Dhcp -eq 'Enabled' -or $ipif.Dhcp -eq 1) }
    } catch {}
    [PSCustomObject]@{
        Alias = $_.InterfaceAlias
        Description = $_.InterfaceDescription
        IPv4 = @($_.IPv4Address | ForEach-Object { $_.IPAddress })
        Prefix = @($_.IPv4Address | ForEach-Object { $_.PrefixLength })
        Gateway = @($_.IPv4DefaultGateway | ForEach-Object { $_.NextHop })
        DNS = @($_.DNSServer | Where-Object { $_.AddressFamily -eq 2 } | ForEach-Object { $_.ServerAddresses })
        DHCP = $dhcp
    }
}
@($configs) | ConvertTo-Json -Depth 4
"""
    raw = run_powershell_json(script, timeout=8)
    items = raw if isinstance(raw, list) else ([raw] if isinstance(raw, dict) else [])
    by_alias: dict[str, dict[str, Any]] = {}
    for item in items:
        if isinstance(item, dict) and item.get("Alias"):
            by_alias[str(item["Alias"])] = item
    return by_alias


def collect_network_info(run_connectivity_probe: bool = True, include_public_ip: bool = False) -> NetworkInfo:
    """Coleta adaptadores de rede, IPs, gateway, DNS e status de conectividade."""
    net = NetworkInfo()

    addrs_map = psutil.net_if_addrs()
    stats_map = psutil.net_if_stats()
    try:
        io = psutil.net_io_counters()
        if io:
            net.bytes_sent = int(io.bytes_sent)
            net.bytes_recv = int(io.bytes_recv)
    except Exception:
        pass

    cim_map = _query_network_cim()
    ipconfig_map: dict[str, dict[str, Any]] = {}
    if not cim_map:
        ip_res = run_subprocess(["ipconfig", "/all"], timeout=6, prefer_oem=True)
        if ip_res.stdout:
            ipconfig_map = parse_ipconfig_output(ip_res.stdout)

    for iface_name, iface_addrs in addrs_map.items():
        # Ignora loopback puro da lista principal se desejado, ou filtra depois
        lower_name = iface_name.lower()
        if "loopback" in lower_name:
            continue

        stat = stats_map.get(iface_name)
        is_up = bool(stat.isup) if stat else False
        speed = int(stat.speed) if stat else 0
        mtu = int(stat.mtu) if stat else 0

        ipv4_list: list[str] = []
        ipv4_masks: list[str] = []
        ipv6_list: list[str] = []
        mac = ""

        for a in iface_addrs:
            if a.family == socket.AF_INET:
                if a.address and not a.address.startswith("169.254."):
                    ipv4_list.append(a.address)
                    ipv4_masks.append(a.netmask or "")
            elif a.family == socket.AF_INET6:
                if a.address:
                    ipv6_list.append(a.address.split("%")[0])
            elif getattr(psutil, "AF_LINK", None) == a.family:
                mac = a.address.replace("-", ":") if a.address else ""

        cim_entry = cim_map.get(iface_name, {})
        ipcfg_entry = ipconfig_map.get(iface_name, {})

        description = clean_str(
            cim_entry.get("Description") or ipcfg_entry.get("description"),
            iface_name,
        )
        gateways = [
            str(g)
            for g in (cim_entry.get("Gateway") or ipcfg_entry.get("gateways") or [])
            if g and _is_valid_ipv4(str(g))
        ]
        dns_servers = [
            str(d)
            for d in (cim_entry.get("DNS") or ipcfg_entry.get("dns") or [])
            if d and _is_valid_ipv4(str(d))
        ]
        if not ipv4_list:
            for ip in (cim_entry.get("IPv4") or ipcfg_entry.get("ipv4") or []):
                if _is_valid_ipv4(str(ip)):
                    ipv4_list.append(str(ip))
        if not ipv4_masks and ipcfg_entry.get("masks"):
            ipv4_masks = list(ipcfg_entry["masks"])

        dhcp = cim_entry.get("DHCP")
        if dhcp is None:
            dhcp = ipcfg_entry.get("dhcp")

        adapter = NetworkAdapterInfo(
            name=iface_name,
            description=description,
            mac_address=mac or ipcfg_entry.get("mac", ""),
            is_up=is_up,
            speed_mbps=speed,
            ipv4_addresses=ipv4_list,
            ipv4_masks=ipv4_masks,
            ipv6_addresses=ipv6_list,
            gateways=gateways,
            dns_servers=dns_servers,
            dhcp_enabled=dhcp if isinstance(dhcp, bool) else None,
            mtu=mtu,
        )
        net.adapters.append(adapter)

    # Ordena: ativos com IP e gateway primeiro
    net.adapters.sort(
        key=lambda ad: (
            int(ad.is_up),
            int(bool(ad.gateways)),
            int(bool(ad.ipv4_addresses)),
            ad.speed_mbps,
        ),
        reverse=True,
    )

    primary = next(
        (ad for ad in net.adapters if ad.is_up and ad.ipv4_addresses),
        net.adapters[0] if net.adapters else None,
    )
    if primary:
        net.primary_adapter_name = primary.name
        net.primary_ip = primary.ipv4_addresses[0] if primary.ipv4_addresses else "Indisponível"
        net.primary_gateway = primary.gateways[0] if primary.gateways else "Indisponível"
        net.primary_dns = list(dict.fromkeys(primary.dns_servers))

    if run_connectivity_probe:
        net.dns_working = check_dns_resolution()
        ping_target = "8.8.8.8"
        ping_res = run_ping(ping_target, count=2, timeout_ms=1000)
        net.default_ping = ping_res
        net.internet_connected = bool(ping_res.success or net.dns_working)
        if include_public_ip and net.internet_connected:
            net.public_ip = fetch_public_ip()
        elif not net.internet_connected:
            net.public_ip = "Offline"

    return net
