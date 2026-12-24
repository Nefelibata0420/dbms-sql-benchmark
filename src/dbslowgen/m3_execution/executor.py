from dataclasses import asdict, dataclass, field
from time import sleep
from time import perf_counter
from typing import Any, Callable

from dbslowgen.contracts.sample import SqlRole, SqlUnit

@dataclass
class ExecutionEntry:
    gen_id: str
    role: SqlRole
    attempt: int
    latency_ms: float | None
    error: str | None = None
    phase: str = "target"

@dataclass
class ExecutionLog:
    sample_id: str
    entries: list[ExecutionEntry] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    windows: list[dict[str, Any]] = field(default_factory=list)
    actor_reports: list[dict[str, Any]] = field(default_factory=list)

class Executor:
    """执行 baseline 和 target，并逐条记录客户端 Latency。"""

    def __init__(self, execute_sql: Callable[[str], float] | None = None):
        self.execute_sql = execute_sql

    def run(
        self,
        sample_id: str,
        baseline_units: list[SqlUnit],
        target_units: list[SqlUnit],
        n_baseline: int = 5,
        n_target: int = 5,
        warmup_units: list[SqlUnit] | None = None,
        actor_controller: Any | None = None,
        actors: list[Any] | None = None,
        phase_callback: Callable[[str], None] | None = None,
        inject_duration_s: float = 0.0,
    ) -> ExecutionLog:
        log = ExecutionLog(sample_id)
        if warmup_units:
            self._run_units(log, SqlRole.WARMUP, warmup_units, 1, "warmup")
            log.windows.append({"phase": "warmup", "status": "completed"})
            if phase_callback:
                phase_callback("warmup")

        self._run_units(log, SqlRole.BASELINE, baseline_units, n_baseline, "baseline")
        log.windows.append({"phase": "baseline", "status": "completed"})
        if phase_callback:
            phase_callback("baseline")

        actors_started = False
        if actor_controller is not None and actors:
            reports = actor_controller.start_all(actors)
            log.actor_reports.extend(asdict(report) if hasattr(report, "__dataclass_fields__") else report.__dict__ for report in reports)
            actors_started = True
        if phase_callback:
            phase_callback("inject")

        try:
            self._run_units(log, SqlRole.TARGET, target_units, n_target, "target")
            log.windows.append({"phase": "target", "status": "completed"})
            if phase_callback:
                phase_callback("target")
            if actors_started and inject_duration_s > 0:
                sleep(inject_duration_s)
        finally:
            if actors_started and actor_controller is not None and actors:
                reports = actor_controller.stop_all(actors)
                log.actor_reports.extend(asdict(report) if hasattr(report, "__dataclass_fields__") else report.__dict__ for report in reports)
            if phase_callback:
                phase_callback("recover")
            if actors_started:
                log.windows.append({"phase": "recover", "status": "started"})
        return log

    def _run_units(self, log: ExecutionLog, role: SqlRole, units: list[SqlUnit], rounds: int, phase: str) -> None:
        for attempt in range(rounds):
            for unit in units:
                started = perf_counter()
                try:
                    latency = self.execute_sql(unit.sql_text) if self.execute_sql else None
                    if latency is None:
                        latency = (perf_counter() - started) * 1000.0
                    log.entries.append(ExecutionEntry(unit.gen_id, role, attempt, float(latency), phase=phase))
                except Exception as exc:
                    log.entries.append(ExecutionEntry(unit.gen_id, role, attempt, (perf_counter() - started) * 1000.0, str(exc), phase))
