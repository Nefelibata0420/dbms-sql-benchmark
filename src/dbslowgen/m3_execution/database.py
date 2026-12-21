"""PostgreSQL 执行适配器。

该模块只负责连接、健康检查和单条 SQL 的客户端计时。异常构造、Actor
生命周期和实验窗口仍由 M1/M3 上层控制。
"""

from dataclasses import dataclass
from time import perf_counter

import psycopg

from dbslowgen.contracts.env import EnvSpec


@dataclass
class SqlExecutionResult:
    latency_ms: float
    rowcount: int | None = None


class PostgresExecutor:
    """使用 Psycopg 3 执行 PostgreSQL SQL。"""

    def __init__(self, env: EnvSpec):
        self.env = env
        self.conn: psycopg.Connection | None = None

    def connect(self) -> None:
        if self.conn is None or self.conn.closed:
            self.conn = psycopg.connect(
                host=self.env.host,
                port=self.env.port,
                dbname=self.env.dbname,
                user=self.env.user,
                password=self.env.password,
            )

    def health(self) -> bool:
        try:
            self.connect()
            with self.conn.cursor() as cursor:
                cursor.execute("SELECT 1")
                return cursor.fetchone()[0] == 1
        except psycopg.Error:
            return False

    def execute(self, sql_text: str) -> float:
        self.connect()
        started = perf_counter()
        try:
            with self.conn.cursor() as cursor:
                cursor.execute(sql_text)
                cursor.fetchall() if cursor.description else None
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise
        return (perf_counter() - started) * 1000.0

    def close(self) -> None:
        if self.conn is not None and not self.conn.closed:
            self.conn.close()
            self.conn = None
