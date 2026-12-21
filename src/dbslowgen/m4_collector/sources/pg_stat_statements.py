"""pg_stat_statements 补充采集源。"""


class PgStatStatementsSource:
    name = "pg_stat_statements"

    def read(self, metric: str) -> float | None:
        # TODO: 读取 SQL 级执行次数、总耗时和行数等证据。
        return None
