from dataclasses import dataclass, replace
from typing import Any
from dbslowgen.common.ids import stable_id
from dbslowgen.contracts.mechanism import MechanismSpec
from dbslowgen.contracts.sample import Sample, SqlUnit
from dbslowgen.m1_env_prepare.handlers.base import Fixture, MechanismHandler
from dbslowgen.m2_generator.strategies import GridSearchStrategy, SearchStrategy


@dataclass
class GenerationResult:
    """M2 输出的稳定结果，供 M3 和 API 适配器使用。"""

    gen_id: str
    mechanism_id: str
    params: dict[str, Any]
    baseline_units: list[SqlUnit]
    target_units: list[SqlUnit]

class Generator:
    def __init__(self, strategy: SearchStrategy | None = None):
        self.strategy = strategy or GridSearchStrategy()
        self.history: dict[str, list[dict[str, Any]]] = {}

    def propose(self, mechanism: MechanismSpec) -> dict[str, Any]:
        history = self.history.setdefault(mechanism.mechanism_id, [])
        params = self.strategy.propose(mechanism, history)
        history.append(dict(params))
        return params

    def generate_units(
        self,
        sample: Sample,
        handler: MechanismHandler,
        fixture: Fixture,
    ) -> tuple[list[SqlUnit], list[SqlUnit]]:
        """根据已确定参数生成 baseline 和 target SQL 单元。"""

        baseline = self._mark_units(handler.baseline_units(sample.sample_id, sample.params, fixture))
        target = self._mark_units(handler.target_units(sample.sample_id, sample.params, fixture))
        return baseline, target

    @staticmethod
    def _mark_units(units: list[SqlUnit]) -> list[SqlUnit]:
        """为执行器和审计记录加入稳定角色标记，内容是 SQL 注释。"""

        return [
            replace(
                unit,
                sql_text=(
                    f"/* dbslowgen-role={unit.role.value} gen_id={unit.gen_id} */\n"
                    + unit.sql_text
                ),
            )
            for unit in units
        ]

    def generate(
        self,
        sample: Sample,
        handler: MechanismHandler,
        fixture: Fixture,
    ) -> GenerationResult:
        """生成一个样本的 baseline 和 target 单元。"""

        baseline, target = self.generate_units(sample, handler, fixture)
        gen_id = stable_id("gen", [sample.sample_id, sample.mechanism_id, sample.params])
        return GenerationResult(
            gen_id=gen_id,
            mechanism_id=sample.mechanism_id,
            params=dict(sample.params),
            baseline_units=baseline,
            target_units=target,
        )
