from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

class SqlRole(StrEnum):
    WARMUP = "warmup"
    BASELINE = "baseline"
    TARGET = "target"

@dataclass
class SqlUnit:
    gen_id: str
    sql_text: str
    mechanism_id: str
    role: SqlRole
    params: dict[str, Any] = field(default_factory=dict)

@dataclass
class Sample:
    sample_id: str
    scenario_id: str
    env_id: str
    mechanism_id: str
    params: dict[str, Any] = field(default_factory=dict)
    target_band: str = "weak"
    status: str = "planned"
    phase: str = "planned"
    state_hash: str | None = None
    baseline_latency_ms: float | None = None
    observed_latency_ms: float | None = None
    latency_ratio: float | None = None
    slow_grade: str = "none"
    verdict: str = "pending"
