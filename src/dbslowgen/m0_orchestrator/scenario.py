from pathlib import Path
import os
from typing import Any

from dbslowgen.common.errors import ConfigError
from dbslowgen.common.paths import layout
from dbslowgen.common.yamlio import read_yaml
from dbslowgen.contracts.env import EnvSpec
from dbslowgen.contracts.mechanism import MechanismSpec, ParamSpec

def load_env(name: str) -> EnvSpec:
    data = read_yaml(layout().config / "env" / f"{name}.yaml")
    return EnvSpec(
        env_id=str(data.get("env_id", name)),
        host=os.getenv("DBSLOWGEN_PG_HOST", str(data.get("host", "127.0.0.1"))),
        port=int(os.getenv("DBSLOWGEN_PG_PORT", str(data.get("port", 5432)))),
        dbname=os.getenv("DBSLOWGEN_PG_DB", str(data.get("dbname", "dbslowgen"))),
        user=os.getenv("DBSLOWGEN_PG_USER", str(data.get("user", "postgres"))),
        password=os.getenv("DBSLOWGEN_PG_PASSWORD", str(data.get("password", ""))),
        knobs=dict(data.get("knobs", {})),
        container_limits=dict(data.get("container_limits", {})),
    )

def load_mechanism(name: str) -> MechanismSpec:
    data = read_yaml(layout().config / "mechanism" / f"{name}.yaml")
    params = {}
    for key, item in dict(data.get("param_space", {})).items():
        params[key] = ParamSpec(name=key, levels=list(item.get("levels", [])), intensity=bool(item.get("intensity", True)), description=str(item.get("description", "")))
    return MechanismSpec(mechanism_id=str(data["mechanism_id"]), title=str(data.get("title", data["mechanism_id"])), family=str(data.get("family", "unknown")), layer=str(data.get("layer", "unknown")), handler=str(data.get("handler", data["mechanism_id"])), param_space=params, expect_signals=list(data.get("expect_signals", [])), gate=dict(data.get("gate", {})), baseline_strategy=str(data.get("baseline_strategy", "self_no_contention")))

def load_mechanisms() -> dict[str, MechanismSpec]:
    result = {}
    for path in sorted(layout().config.joinpath("mechanism").glob("*.yaml")):
        spec = load_mechanism(path.stem)
        if spec.mechanism_id in result:
            raise ConfigError(f"机理重复: {spec.mechanism_id}")
        result[spec.mechanism_id] = spec
    return result

def load_scenario(name: str) -> dict[str, Any]:
    path = Path(name)
    if not path.exists():
        path = layout().config / "scenario" / f"{name}.yaml"
    data = read_yaml(path)
    data["scenario_id"] = str(data.get("scenario_id", path.stem))
    return data
