from typing import Any, Protocol

from dbslowgen.contracts.mechanism import MechanismSpec

class SearchStrategy(Protocol):
    def propose(self, mechanism: MechanismSpec, history: list[dict[str, Any]]) -> dict[str, Any]: ...

class GridSearchStrategy:
    def propose(self, mechanism: MechanismSpec, history: list[dict[str, Any]]) -> dict[str, Any]:
        index = len(history)
        proposal: dict[str, Any] = {}
        for name, spec in mechanism.param_space.items():
            if not spec.levels:
                continue
            proposal[name] = spec.levels[index % len(spec.levels)]
        return proposal

class FeedbackSearchStrategy(GridSearchStrategy):
    """第一版沿用参数扫描，保留基于 label 的反馈调整 TODO。"""

    def propose(self, mechanism: MechanismSpec, history: list[dict[str, Any]]) -> dict[str, Any]:
        # TODO: 根据 latency_ratio 与目标档位误差调整 intensity 参数。
        return super().propose(mechanism, history)
