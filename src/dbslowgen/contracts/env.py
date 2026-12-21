from dataclasses import dataclass, field

@dataclass
class EnvSpec:
    env_id: str
    host: str = "127.0.0.1"
    port: int = 5432
    dbname: str = "dbslowgen"
    user: str = "postgres"
    password: str = ""
    knobs: dict[str, object] = field(default_factory=dict)
    container_limits: dict[str, object] = field(default_factory=dict)
