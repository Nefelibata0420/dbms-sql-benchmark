from dataclasses import dataclass, field
from enum import StrEnum

class ActorKind(StrEnum):
    SQL_SESSION = "sql_session"
    CPU_WORKER = "cpu_worker"
    IO_WORKER = "io_worker"
    SUBPROCESS = "subprocess"

@dataclass
class Actor:
    actor_id: str
    kind: ActorKind
    statements: list[str] = field(default_factory=list)
    n_workers: int = 0
    duty_cycle: float = 1.0
    hold_ms: int = 0
    release_sql: str | None = None
    command: list[str] = field(default_factory=list)
    stop_at: str = "inject_end"
    note: str = ""
