from abc import ABC
from dataclasses import dataclass, field
from typing import Any

from dbslowgen.contracts.actor import Actor
from dbslowgen.contracts.sample import SqlRole, SqlUnit

@dataclass
class Fixture:
    mechanism_id: str
    params: dict[str, Any] = field(default_factory=dict)
    tables: list[str] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)
    setup_sql: list[str] = field(default_factory=list)
    teardown_sql: list[str] = field(default_factory=list)

class MechanismHandler(ABC):
    """机理插件基类。具体 SQL 构造保留 TODO。"""

    mechanism_id = "base"

    def __init__(self, mechanism_id: str | None = None):
        if mechanism_id:
            self.mechanism_id = mechanism_id

    def setup(self, params: dict[str, Any], sample_id: str | None = None) -> Fixture:
        return Fixture(self.mechanism_id, dict(params))

    def target_units(self, sample_id: str, params: dict[str, Any], fixture: Fixture) -> list[SqlUnit]:
        return [self._unit(sample_id, "target", SqlRole.TARGET, params)]

    def baseline_units(self, sample_id: str, params: dict[str, Any], fixture: Fixture) -> list[SqlUnit]:
        return [self._unit(sample_id, "baseline", SqlRole.BASELINE, params)]

    def actors(self, params: dict[str, Any], fixture: Fixture) -> list[Actor]:
        return []

    def teardown(self, fixture: Fixture) -> None:
        # TODO: 删除实验表、索引、序列和其他临时对象。
        return None

    def _unit(self, sample_id: str, suffix: str, role: SqlRole, params: dict[str, Any]) -> SqlUnit:
        return SqlUnit(gen_id=f"{sample_id}-{suffix}", sql_text=f"/* {self.mechanism_id}:{suffix} */ SELECT 1", mechanism_id=self.mechanism_id, role=role, params=dict(params))
    def search_parameters(self, params: dict[str, Any]) -> dict[str, Any]:
        """为反馈搜索保留统一扩展点。"""
        return dict(params)
