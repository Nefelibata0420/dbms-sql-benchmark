"""psutil 操作系统补充采集源。"""

from __future__ import annotations

import psutil


class PsutilSource:
    """在 Prometheus 不可用时读取发送端容器的操作系统指标。"""

    name = "psutil"

    def read(self, metric: str) -> float | None:
        if metric == "os.cpu.percent":
            return float(psutil.cpu_percent(interval=None))
        if metric == "os.cpu.load1":
            try:
                return float(psutil.getloadavg()[0])
            except (AttributeError, OSError):
                return None
        if metric == "os.io.wait_percent":
            times = psutil.cpu_times_percent(interval=None)
            return float(getattr(times, "iowait", 0.0))
        if metric == "os.disk.read_bytes":
            counters = psutil.disk_io_counters()
            return None if counters is None else float(counters.read_bytes)
        if metric == "os.disk.write_bytes":
            counters = psutil.disk_io_counters()
            return None if counters is None else float(counters.write_bytes)
        return None

