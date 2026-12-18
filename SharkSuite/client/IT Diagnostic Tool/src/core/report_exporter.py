"""Exportadores de relatório nos formatos TXT, CSV e HTML."""

from __future__ import annotations

import csv
import html
from datetime import datetime
from pathlib import Path

from src.models import SystemSnapshot
from src.utils.formatters import format_bytes, format_frequency, format_speed_mbps


def build_default_basename(snapshot: SystemSnapshot) -> str:
    """Gera nome base seguro contendo hostname e timestamp."""
    safe_host = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in snapshot.system.hostname)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return f"diagnostico_{safe_host or 'pc'}_{stamp}"


def export_txt(snapshot: SystemSnapshot, filepath: str | Path) -> Path:
    """Exporta relatório completo em formato texto puro (.txt)."""
    path = Path(filepath)
    path.parent.mkdir(parents=True, exist_ok=True)

    sys_i = snapshot.system
    hw = snapshot.hardware
    sto = snapshot.storage
    net = snapshot.network
    diag = snapshot.diagnostic

    lines: list[str] = [
        "=" * 78,
        "IT DIAGNOSTIC TOOL - RELATORIO TECNICO DE DIAGNOSTICO",
        "=" * 78,
        f"Data da coleta     : {snapshot.collected_at} ({snapshot.collection_duration_ms} ms)",
        f"Host / Usuario     : {sys_i.hostname} ({sys_i.username})",
        f"Equipamento        : {sys_i.manufacturer} {sys_i.model} | Serie: {sys_i.serial_number}",
        f"Score de Saude     : {diag.score}/100 ({diag.status_label}) | Criticos: {diag.critical_count} | Atencao: {diag.warning_count} | OK: {diag.ok_count}",
        "",
        "[1. SISTEMA OPERACIONAL]",
        f"  SO / Edicao      : {sys_i.os_name} ({sys_i.os_version}) - Build {sys_i.os_build}",
        f"  Arquitetura      : {sys_i.architecture}",
        f"  Ultimo Boot      : {sys_i.boot_time}",
        f"  Uptime           : {sys_i.uptime_formatted}",
        "",
        "[2. HARDWARE]",
        f"  CPU              : {hw.cpu.name}",
        f"  Nucleos / Threads: {hw.cpu.physical_cores} fisicos / {hw.cpu.logical_cores} logicos",
        f"  Frequencia / Uso : {format_frequency(hw.cpu.current_freq_mhz)} (Max {format_frequency(hw.cpu.max_freq_mhz)}) | Uso: {hw.cpu.usage_percent:.1f}%",
        f"  Temperatura CPU  : {f'{hw.cpu.temperature_c:.1f} C' if hw.cpu.temperature_c is not None else 'Indisponivel'}",
        f"  RAM Total / Uso  : {format_bytes(hw.ram.total_bytes)} | Usada: {format_bytes(hw.ram.used_bytes)} ({hw.ram.usage_percent:.1f}%) | Livre: {format_bytes(hw.ram.available_bytes)}",
        f"  Placa-mae        : {hw.motherboard.manufacturer} {hw.motherboard.product} (SN: {hw.motherboard.serial_number})",
        f"  BIOS             : {hw.motherboard.bios_vendor} | Versao: {hw.motherboard.bios_version} | Data: {hw.motherboard.bios_date or 'Indisponivel'}",
    ]

    if hw.ram.modules:
        lines.append("  Modulos de RAM   :")
        for mod in hw.ram.modules:
            part_txt = f" | PN: {mod.part_number}" if mod.part_number else ""
            sn_txt = f" | SN: {mod.serial_number}" if mod.serial_number else ""
            lines.append(
                f"    - {mod.slot}: {format_bytes(mod.capacity_bytes)} {mod.memory_type} @ {mod.speed_mhz or '?'} MHz | Marca: {mod.manufacturer}{part_txt}{sn_txt}"
            )

    if hw.gpus:
        lines.append("  GPUs             :")
        for gpu in hw.gpus:
            vram_txt = format_bytes(gpu.vram_bytes) if gpu.vram_bytes > 0 else "Compartilhada/Indisp."
            lines.append(
                f"    - {gpu.name} | VRAM: {vram_txt} | Driver: {gpu.driver_version} | Resolucao: {gpu.resolution or 'Indisp.'}"
            )

    lines.extend([
        "",
        "[3. ARMAZENAMENTO]",
        f"  Espaco Agregado  : Total {format_bytes(sto.total_space_bytes)} | Usado {format_bytes(sto.total_used_bytes)} ({sto.overall_usage_percent:.1f}%) | Livre {format_bytes(sto.total_free_bytes)}",
        "  Particoes        :",
    ])
    for part in sto.partitions:
        lines.append(
            f"    - {part.mountpoint} ({part.fstype}): {format_bytes(part.used_bytes)} / {format_bytes(part.total_bytes)} ({part.usage_percent:.1f}%) | Livre: {format_bytes(part.free_bytes)}"
        )

    lines.append("  Discos Fisicos & SMART:")
    for d in sto.physical_disks:
        temp_txt = f"{d.temperature_c:.0f} C" if d.temperature_c is not None else "N/D"
        wear_txt = f"{d.wear_percent}%" if d.wear_percent is not None else "N/D"
        poh_txt = f"{d.power_on_hours}h" if d.power_on_hours is not None else "N/D"
        lines.append(
            f"    - {d.friendly_name} | {d.media_type} ({d.bus_type}) | {format_bytes(d.size_bytes)} | Saude: {d.health_status} | Temp: {temp_txt} | Desgaste: {wear_txt} | Horas: {poh_txt}"
        )
        lines.append(f"      SMART: {d.smart_notes}")

    lines.extend([
        "",
        "[4. REDE]",
        f"  Adaptador Princ. : {net.primary_adapter_name}",
        f"  IPv4 / Gateway   : {net.primary_ip} | Gateway: {net.primary_gateway}",
        f"  Servidores DNS   : {', '.join(net.primary_dns) if net.primary_dns else 'Indisponivel'}",
        f"  Conectividade    : {'Online' if net.internet_connected else 'Offline'} | DNS OK: {'Sim' if net.dns_working else 'Nao'}",
    ])
    if net.default_ping:
        p = net.default_ping
        lat_txt = f"{p.avg_ms:.0f} ms" if p.avg_ms is not None else "N/A"
        lines.append(
            f"  Ping ({p.target}) : {'OK' if p.success else 'FALHA'} | Media: {lat_txt} | Perda: {p.packet_loss_percent:.0f}%"
        )
    lines.append("  Adaptadores      :")
    for ad in net.adapters:
        state = "UP" if ad.is_up else "DOWN"
        ips = ", ".join(ad.ipv4_addresses) if ad.ipv4_addresses else "Sem IPv4"
        lines.append(
            f"    - [{state}] {ad.name} ({ad.description}) | Vel: {format_speed_mbps(ad.speed_mbps)} | MAC: {ad.mac_address or 'N/D'} | IP: {ips}"
        )

    lines.extend([
        "",
        "[5. DIAGNOSTICO E RECOMENDACOES]",
    ])
    for f in diag.findings:
        lines.append(f"  [{f.status_label.upper()}] ({f.category}) {f.title} -> {f.metric_value}")
        lines.append(f"    Motivo       : {f.description}")
        lines.append(f"    Recomendacao : {f.recommendation}")

    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def export_csv(snapshot: SystemSnapshot, filepath: str | Path) -> Path:
    """Exporta métricas e diagnósticos em formato CSV compatível com Excel (UTF-8 BOM)."""
    path = Path(filepath)
    path.parent.mkdir(parents=True, exist_ok=True)

    sys_i = snapshot.system
    hw = snapshot.hardware
    sto = snapshot.storage
    net = snapshot.network
    diag = snapshot.diagnostic

    rows: list[list[str]] = [
        ["Categoria", "Item", "Valor", "Detalhes", "Status"],
        ["Resumo", "Hostname", sys_i.hostname, f"Coletado em {snapshot.collected_at}", "Info"],
        ["Resumo", "Score de Saúde", f"{diag.score}/100", diag.status_label, diag.status_label],
        ["Sistema", "Sistema Operacional", sys_i.os_name, f"Versão {sys_i.os_version} | Build {sys_i.os_build}", "OK"],
        ["Sistema", "Arquitetura", sys_i.architecture, f"Usuário: {sys_i.username}", "OK"],
        ["Sistema", "Uptime", sys_i.uptime_formatted, f"Boot: {sys_i.boot_time}", "OK"],
        ["Sistema", "Fabricante / Modelo", f"{sys_i.manufacturer} {sys_i.model}", f"Série: {sys_i.serial_number}", "OK"],
        ["Hardware", "Processador", hw.cpu.name, f"{hw.cpu.physical_cores}C/{hw.cpu.logical_cores}T @ {format_frequency(hw.cpu.current_freq_mhz)}", f"{hw.cpu.usage_percent:.1f}% uso"],
        ["Hardware", "Memória RAM", format_bytes(hw.ram.total_bytes), f"Usada: {format_bytes(hw.ram.used_bytes)} | Livre: {format_bytes(hw.ram.available_bytes)}", f"{hw.ram.usage_percent:.1f}% uso"],
        ["Hardware", "Placa-mãe", f"{hw.motherboard.manufacturer} {hw.motherboard.product}", f"BIOS {hw.motherboard.bios_version} ({hw.motherboard.bios_date})", "OK"],
    ]

    for mod in hw.ram.modules:
        part_txt = f" | PN: {mod.part_number}" if mod.part_number else ""
        sn_txt = f" | SN: {mod.serial_number}" if mod.serial_number else ""
        rows.append([
            "Hardware - RAM",
            mod.slot,
            format_bytes(mod.capacity_bytes),
            f"{mod.memory_type} @ {mod.speed_mhz} MHz | Marca: {mod.manufacturer}{part_txt}{sn_txt}",
            "OK",
        ])

    for gpu in hw.gpus:
        rows.append([
            "Hardware - GPU",
            gpu.name,
            format_bytes(gpu.vram_bytes) if gpu.vram_bytes > 0 else "Indisponível",
            f"Driver: {gpu.driver_version} | Resolução: {gpu.resolution or 'N/D'}",
            gpu.status,
        ])

    for part in sto.partitions:
        rows.append([
            "Armazenamento - Partição",
            part.mountpoint,
            f"{format_bytes(part.used_bytes)} / {format_bytes(part.total_bytes)}",
            f"{part.fstype} | Livre: {format_bytes(part.free_bytes)}",
            f"{part.usage_percent:.1f}%",
        ])

    for d in sto.physical_disks:
        rows.append([
            "Armazenamento - Disco Físico",
            d.friendly_name,
            format_bytes(d.size_bytes),
            f"{d.media_type} ({d.bus_type}) | {d.smart_notes}",
            d.health_status,
        ])

    rows.append([
        "Rede",
        "Resumo Principal",
        net.primary_ip,
        f"Gateway: {net.primary_gateway} | DNS: {', '.join(net.primary_dns) or 'Indisponível'}",
        "Online" if net.internet_connected else "Offline",
    ])

    for ad in net.adapters:
        rows.append([
            "Rede - Adaptador",
            ad.name,
            ", ".join(ad.ipv4_addresses) or "Sem IPv4",
            f"{ad.description} | MAC: {ad.mac_address or 'N/D'} | Vel: {format_speed_mbps(ad.speed_mbps)}",
            "Ativo" if ad.is_up else "Inativo",
        ])

    for f in diag.findings:
        rows.append([
            f"Diagnóstico ({f.category})",
            f.title,
            f.metric_value,
            f"{f.description} | Recomendação: {f.recommendation}",
            f.status_label,
        ])

    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh, delimiter=";")
        writer.writerows(rows)

    return path


