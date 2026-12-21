import os
import threading
import time

import psycopg
import pytest

from dbslowgen.contracts.actor import Actor, ActorKind
from dbslowgen.contracts.env import EnvSpec
from dbslowgen.m3_execution.actors import PostgresActorRunner, ProcessActorRunner


def _env() -> EnvSpec:
    return EnvSpec(
        env_id="docker_pg",
        host=os.getenv("DBSLOWGEN_PG_HOST", "127.0.0.1"),
        port=int(os.getenv("DBSLOWGEN_PG_PORT", "5432")),
        dbname=os.getenv("DBSLOWGEN_PG_DB", "dbslowgen"),
        user=os.getenv("DBSLOWGEN_PG_USER", "postgres"),
        password=os.getenv("DBSLOWGEN_PG_PASSWORD", "postgres"),
    )


def test_cpu_process_actor_starts_and_stops():
    actor = Actor("cpu-test", ActorKind.CPU_WORKER, n_workers=2, duty_cycle=0.25)
    runner = ProcessActorRunner(stop_timeout=2.0)

    started = runner.start(actor)
    try:
        assert started.started is True
        assert started.status == "running"
        assert started.worker_count == 2
        assert len(started.pids) == 2
    finally:
        stopped = runner.stop(actor)

    assert stopped.stopped is True
    assert stopped.status == "stopped"


def test_sql_session_actor_holds_lock_until_stopped():
    env = _env()
    try:
        connection = psycopg.connect(
            host=env.host,
            port=env.port,
            dbname=env.dbname,
            user=env.user,
            password=env.password,
            connect_timeout=2,
        )
    except psycopg.OperationalError:
        pytest.skip("PostgreSQL integration target is unavailable")
    try:
        with connection.cursor() as cursor:
            cursor.execute("DROP TABLE IF EXISTS dbslowgen_actor_lock_test")
            cursor.execute("CREATE TABLE dbslowgen_actor_lock_test (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
            cursor.execute("INSERT INTO dbslowgen_actor_lock_test VALUES (1, 'before')")
        connection.commit()
    except psycopg.Error:
        connection.close()
        pytest.skip("PostgreSQL integration target is unavailable")

    actor = Actor(
        "lock-test",
        ActorKind.SQL_SESSION,
        statements=["BEGIN", "SELECT id FROM dbslowgen_actor_lock_test WHERE id = 1 FOR UPDATE"],
        hold_ms=5000,
        release_sql="ROLLBACK",
    )
    runner = PostgresActorRunner(env, connect_timeout=2.0, stop_timeout=2.0)
    try:
        started = runner.start(actor)
        assert started.started is True
        assert started.connection_count == 1

        result: dict[str, object] = {}

        def update_row() -> None:
            target = psycopg.connect(
                host=env.host,
                port=env.port,
                dbname=env.dbname,
                user=env.user,
                password=env.password,
                connect_timeout=2,
            )
            try:
                with target.cursor() as cursor:
                    cursor.execute("SET statement_timeout = 5000")
                    started_at = time.monotonic()
                    cursor.execute("UPDATE dbslowgen_actor_lock_test SET payload = 'after' WHERE id = 1")
                    result["waited"] = time.monotonic() - started_at
                target.commit()
            except Exception as exc:
                result["error"] = exc
                target.rollback()
            finally:
                target.close()

        worker = threading.Thread(target=update_row, daemon=True)
        worker.start()
        time.sleep(0.3)
        assert worker.is_alive(), "目标更新没有被锁持有会话阻塞"

        stopped = runner.stop(actor)
        worker.join(timeout=3.0)
        assert stopped.stopped is True
        assert not worker.is_alive()
        assert "error" not in result
        assert float(result["waited"]) >= 0.2
    finally:
        runner.stop(actor)
        with connection.cursor() as cursor:
            cursor.execute("DROP TABLE IF EXISTS dbslowgen_actor_lock_test")
        connection.commit()
        connection.close()

