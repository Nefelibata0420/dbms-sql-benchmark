"""Prometheus 主通道采集源。"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from urllib.parse import urlencode
from urllib.request import urlopen


DEFAULT_QUERIES = {
    "pg.seq_scan": "sum(pgslowgen_table_stats_seq_scan)",
    "pg.seq_tup_read": "sum(pgslowgen_table_stats_seq_tup_read)",
    "pg.idx_scan": "sum(pgslowgen_table_stats_idx_scan)",
    "pg.dead_tuples": "sum(pgslowgen_table_stats_dead_tuples)",
    "pg.live_tuples": "sum(pgslowgen_table_stats_live_tuples)",
    "pg.table_size_bytes": "sum(pgslowgen_table_size_bytes)",
    "pg.index_size_bytes": "sum(pgslowgen_index_size_bytes)",
    "pg.lock_waits": "sum(pgslowgen_lock_waits)",
    "pg.wait_event_locks": "sum(pgslowgen_wait_event_locks)",
    "pg.active_sessions": "sum(pgslowgen_active_sessions)",
    "pg.buffers_hit_ratio": "avg(pgslowgen_buffers_hit_ratio)",
    "os.cpu.percent": "avg(dbslowgen_os_cpu_percent)",
    "os.cpu.load1": "avg(dbslowgen_os_cpu_load1)",
    "os.disk.read_bytes": "sum(dbslowgen_os_disk_read_bytes)",
    "os.disk.write_bytes": "sum(dbslowgen_os_disk_write_bytes)",
    "os.io.wait_percent": "avg(dbslowgen_os_io_wait_percent)",
}


@dataclass
class PrometheusSource:
    """通过 Prometheus instant query 读取单个指标的当前值。"""

    url: str = "http://prometheus:9090"
    name: str = "prometheus"
    timeout: float = 2.0
    queries: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_QUERIES))

    def read(self, metric: str) -> float | None:
        query = self.queries.get(metric)
        if not query:
            return None
        endpoint = self.url.rstrip("/") + "/api/v1/query?" + urlencode({"query": query})
        with urlopen(endpoint, timeout=self.timeout) as response:
            payload = json.load(response)
        if payload.get("status") != "success":
            return None
        results = payload.get("data", {}).get("result", [])
        if not results:
            return None
        value = results[0].get("value")
        if not value or len(value) < 2:
            return None
        try:
            return float(value[1])
        except (TypeError, ValueError):
            return None

