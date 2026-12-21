"""M1 环境与数据准备的统一入口。"""

from dataclasses import dataclass
from typing import Any, Callable

from dbslowgen.common.ids import stable_id
from dbslowgen.contracts.env import EnvSpec
from dbslowgen.contracts.sample import Sample
from dbslowgen.m1_env_prepare.handlers import get_handler
from dbslowgen.m1_env_prepare.handlers.base import Fixture


@dataclass
class PreparedEnvironment:
    """单个样本对应的实验对象和状态指纹。"""

    fixture: Fixture
    state_hash: str
    setup_notes: list[str]
    setup_completed: bool = False
    setup_statements_executed: int = 0


class EnvironmentPreparer:
    """调用机理 handler 准备数据库对象。"""

    def __init__(self, env: EnvSpec, executor: Any | None = None):
        self.env = env
        self.executor = executor

    def prepare(self, sample: Sample) -> PreparedEnvironment:
        handler = get_handler(sample.mechanism_id)
        fixture = handler.setup(sample.params, sample.sample_id)
        # TODO: 将 PostgreSQL 版本、表统计、索引状态和数据校验摘要加入指纹。
        state_hash = stable_id("state", [
            self.env.env_id,
            self.env.host,
            self.env.port,
            self.env.dbname,
            sample.mechanism_id,
            sample.params,
            fixture.tables,
        ])
        notes: list[str] = []
        if self.executor is None:
            notes.append("TODO: 尚未连接 PostgreSQL，当前只生成确定性状态指纹")
            return PreparedEnvironment(fixture=fixture, state_hash=state_hash, setup_notes=notes)

        executed = 0
        try:
            for statement in fixture.setup_sql:
                self._execute(statement)
                executed += 1
        except Exception:
            notes.append(f"setup_sql 在第 {executed + 1} 条语句失败，已尝试清理已创建对象")
            self._execute_teardown(fixture, notes)
            raise

        notes.append(f"已执行 {executed} 条 setup_sql")
        return PreparedEnvironment(
            fixture=fixture,
            state_hash=state_hash,
            setup_notes=notes,
            setup_completed=True,
            setup_statements_executed=executed,
        )

    def cleanup(self, sample: Sample, prepared: PreparedEnvironment) -> None:
        handler = get_handler(sample.mechanism_id)
        if self.executor is None:
            handler.teardown(prepared.fixture)
            return
        notes: list[str] = []
        self._execute_teardown(prepared.fixture, notes)
        prepared.setup_notes.extend(notes)
        handler.teardown(prepared.fixture)

    def _execute(self, statement: str) -> Any:
        if hasattr(self.executor, "execute"):
            return self.executor.execute(statement)
        if callable(self.executor):
            return self.executor(statement)
        raise TypeError("executor 必须提供 execute(sql) 方法或可调用接口")

    def _execute_teardown(self, fixture: Fixture, notes: list[str]) -> None:
        succeeded = 0
        errors: list[str] = []
        for statement in fixture.teardown_sql:
            try:
                self._execute(statement)
                succeeded += 1
            except Exception as exc:
                errors.append(str(exc))
        notes.append(f"已执行 {succeeded}/{len(fixture.teardown_sql)} 条 teardown_sql")
        if errors:
            notes.append("teardown_sql 清理错误: " + " | ".join(errors))
