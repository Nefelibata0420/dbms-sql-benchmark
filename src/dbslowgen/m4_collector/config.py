"""M4 采集配置。"""

from dataclasses import dataclass, field


@dataclass
class CollectorConfig:
    interval_ms: int = 1000
    primary: str = "prometheus"
    fallback: list[str] = field(default_factory=lambda: ["pg_stat", "pg_stat_statements", "psutil"])
    prometheus_url: str = "http://prometheus:9090"
