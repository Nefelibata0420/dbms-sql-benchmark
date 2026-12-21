"""Prometheus、PostgreSQL 和操作系统补充采集源。"""

from dbslowgen.m4_collector.sources.base import MetricSource
from dbslowgen.m4_collector.sources.prometheus import PrometheusSource
from dbslowgen.m4_collector.sources.pg_stat import PostgresStatSource
from dbslowgen.m4_collector.sources.pg_stat_statements import PgStatStatementsSource
from dbslowgen.m4_collector.sources.os_psutil import PsutilSource

__all__ = ["MetricSource", "PrometheusSource", "PostgresStatSource", "PgStatStatementsSource", "PsutilSource"]
