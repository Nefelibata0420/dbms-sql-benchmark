from dataclasses import dataclass, field
from typing import Any

CORE_METRICS = ("pg.seq_scan", "pg.seq_tup_read", "pg.idx_scan", "pg.dead_tuples", "pg.live_tuples", "pg.table_size_bytes", "pg.index_size_bytes", "pg.lock_waits", "pg.wait_event_locks", "pg.active_sessions", "os.cpu.percent", "os.cpu.load1", "os.disk.read_bytes", "os.disk.write_bytes", "os.io.wait_percent", "pg.buffers_hit_ratio")

@dataclass
class MetricPoint:
    sample_id: str
    metric: str
    value: float | None
    phase: str
    ts: float
    source: str
    availability: str = "available"
    labels: dict[str, Any] = field(default_factory=dict)
