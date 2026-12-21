import os

import pytest

from dbslowgen.contracts.env import EnvSpec
from dbslowgen.contracts.sample import Sample
from dbslowgen.m1_env_prepare.handlers import get_handler
from dbslowgen.m1_env_prepare.preparer import EnvironmentPreparer
from dbslowgen.m3_execution.database import PostgresExecutor
from dbslowgen.m2_generator.generator import Generator


def test_missing_index_handler_sql_runs_on_postgres():
    env = EnvSpec(
        env_id="docker_pg",
        host=os.getenv("DBSLOWGEN_PG_HOST", "127.0.0.1"),
        port=int(os.getenv("DBSLOWGEN_PG_PORT", "5432")),
        dbname=os.getenv("DBSLOWGEN_PG_DB", "dbslowgen"),
        user=os.getenv("DBSLOWGEN_PG_USER", "postgres"),
        password=os.getenv("DBSLOWGEN_PG_PASSWORD", "postgres"),
    )
    executor = PostgresExecutor(env)
    if not executor.health():
        executor.close()
        pytest.skip("PostgreSQL integration target is unavailable")

    sample = Sample("integration-missing-index", "integration", env.env_id, "missing_index", {"rows": 100, "selectivity": 0.1})
    preparer = EnvironmentPreparer(env)
    prepared = preparer.prepare(sample)
    handler = get_handler(sample.mechanism_id)
    generated = Generator().generate(sample, handler, prepared.fixture)
    try:
        for statement in prepared.fixture.setup_sql:
            executor.execute(statement)
        assert executor.execute(generated.baseline_units[0].sql_text) >= 0
        assert executor.execute(generated.target_units[0].sql_text) >= 0
    finally:
        for statement in prepared.fixture.teardown_sql:
            executor.execute(statement)
        executor.close()
