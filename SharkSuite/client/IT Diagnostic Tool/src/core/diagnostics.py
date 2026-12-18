"""Motor de diagnóstico automatizado para identificar gargalos e falhas."""

from __future__ import annotations

from datetime import datetime

from src.models import DiagnosticFinding, DiagnosticReport, Severity, SystemSnapshot
from src.utils.formatters import format_bytes, format_uptime


def _score_label(score: int) -> str:
    if score >= 90:
        return "Excelente"
    if score >= 75:
        return "Saudável"
    if score >= 50:
        return "Atenção"
    return "Crítico"


def run_diagnostics(snapshot: SystemSnapshot) -> DiagnosticReport:
    """Analisa o snapshot completo e retorna achados categorizados e score de saúde."""
    findings: list[DiagnosticFinding] = []
    penalty = 0

    def add_finding(
        fid: str,
        category: str,
        title: str,
        severity: Severity,
        metric_value: str,
        description: str,
        recommendation: str,
        points: int = 0,
    ) -> None:
        nonlocal penalty
        penalty += points
        findings.append(
            DiagnosticFinding(
                id=fid,
                category=category,
                title=title,
                severity=severity,
                metric_value=metric_value,
                description=description,
                recommendation=recommendation,
            )
        )

    # 1. CPU - Carga
    cpu = snapshot.hardware.cpu
    if cpu.usage_percent >= 92.0:
        add_finding(
            "cpu_usage",
            "Hardware",
            "Uso crítico de CPU",
            "critical",
            f"{cpu.usage_percent:.1f}%",
            "O processador está operando próximo de 100% da capacidade.",
            "Verifique processos com alto consumo no Gerenciador de Tarefas e possíveis serviços travados.",
            points=20,
        )
    elif cpu.usage_percent >= 78.0:
        add_finding(
            "cpu_usage",
            "Hardware",
            "Uso elevado de CPU",
            "warning",
            f"{cpu.usage_percent:.1f}%",
            "O uso do processador está acima do patamar ideal para operação ociosa/moderada.",
            "Monitore aplicativos em segundo plano caso haja lentidão perceptível.",
            points=10,
        )
    else:
        add_finding(
            "cpu_usage",
            "Hardware",
            "Carga de CPU normal",
            "ok",
            f"{cpu.usage_percent:.1f}%",
            f"Processador ({cpu.name}) operando com folga de processamento.",
            "Nenhuma ação necessária.",
        )

    # 2. CPU - Temperatura (quando disponível)
    if cpu.temperature_c is not None:
        if cpu.temperature_c >= 88.0:
            add_finding(
                "cpu_temp",
                "Hardware",
                "Temperatura crítica da CPU",
                "critical",
                f"{cpu.temperature_c:.1f} °C",
                "A temperatura medida está em zona de risco de thermal throttling ou desligamento.",
                "Verifique ventoinhas, fluxo de ar, poeira no dissipador e pasta térmica.",
                points=20,
            )
        elif cpu.temperature_c >= 78.0:
            add_finding(
                "cpu_temp",
                "Hardware",
                "Temperatura elevada da CPU",
                "warning",
                f"{cpu.temperature_c:.1f} °C",
                "A temperatura da CPU está acima da faixa confortável.",
                "Confira ventilação do gabinete e curvas de rotação do cooler.",
                points=10,
            )
        else:
            add_finding(
                "cpu_temp",
                "Hardware",
                "Temperatura térmica da CPU saudável",
                "ok",
                f"{cpu.temperature_c:.1f} °C",
                "Sensor térmico dentro da faixa operacional esperada.",
                "Nenhuma ação necessária.",
            )

    # 3. RAM - Uso e Capacidade
    ram = snapshot.hardware.ram
    if ram.usage_percent >= 90.0:
        add_finding(
            "ram_usage",
            "Hardware",
            "Memória RAM quase esgotada",
            "critical",
            f"{ram.usage_percent:.1f}% ({format_bytes(ram.used_bytes)} / {format_bytes(ram.total_bytes)})",
            "O sistema tem pouca RAM livre e pode recorrer intensamente ao arquivo de paginação.",
            "Feche aplicações pesadas ou avalie upgrade de memória física.",
            points=20,
        )
    elif ram.usage_percent >= 80.0:
        add_finding(
            "ram_usage",
            "Hardware",
            "Uso elevado de Memória RAM",
            "warning",
            f"{ram.usage_percent:.1f}% ({format_bytes(ram.used_bytes)} / {format_bytes(ram.total_bytes)})",
            "Consumo de memória acima de 80% pode reduzir margem para novas tarefas.",
            "Revise abas de navegador, máquinas virtuais ou serviços residentes.",
            points=10,
        )
    else:
        add_finding(
            "ram_usage",
            "Hardware",
            "Uso de Memória RAM saudável",
            "ok",
            f"{ram.usage_percent:.1f}% ({format_bytes(ram.used_bytes)} / {format_bytes(ram.total_bytes)})",
            "Memória disponível adequada para operação fluida.",
            "Nenhuma ação necessária.",
        )

    if 0 < ram.total_bytes < int(7.5 * 1024**3):
        add_finding(
            "ram_capacity",
            "Hardware",
            "Capacidade total de RAM limitada",
            "warning",
            format_bytes(ram.total_bytes),
            "Menos de 8 GB de RAM instalados limita multitarefa no Windows moderno.",
            "Considere expansão para 16 GB para maior longevidade e desempenho.",
            points=8,
        )

    # 4. Armazenamento - Partições
    for part in snapshot.storage.partitions:
        free_gb = part.free_bytes / (1024**3)
        if part.usage_percent >= 92.0 or (part.total_bytes >= 20 * 1024**3 and free_gb < 8.0):
            add_finding(
                f"disk_space_{part.mountpoint}",
                "Armazenamento",
                f"Espaço crítico na unidade {part.mountpoint}",
                "critical",
                f"{part.usage_percent:.1f}% usado ({format_bytes(part.free_bytes)} livres)",
                "Espaço livre insuficiente pode impedir atualizações do Windows e degradar SSDs.",
                "Execute limpeza de disco, remova arquivos temporários ou mova dados grandes.",
                points=20,
            )
        elif part.usage_percent >= 82.0:
            add_finding(
                f"disk_space_{part.mountpoint}",
                "Armazenamento",
                f"Espaço baixo na unidade {part.mountpoint}",
                "warning",
                f"{part.usage_percent:.1f}% usado ({format_bytes(part.free_bytes)} livres)",
                "A unidade está se aproximando do limite recomendado de ocupação.",
                "Planeje limpeza de caches, downloads antigos ou arquivos de backup.",
                points=10,
            )
        else:
            add_finding(
                f"disk_space_{part.mountpoint}",
                "Armazenamento",
                f"Espaço adequado na unidade {part.mountpoint}",
                "ok",
                f"{part.usage_percent:.1f}% usado ({format_bytes(part.free_bytes)} livres)",
                "Volume com boa margem de espaço disponível.",
                "Nenhuma ação necessária.",
            )

    # 5. Armazenamento - Saúde física e SMART
    for idx, disk in enumerate(snapshot.storage.physical_disks):
        if disk.predict_failure is True or disk.health_status == "Crítico":
            add_finding(
                f"disk_smart_{idx}",
                "Armazenamento",
                f"Falha prevista / saúde crítica em {disk.friendly_name}",
                "critical",
                disk.health_status,
                "O controlador ou atributo SMART indicou degradação crítica no disco físico.",
                "Realize backup imediato dos dados críticos e providencie substituição do disco.",
                points=30,
            )
        elif disk.health_status == "Atenção":
            add_finding(
                f"disk_smart_{idx}",
                "Armazenamento",
                f"Alerta de integridade em {disk.friendly_name}",
                "warning",
                disk.health_status,
                "O disco reportou status de atenção no subsistema de armazenamento.",
                "Verifique logs do sistema, cabos/encaixe e mantenha backup atualizado.",
                points=12,
            )
        elif disk.health_status == "Saudável":
            add_finding(
                f"disk_smart_{idx}",
                "Armazenamento",
                f"Disco {disk.friendly_name} saudável",
                "ok",
                disk.health_status,
                disk.smart_notes,
                "Nenhuma ação necessária.",
            )

        if disk.temperature_c is not None:
            if disk.temperature_c >= 68.0:
                add_finding(
                    f"disk_temp_{idx}",
                    "Armazenamento",
                    f"Temperatura crítica no disco {disk.friendly_name}",
                    "critical",
                    f"{disk.temperature_c:.0f} °C",
                    "Superaquecimento reduz a vida útil do controlador e memória NAND.",
                    "Melhore o fluxo de ar ou instale dissipador térmico (especialmente para NVMe).",
                    points=15,
                )
            elif disk.temperature_c >= 58.0:
                add_finding(
                    f"disk_temp_{idx}",
                    "Armazenamento",
                    f"Temperatura elevada no disco {disk.friendly_name}",
                    "warning",
                    f"{disk.temperature_c:.0f} °C",
                    "Disco operando acima de 58 °C.",
                    "Acompanhe a ventilação interna sob carga sustentada.",
                    points=8,
                )

        if disk.wear_percent is not None:
            if disk.wear_percent >= 90:
                add_finding(
                    f"disk_wear_{idx}",
                    "Armazenamento",
                    f"Desgaste avançado do SSD {disk.friendly_name}",
                    "critical",
                    f"{disk.wear_percent}% desgaste",
                    "Células de gravação próximas do fim da vida útil estimada.",
                    "Planeje clonagem/substituição preventiva da unidade e mantenha backup ativo.",
                    points=18,
                )
            elif disk.wear_percent >= 75:
                add_finding(
                    f"disk_wear_{idx}",
                    "Armazenamento",
                    f"Desgaste moderado do SSD {disk.friendly_name}",
                    "warning",
                    f"{disk.wear_percent}% desgaste",
                    "Unidade já consumiu mais de 75% do ciclo nominal de escrita.",
                    "Acompanhe periodicamente o atributo Wear no SMART.",
                    points=8,
                )

    # 6. Sistema - Uptime
    sys_info = snapshot.system
    if sys_info.uptime_seconds >= 15 * 86400:
        add_finding(
            "system_uptime",
            "Sistema",
            "Tempo elevado sem reinicialização",
            "warning",
            format_uptime(sys_info.uptime_seconds),
            "O sistema está ligado há mais de 15 dias contínuos.",
            "Reinicie o computador para aplicar atualizações pendentes do Windows e liberar memória.",
            points=6,
        )
    else:
        add_finding(
            "system_uptime",
            "Sistema",
            "Tempo de atividade do sistema adequado",
            "ok",
            sys_info.uptime_formatted,
            f"{sys_info.os_name} ativo desde {sys_info.boot_time}.",
            "Nenhuma ação necessária.",
        )

    # 7. Rede - Interfaces, Gateway, DNS e Latência
    net = snapshot.network
    active_with_ip = [ad for ad in net.adapters if ad.is_up and ad.ipv4_addresses]
    if not active_with_ip:
        add_finding(
            "net_adapter",
            "Rede",
            "Nenhum adaptador de rede ativo com IPv4",
            "critical",
            "Desconectado",
            "Não foi encontrada nenhuma interface ativa com endereço IPv4 válido.",
            "Verifique cabo de rede, Wi-Fi, driver do adaptador ou servidor DHCP.",
            points=25,
        )
    else:
        if net.primary_gateway == "Indisponível":
            add_finding(
                "net_gateway",
                "Rede",
                "Gateway padrão não identificado",
                "warning",
                net.primary_ip,
                "A interface principal possui IP local, mas não há gateway padrão configurado.",
                "Verifique configuração DHCP do roteador ou gateway estático da interface.",
                points=15,
            )

        if not net.primary_dns and not net.dns_working:
            add_finding(
                "net_dns",
                "Rede",
                "Servidores DNS ausentes ou sem resposta",
                "warning",
                "DNS indisponível",
                "Não há servidores DNS operacionais para tradução de domínios.",
                "Configure DNS confiável (ex.: 1.1.1.1 / 8.8.8.8) ou reinicie o cliente DNS.",
                points=10,
            )

        if net.default_ping is not None:
            p = net.default_ping
            if not p.success:
                add_finding(
                    "net_ping",
                    "Rede",
                    "Sem conectividade externa via ping",
                    "warning",
                    f"Destino {p.target} inacessível",
                    p.error_message or "O teste de ping externo falhou ou teve 100% de perda.",
                    "Confirme acesso à internet, firewall ICMP ou rota do gateway padrão.",
                    points=15,
                )
            elif p.packet_loss_percent > 0:
                add_finding(
                    "net_ping",
                    "Rede",
                    "Perda de pacotes detectada",
                    "warning",
                    f"{p.packet_loss_percent:.0f}% perda ({p.avg_ms or 0:.0f} ms)",
                    "O enlace apresentou perda parcial de pacotes durante o teste ICMP.",
                    "Verifique qualidade do sinal Wi-Fi, cabeamento ou congestionamento na rede.",
                    points=10,
                )
            elif p.avg_ms is not None and p.avg_ms >= 150:
                add_finding(
                    "net_ping",
                    "Rede",
                    "Latência de rede elevada",
                    "warning",
                    f"{p.avg_ms:.0f} ms",
                    "Tempo de resposta acima de 150 ms pode afetar videoconferências e sistemas remotos.",
                    "Teste ping diretamente ao gateway local para isolar se o gargalo é local ou ISP.",
                    points=8,
                )
            else:
                avg_txt = f"{p.avg_ms:.0f} ms" if p.avg_ms is not None else "Online"
                add_finding(
                    "net_ping",
                    "Rede",
                    "Conectividade de rede estável",
                    "ok",
                    f"{avg_txt} • 0% perda",
                    f"Conectividade testada com sucesso em {p.target} (IP principal: {net.primary_ip}).",
                    "Nenhuma ação necessária.",
                )

    score = max(0, min(100, 100 - penalty))
    severity_rank = {"critical": 0, "warning": 1, "ok": 2}
    findings.sort(key=lambda f: severity_rank.get(f.severity, 3))

    return DiagnosticReport(
        score=score,
        status_label=_score_label(score),
        critical_count=sum(1 for f in findings if f.severity == "critical"),
        warning_count=sum(1 for f in findings if f.severity == "warning"),
        ok_count=sum(1 for f in findings if f.severity == "ok"),
        findings=findings,
        generated_at=datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
    )
