from dataclasses import dataclass, field

@dataclass
class MechanismLabel:
    sample_id: str
    expected_mechanism: str
    baseline_latency_ms: float | None = None
    observed_latency_ms: float | None = None
    latency_ratio: float | None = None
    slow_grade: str = "none"
    verdict: str = "pending"
    matched_mechanisms: list[str] = field(default_factory=list)
    evidence: dict[str, object] = field(default_factory=dict)