def export_html(snapshot: SystemSnapshot, filepath: str | Path) -> Path:
    """Exporta relatório visual completo em HTML5 autossuficiente."""
    path = Path(filepath)
    path.parent.mkdir(parents=True, exist_ok=True)

    e = html.escape
    sys_i = snapshot.system
    hw = snapshot.hardware
    sto = snapshot.storage
    net = snapshot.network
    diag = snapshot.diagnostic

    score_color = "#10B981" if diag.score >= 75 else ("#F59E0B" if diag.score >= 50 else "#EF4444")

    def badge_cls(sev: str) -> str:
        return {"ok": "badge-ok", "warning": "badge-warn", "critical": "badge-crit"}.get(sev, "badge-ok")

    part_rows = "".join(
        f"""
        <tr>
            <td><strong>{e(p.mountpoint)}</strong></td>
            <td>{e(p.fstype)}</td>
            <td>{e(format_bytes(p.total_bytes))}</td>
            <td>{e(format_bytes(p.used_bytes))}</td>
            <td>{e(format_bytes(p.free_bytes))}</td>
            <td>
                <div class="bar-wrap"><div class="bar-fill" style="width:{min(100, p.usage_percent):.1f}%;background:{'#EF4444' if p.usage_percent >= 90 else ('#F59E0B' if p.usage_percent >= 80 else '#10B981')};"></div></div>
                <span class="muted">{p.usage_percent:.1f}%</span>
            </td>
        </tr>
        """
        for p in sto.partitions
    )

    disk_rows = "".join(
        f"""
        <tr>
            <td><strong>{e(d.friendly_name)}</strong><div class="muted">{e(d.serial_number)}</div></td>
            <td>{e(d.media_type)} / {e(d.bus_type)}</td>
            <td>{e(format_bytes(d.size_bytes))}</td>
            <td>{e(d.health_status)}</td>
            <td>{f'{d.temperature_c:.0f} °C' if d.temperature_c is not None else 'N/D'}</td>
            <td>{f'{d.wear_percent}%' if d.wear_percent is not None else 'N/D'}</td>
            <td>{e(d.smart_notes)}</td>
        </tr>
        """
        for d in sto.physical_disks
    )

    adapter_rows = "".join(
        f"""
        <tr>
            <td><strong>{e(ad.name)}</strong><div class="muted">{e(ad.description)}</div></td>
            <td><span class="badge {'badge-ok' if ad.is_up else 'badge-warn'}">{'Ativo' if ad.is_up else 'Inativo'}</span></td>
            <td>{e(', '.join(ad.ipv4_addresses) or 'Sem IPv4')}</td>
            <td>{e(', '.join(ad.gateways) or '—')}</td>
            <td>{e(', '.join(ad.dns_servers) or '—')}</td>
            <td>{e(ad.mac_address or '—')}</td>
            <td>{e(format_speed_mbps(ad.speed_mbps))}</td>
        </tr>
        """
        for ad in net.adapters
    )

    finding_rows = "".join(
        f"""
        <div class="finding">
            <div class="finding-head">
                <span class="badge {badge_cls(f.severity)}">{e(f.status_label)}</span>
                <strong>{e(f.title)}</strong>
                <span class="pill-cat">{e(f.category)}</span>
                <span class="metric">{e(f.metric_value)}</span>
            </div>
            <p>{e(f.description)}</p>
            <p class="rec"><strong>Recomendação:</strong> {e(f.recommendation)}</p>
        </div>
        """
        for f in diag.findings
    )

    gpu_html = "".join(
        f"<li><strong>{e(g.name)}</strong> — VRAM: {e(format_bytes(g.vram_bytes) if g.vram_bytes > 0 else 'Compartilhada/Indisp.')} | Driver: {e(g.driver_version)}</li>"
        for g in hw.gpus
    ) or "<li>Nenhuma GPU listada.</li>"

    ram_mod_html = "".join(
        f"<li><strong>{e(m.slot)}</strong>: {e(format_bytes(m.capacity_bytes))} {e(m.memory_type)} @ {m.speed_mhz or '?'} MHz — <strong>Marca:</strong> {e(m.manufacturer)}"
        + (f" | <strong>Modelo:</strong> {e(m.part_number)}" if m.part_number else "")
        + (f" | <strong>Série:</strong> {e(m.serial_number)}" if m.serial_number else "")
        + "</li>"
        for m in hw.ram.modules
    ) or "<li>Detalhes de slots indisponíveis via WMI/CIM neste ambiente.</li>"

    ping_summary = "Não testado"
    if net.default_ping:
        p = net.default_ping
        lat = f"{p.avg_ms:.0f} ms" if p.avg_ms is not None else "N/A"
        ping_summary = f"{p.target} — {'OK' if p.success else 'Falha'} (Média: {lat}, Perda: {p.packet_loss_percent:.0f}%)"

    doc = f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Relatório de Diagnóstico - {e(sys_i.hostname)}</title>
