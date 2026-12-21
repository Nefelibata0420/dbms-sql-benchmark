from dataclasses import dataclass, field
from typing import Any

@dataclass
class ParamSpec:
    name: str
    levels: list[Any] = field(default_factory=list)
    intensity: bool = True
    description: str = ""

@dataclass
class MechanismSpec:
    mechanism_id: str
    title: str
    family: str
    layer: str
    handler: str
    param_space: dict[str, ParamSpec] = field(default_factory=dict)
    expect_signals: list[dict[str, Any]] = field(default_factory=list)
    gate: dict[str, Any] = field(default_factory=dict)
    baseline_strategy: str = "self_no_contention"
