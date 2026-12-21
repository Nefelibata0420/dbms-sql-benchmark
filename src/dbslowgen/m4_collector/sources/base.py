"""采集源协议。"""

from typing import Protocol


class MetricSource(Protocol):
    name: str

    def read(self, metric: str) -> float | None:
        ...
