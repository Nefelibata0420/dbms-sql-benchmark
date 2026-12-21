import time
from typing import Iterable
from dbslowgen.contracts.metrics import CORE_METRICS, MetricPoint
from dbslowgen.m4_collector.sources.base import MetricSource

COLLECTION_PHASES = ("warmup", "baseline", "inject", "target", "recover")
COUNTER_METRICS = {
    "pg.seq_scan",
    "pg.seq_tup_read",
    "pg.idx_scan",
    "os.disk.read_bytes",
    "os.disk.write_bytes",
}

class Collector:
    def __init__(self, sample_id: str, sources: Iterable[MetricSource] | None = None):
        self.sample_id = sample_id
        self.sources = list(sources or [])

    def snapshot(self, phase: str) -> list[MetricPoint]:
        if phase not in COLLECTION_PHASES:
            raise ValueError(f"不支持的采集阶段: {phase}")
        points = []
        failed_sources: set[int] = set()
        for metric in CORE_METRICS:
            value = None
            source_name = "unavailable"
            for source in self.sources:
                source_key = id(source)
                if source_key in failed_sources:
                    continue
                try:
                    value = source.read(metric)
                except Exception:
                    # 一个采集窗口内，主通道失败后不重复等待其余指标。
                    failed_sources.add(source_key)
                    value = None
                if value is not None:
                    source_name = source.name
                    break
            availability = "available" if value is not None else "unavailable"
            points.append(MetricPoint(self.sample_id, metric, value, phase, time.time(), source_name, availability))
        return points


def counter_delta(start: MetricPoint, end: MetricPoint) -> float | None:
    """计算累计 counter 的阶段增量，异常或不可用时返回 None。"""

    if start.metric != end.metric or start.metric not in COUNTER_METRICS:
        return None
    if start.value is None or end.value is None:
        return None
    if start.availability != "available" or end.availability != "available":
        return None
    if end.value < start.value:
        # 处理 PostgreSQL 或操作系统 counter 重置。
        return None
    return end.value - start.value
