import os

import pytest

from dbslowgen.contracts.env import EnvSpec
from dbslowgen.m3_execution.database import PostgresExecutor


def test_postgres_select_one_when_database_is_available():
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
    try:
        assert executor.execute("SELECT 1") >= 0
    finally:
        executor.close()
