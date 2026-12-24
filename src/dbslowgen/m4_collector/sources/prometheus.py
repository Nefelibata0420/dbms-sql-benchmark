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
    "pg.table_size_bytes": "sum(pgslowgen_database_stats_table_size_bytes)",
    "pg.index_size_bytes": "sum(pgslowgen_database_stats_index_size_bytes)",
    "pg.lock_waits": "sum(pgslowgen_lock_stats_lock_waits)",
    "pg.wait_event_locks": "sum(pgslowgen_lock_stats_wait_event_locks)",
    "pg.active_sessions": 'sum(pg_stat_database_numbackends{datname="dbslowgen"})',
    "pg.buffers_hit_ratio": 'sum(pg_stat_database_blks_hit{datname="dbslowgen"}) / clamp_min(sum(pg_stat_database_blks_hit{datname="dbslowgen"}) + sum(pg_stat_database_blks_read{datname="dbslowgen"}), 1)',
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

