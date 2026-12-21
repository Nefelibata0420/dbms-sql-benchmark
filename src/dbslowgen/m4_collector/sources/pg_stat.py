"""PostgreSQL 统计视图补充采集源。"""

from __future__ import annotations

from typing import Any

import psycopg

from dbslowgen.contracts.env import EnvSpec


QUERIES = {
    "pg.seq_scan": "SELECT COALESCE(SUM(seq_scan), 0) FROM pg_stat_user_tables",
    "pg.seq_tup_read": "SELECT COALESCE(SUM(seq_tup_read), 0) FROM pg_stat_user_tables",
    "pg.idx_scan": "SELECT COALESCE(SUM(idx_scan), 0) FROM pg_stat_user_tables",
    "pg.dead_tuples": "SELECT COALESCE(SUM(n_dead_tup), 0) FROM pg_stat_user_tables",
    "pg.live_tuples": "SELECT COALESCE(SUM(n_live_tup), 0) FROM pg_stat_user_tables",
    "pg.table_size_bytes": "SELECT COALESCE(SUM(pg_total_relation_size(relid)), 0) FROM pg_stat_user_tables",
    "pg.index_size_bytes": "SELECT COALESCE(SUM(pg_indexes_size(relid)), 0) FROM pg_stat_user_tables",
    "pg.lock_waits": "SELECT COUNT(*) FROM pg_locks WHERE NOT granted",
    "pg.wait_event_locks": "SELECT COUNT(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock'",
    "pg.active_sessions": "SELECT COUNT(*) FROM pg_stat_activity WHERE state = 'active'",
    "pg.buffers_hit_ratio": "SELECT COALESCE(SUM(blks_hit)::double precision / NULLIF(SUM(blks_hit + blks_read), 0), 0) FROM pg_stat_database",
}


class PostgresStatSource:
    """读取 PostgreSQL 内置统计视图，作为 Prometheus 的数据库侧后备通道。"""

    name = "pg_stat"

    def __init__(self, env: EnvSpec, connect_timeout: float = 2.0):
        self.env = env
        self.connect_timeout = connect_timeout
        self.conn: psycopg.Connection[Any] | None = None

    def _connect(self) -> None:
        if self.conn is None or self.conn.closed:
            self.conn = psycopg.connect(
                host=self.env.host,
                port=self.env.port,
                dbname=self.env.dbname,
                user=self.env.user,
                password=self.env.password,
                connect_timeout=self.connect_timeout,
            )

    def read(self, metric: str) -> float | None:
        query = QUERIES.get(metric)
        if query is None:
            return None
        self._connect()
        try:
            with self.conn.cursor() as cursor:
                cursor.execute(query)
                value = cursor.fetchone()[0]
            self.conn.commit()
            return None if value is None else float(value)
        except Exception:
            self.close()
            raise

    def close(self) -> None:
        if self.conn is not None and not self.conn.closed:
            self.conn.close()
        self.conn = None
