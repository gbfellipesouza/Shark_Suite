"""Orquestrador de coleta completa em paralelo para alimentar Dashboard, Páginas e Relatórios."""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from src.collectors.hardware_collector import collect_hardware_info
from src.collectors.network_collector import collect_network_info
from src.collectors.storage_collector import collect_storage_info
from src.collectors.system_collector import collect_system_info
from src.core.diagnostics import run_diagnostics
from src.models import SystemSnapshot


def collect_full_snapshot(
    include_public_ip: bool = False,
    run_connectivity_probe: bool = True,
) -> SystemSnapshot:
    """Executa todos os coletores em paralelo e aplica o motor de diagnóstico."""
    t0 = time.perf_counter()

    with ThreadPoolExecutor(max_workers=4) as pool:
        f_sys = pool.submit(collect_system_info)
        f_hw = pool.submit(collect_hardware_info)
        f_sto = pool.submit(collect_storage_info)
        f_net = pool.submit(
            collect_network_info,
            run_connectivity_probe=run_connectivity_probe,
            include_public_ip=include_public_ip,
        )

        system = f_sys.result()
        hardware = f_hw.result()
        storage = f_sto.result()
        network = f_net.result()

    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    snapshot = SystemSnapshot(
        collected_at=datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
        collection_duration_ms=elapsed_ms,
        system=system,
        hardware=hardware,
        storage=storage,
        network=network,
    )
    snapshot.diagnostic = run_diagnostics(snapshot)
    return snapshot
