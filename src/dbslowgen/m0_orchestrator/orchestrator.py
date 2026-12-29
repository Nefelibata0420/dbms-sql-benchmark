from typing import Any

from dbslowgen.common.errors import ConfigError
from dbslowgen.common.ids import stable_id
from dbslowgen.contracts.env import EnvSpec
from dbslowgen.contracts.mechanism import MechanismSpec
from dbslowgen.contracts.sample import Sample

class Orchestrator:
    """根据场景配置生成确定性的 Sample 计划。"""

    def __init__(self, scenario: dict[str, Any], env: EnvSpec, mechanisms: dict[str, MechanismSpec]):
        self.scenario = scenario
        self.env = env
        self.mechanisms = mechanisms

    def plan(self) -> list[Sample]:
        errors = validate_scenario(self.scenario, self.mechanisms)
        if errors:
            raise ConfigError("场景校验失败: " + "; ".join(errors))

        samples = []
        for task in self.scenario.get("mechanisms", []):
            if not task.get("enabled", True):
                continue
            mechanism_id = str(task["id"])
            spec = self.mechanisms[mechanism_id]
            requested_levels = task.get("levels")
            repeats = int(task.get("repeats", self.scenario.get("repeats", 1)))
            count = int(task.get("budget", self.scenario.get("samples_per_mechanism", 1)))
            target_band = str(task.get("target_band", self.scenario.get("target_band", "weak")))
            for repeat in range(repeats):
                for index in range(count):
                    level_index = self._level_index(requested_levels, index, count, spec)
                    params = self._params_at(spec, level_index)
                    params.update(dict(self.scenario.get("fixture", {})))
                    params.update(dict(task.get("params", {})))
                    sample_id = stable_id("sample", [
                        self.scenario["scenario_id"], self.env.env_id, mechanism_id,
                        params, repeat, index,
                    ])
                    samples.append(Sample(
                        sample_id=sample_id,
                        scenario_id=self.scenario["scenario_id"],
                        env_id=self.env.env_id,
                        mechanism_id=mechanism_id,
                        params=params,
                        target_band=target_band,
                    ))
        return samples

    @staticmethod
    def _level_index(requested_levels: Any, index: int, count: int, spec: MechanismSpec) -> int:
        if isinstance(requested_levels, list) and requested_levels:
            return int(requested_levels[index % len(requested_levels)])
        max_levels = [len(param.levels) for param in spec.param_space.values() if param.levels]
        max_level = max(max_levels, default=1)
        return index % max_level

    @staticmethod
    def _params_at(spec: MechanismSpec, index: int) -> dict[str, Any]:
        return {name: values.levels[index % len(values.levels)] for name, values in spec.param_space.items() if values.levels}


def validate_scenario(scenario: dict[str, Any], mechanisms: dict[str, MechanismSpec]) -> list[str]:
    """检查场景是否可以展开为实验计划。"""

    errors: list[str] = []
    if not scenario.get("scenario_id"):
        errors.append("缺少 scenario_id")
    tasks = scenario.get("mechanisms")
    if not isinstance(tasks, list) or not tasks:
        errors.append("mechanisms 必须是非空列表")
        return errors

    default_count = scenario.get("samples_per_mechanism", 1)
    if not isinstance(default_count, int) or default_count < 1:
        errors.append("samples_per_mechanism 必须是正整数")

    for index, task in enumerate(tasks):
        if not isinstance(task, dict):
            errors.append(f"mechanisms[{index}] 必须是对象")
            continue
        mechanism_id = str(task.get("id", ""))
        if mechanism_id not in mechanisms:
            errors.append(f"mechanisms[{index}] 未注册机理: {mechanism_id}")
            continue
        count = task.get("budget", default_count)
        repeats = task.get("repeats", scenario.get("repeats", 1))
        if not isinstance(count, int) or count < 1:
            errors.append(f"{mechanism_id} 的 budget 必须是正整数")
        if not isinstance(repeats, int) or repeats < 1:
            errors.append(f"{mechanism_id} 的 repeats 必须是正整数")
        levels = task.get("levels")
        if levels is not None:
            if not isinstance(levels, list) or not levels:
                errors.append(f"{mechanism_id} 的 levels 必须是非空列表")
            elif any(not isinstance(level, int) or level < 0 for level in levels):
                errors.append(f"{mechanism_id} 的 levels 必须是非负整数")
        custom_params = task.get("params", {})
        if custom_params is not None and not isinstance(custom_params, dict):
            errors.append(f"{mechanism_id} 的 params 必须是对象")
        fixture = scenario.get("fixture", {})
        if fixture is not None and not isinstance(fixture, dict):
            errors.append("fixture 必须是对象")
    return errors