<style>
  :root {{
    --bg: #0b1017;
    --card: #131a24;
    --border: #232d3b;
    --text: #e6edf3;
    --muted: #8b949e;
    --accent: #10b981;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    padding: 28px;
    font-family: "Segoe UI", system-ui, -apple-system, sans-serif;
    background: var(--bg);
    color: var(--text);
    line-height: 1.5;
  }}
  .container {{ max-width: 1120px; margin: 0 auto; }}
  .header {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 14px;
    padding: 22px 26px;
    margin-bottom: 20px;
  }}
  .header h1 {{ margin: 0 0 6px 0; font-size: 24px; }}
  .muted {{ color: var(--muted); font-size: 13px; }}
  .score-box {{
    text-align: center;
    padding: 12px 22px;
    border-radius: 12px;
    border: 1px solid {score_color};
    background: rgba(16, 185, 129, 0.08);
  }}
  .score-num {{ font-size: 32px; font-weight: 700; color: {score_color}; line-height: 1.1; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 14px; margin-bottom: 20px; }}
  .card {{
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 18px 20px;
    margin-bottom: 18px;
  }}
  .kpi-title {{ font-size: 12px; text-transform: uppercase; letter-spacing: .06em; color: var(--muted); }}
  .kpi-val {{ font-size: 26px; font-weight: 700; margin: 4px 0; }}
  h2 {{ margin: 0 0 14px 0; font-size: 17px; border-bottom: 1px solid var(--border); padding-bottom: 8px; }}
  .specs {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 12px; }}
  .spec-item {{ background: rgba(255,255,255,0.02); padding: 10px 12px; border-radius: 8px; border: 1px solid var(--border); }}
  .spec-item .lbl {{ font-size: 12px; color: var(--muted); display: block; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  th, td {{ text-align: left; padding: 10px 8px; border-bottom: 1px solid var(--border); vertical-align: top; }}
  th {{ color: var(--muted); font-weight: 600; }}
  .bar-wrap {{ width: 110px; height: 8px; background: #212a36; border-radius: 99px; overflow: hidden; display: inline-block; vertical-align: middle; margin-right: 8px; }}
  .bar-fill {{ height: 100%; border-radius: 99px; }}
  .badge {{ display: inline-block; padding: 2px 10px; border-radius: 99px; font-size: 12px; font-weight: 600; }}
  .badge-ok {{ background: rgba(16,185,129,0.15); color: #34d399; }}
  .badge-warn {{ background: rgba(245,158,11,0.16); color: #fbbf24; }}
  .badge-crit {{ background: rgba(239,68,68,0.16); color: #f87171; }}
  .finding {{ padding: 12px 14px; border: 1px solid var(--border); border-radius: 10px; margin-bottom: 10px; background: rgba(255,255,255,0.015); }}
  .finding-head {{ display: flex; flex-wrap: wrap; align-items: center; gap: 10px; margin-bottom: 6px; }}
  .pill-cat {{ font-size: 12px; color: var(--muted); background: #1d2633; padding: 2px 8px; border-radius: 6px; }}
  .metric {{ margin-left: auto; font-weight: 600; color: #38bdf8; }}
  .finding p {{ margin: 4px 0; font-size: 13px; }}
  .rec {{ color: #cbd5e1; }}
  ul {{ margin: 8px 0 0 18px; padding: 0; font-size: 13px; }}
  @media print {{
    body {{ background: #ffffff; color: #111827; padding: 12px; }}
    .card, .header, .spec-item, .finding {{ background: #ffffff; border-color: #d1d5db; }}
    .muted, th {{ color: #4b5563; }}
  }}
</style>
</head>
<body>
<div class="container">
  <div class="header">
    <div>
      <h1>{e(sys_i.hostname)} <span class="badge {'badge-ok' if net.internet_connected else 'badge-warn'}">{'Online' if net.internet_connected else 'Offline'}</span></h1>
      <div class="muted">{e(sys_i.manufacturer)} {e(sys_i.model)} • SN: {e(sys_i.serial_number)}</div>
      <div class="muted">{e(sys_i.os_name)} ({e(sys_i.os_version)} / Build {e(sys_i.os_build)}) • Coletado em {e(snapshot.collected_at)}</div>
    </div>
    <div class="score-box">
      <div class="kpi-title">Saúde Geral</div>
      <div class="score-num">{diag.score}%</div>
      <div class="muted">{e(diag.status_label)}</div>
    </div>
  </div>

  <div class="grid">
    <div class="card">
      <div class="kpi-title">CPU</div>
      <div class="kpi-val">{hw.cpu.usage_percent:.1f}%</div>
      <div class="muted">{e(hw.cpu.name)}</div>
    </div>
    <div class="card">
      <div class="kpi-title">Memória RAM</div>
      <div class="kpi-val">{hw.ram.usage_percent:.1f}%</div>
      <div class="muted">{e(format_bytes(hw.ram.used_bytes))} / {e(format_bytes(hw.ram.total_bytes))}</div>
    </div>
    <div class="card">
      <div class="kpi-title">Armazenamento</div>
      <div class="kpi-val">{sto.overall_usage_percent:.1f}%</div>
      <div class="muted">{e(format_bytes(sto.total_free_bytes))} livres</div>
    </div>
    <div class="card">
      <div class="kpi-title">Uptime</div>
      <div class="kpi-val">{e(sys_i.uptime_formatted)}</div>
      <div class="muted">Boot: {e(sys_i.boot_time)}</div>
    </div>
  </div>

  <div class="card">
    <h2>Especificações Técnicas & Hardware</h2>
    <div class="specs">
      <div class="spec-item"><span class="lbl">Sistema Operacional</span><strong>{e(sys_i.os_name)} ({e(sys_i.architecture)})</strong></div>
      <div class="spec-item"><span class="lbl">Processador</span><strong>{e(hw.cpu.name)} ({hw.cpu.physical_cores}C / {hw.cpu.logical_cores}T)</strong></div>
      <div class="spec-item"><span class="lbl">Placa-mãe & BIOS</span><strong>{e(hw.motherboard.manufacturer)} {e(hw.motherboard.product)} • BIOS {e(hw.motherboard.bios_version)}</strong></div>
      <div class="spec-item"><span class="lbl">IP Principal / Gateway</span><strong>{e(net.primary_ip)} / {e(net.primary_gateway)}</strong></div>
      <div class="spec-item"><span class="lbl">Servidores DNS</span><strong>{e(', '.join(net.primary_dns) or 'Indisponível')}</strong></div>
      <div class="spec-item"><span class="lbl">Teste de Conectividade</span><strong>{e(ping_summary)}</strong></div>
    </div>
    <div style="margin-top:14px;">
      <strong>Adaptadores Gráficos (GPU):</strong>
      <ul>{gpu_html}</ul>
    </div>
    <div style="margin-top:10px;">
      <strong>Módulos de Memória Física (RAM):</strong>
      <ul>{ram_mod_html}</ul>
    </div>
  </div>

  <div class="card">
    <h2>Armazenamento - Volumes & Discos Físicos (SMART)</h2>
    <table>
      <thead><tr><th>Unidade</th><th>Formato</th><th>Total</th><th>Usado</th><th>Livre</th><th>Ocupação</th></tr></thead>
      <tbody>{part_rows}</tbody>
    </table>
    <br>
    <table>
      <thead><tr><th>Disco Físico</th><th>Tipo / Interface</th><th>Capacidade</th><th>Saúde</th><th>Temp.</th><th>Desgaste</th><th>Detalhes SMART</th></tr></thead>
      <tbody>{disk_rows or '<tr><td colspan="7">Nenhum disco físico listado.</td></tr>'}</tbody>
    </table>
  </div>

  <div class="card">
    <h2>Adaptadores de Rede</h2>
    <table>
      <thead><tr><th>Interface</th><th>Status</th><th>IPv4</th><th>Gateway</th><th>DNS</th><th>MAC</th><th>Velocidade</th></tr></thead>
      <tbody>{adapter_rows}</tbody>
    </table>
  </div>

  <div class="card">
    <h2>Diagnóstico & Recomendações ({diag.critical_count} Críticos, {diag.warning_count} Atenção, {diag.ok_count} OK)</h2>
    {finding_rows}
  </div>
</div>
</body>
</html>
"""
    path.write_text(doc, encoding="utf-8")
    return path


def export_reports(
    snapshot: SystemSnapshot,
    output_dir: str | Path,
    formats: list[str],
    base_name: str | None = None,
) -> list[Path]:
    """Exporta um ou mais formatos de relatório para o diretório escolhido."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = base_name or build_default_basename(snapshot)

    exporters = {
        "txt": export_txt,
        "csv": export_csv,
        "html": export_html,
    }
    created: list[Path] = []
    for fmt in formats:
        fmt_low = fmt.lower().lstrip(".")
        fn = exporters.get(fmt_low)
        if fn:
            created.append(fn(snapshot, out_dir / f"{stem}.{fmt_low}"))
    return created
