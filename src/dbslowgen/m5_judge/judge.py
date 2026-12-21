from statistics import median
from typing import Iterable
from dbslowgen.contracts.label import MechanismLabel
from dbslowgen.contracts.metrics import MetricPoint
from dbslowgen.contracts.sample import SqlRole
from dbslowgen.m3_execution.executor import ExecutionLog


def judge(
    log: ExecutionLog,
    expected_mechanism: str,
    metrics: Iterable[MetricPoint] | None = None,
    required_signals: Iterable[str] | None = None,
) -> MechanismLabel:
    """根据 Latency 和可选机理信号生成标签。

    Latency 是主证据。只有当调用方明确提供 required_signals 时，
    才会把指标信号作为确认 Gate。指标 unavailable 会写入 evidence。
    """

    baseline = [e.latency_ms for e in log.entries if e.role == SqlRole.BASELINE and e.error is None and e.latency_ms is not None]
    target = [e.latency_ms for e in log.entries if e.role == SqlRole.TARGET and e.error is None and e.latency_ms is not None]
    baseline_latency = median(baseline) if baseline else None
    observed_latency = median(target) if target else None
    ratio = observed_latency / baseline_latency if baseline_latency and observed_latency is not None else None
    grade = "none" if ratio is None or ratio < 1.5 else "weak" if ratio < 10 else "medium" if ratio < 20 else "strong"
    latency_ok = ratio is not None and ratio >= 1.5
    points = list(metrics or [])
    available_metrics = {point.metric for point in points if point.availability == "available" and point.value is not None}
    required = set(required_signals or [])
    signal_ok = required.issubset(available_metrics) if required else True
    verdict = "confirmed" if latency_ok and signal_ok else "invalid"
    evidence = {
        "latency": {
            "baseline_count": len(baseline),
            "target_count": len(target),
            "threshold_ratio": 1.5,
            "passed": latency_ok,
        },
        "signals": {
            "required": sorted(required),
            "available": sorted(available_metrics),
            "missing": sorted(required - available_metrics),
            "gate_applied": bool(required),
            "passed": signal_ok,
        },
        "windows": list(log.windows),
        "actor_reports": list(log.actor_reports),
    }
    return MechanismLabel(
        log.sample_id,
        expected_mechanism,
        baseline_latency,
        observed_latency,
        ratio,
        grade,
        verdict,
        [expected_mechanism] if verdict == "confirmed" else [],
        evidence,
    )
