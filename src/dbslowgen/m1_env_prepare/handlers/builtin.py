"""六种慢化机理的 M1 Handler。"""

from typing import Any

from dbslowgen.contracts.actor import Actor, ActorKind
from dbslowgen.contracts.sample import SqlRole, SqlUnit
from dbslowgen.m1_env_prepare.handlers import register
from dbslowgen.m1_env_prepare.handlers.base import Fixture, MechanismHandler


def _int(params: dict[str, Any], name: str, default: int) -> int:
    return max(1, int(params.get(name, default)))


def _table_name(mechanism_id: str, sample_id: str | None, params: dict[str, Any] | None = None) -> str:
    params = params or {}
    suffix = "shared" if not sample_id else "".join(char for char in sample_id if char.isalnum())[-12:]
    prefix = str(params.get("table_prefix", "dbslowgen"))
    return f"{prefix}_{mechanism_id}_{suffix or 'shared'}"


def _table_sql(table: str, rows: int, payload_bytes: int = 128, category_modulus: int = 100) -> str:
    return f"""CREATE TABLE IF NOT EXISTS \"{table}\" (
        id BIGINT PRIMARY KEY,
        category INTEGER NOT NULL,
        payload TEXT NOT NULL
    );
    INSERT INTO \"{table}\" (id, category, payload)
    SELECT value, (value % {category_modulus}), repeat('x', {payload_bytes})
    FROM generate_series(1, {rows}) AS values(value)
    ON CONFLICT (id) DO NOTHING;"""


class _SqlHandler(MechanismHandler):
    def _fixture(self, params: dict[str, Any], sample_id: str | None, rows: int = 10000) -> Fixture:
        table = _table_name(self.mechanism_id, sample_id, params)
        payload_bytes = _int(params, "payload_bytes", 128)
        category_modulus = _int(params, "category_modulus", 100)
        setup_sql = [_table_sql(table, rows, payload_bytes, category_modulus)]
        if params.get("initial_sql"):
            setup_sql.append(str(params["initial_sql"]))
        teardown_sql = [f'DROP TABLE IF EXISTS "{table}" CASCADE;']
        if params.get("cleanup_sql"):
            teardown_sql.append(str(params["cleanup_sql"]))
        return Fixture(
            mechanism_id=self.mechanism_id,
            params=dict(params),
            tables=[table],
            extra={"table_name": table},
            setup_sql=setup_sql,
            teardown_sql=teardown_sql,
        )

    @staticmethod
    def _table(fixture: Fixture) -> str:
        return str(fixture.extra["table_name"])

    def setup(self, params: dict[str, Any], sample_id: str | None = None) -> Fixture:
        return self._fixture(params, sample_id)


@register
class MissingIndexHandler(_SqlHandler):
    mechanism_id = "missing_index"

    def setup(self, params: dict[str, Any], sample_id: str | None = None) -> Fixture:
        fixture = self._fixture(params, sample_id, _int(params, "rows", 10000))
        table = self._table(fixture)
        fixture.setup_sql.append(f'CREATE INDEX IF NOT EXISTS "{table}_category_idx" ON "{table}" (category);')
        fixture.teardown_sql.insert(0, f'DROP INDEX IF EXISTS "{table}_category_idx";')
        return fixture

    def baseline_units(self, sample_id: str, params: dict[str, Any], fixture: Fixture) -> list[SqlUnit]:
        table = self._table(fixture)
        sql = f'SELECT count(*) FROM "{table}" WHERE category = 7;'
        return [SqlUnit(f"{sample_id}-baseline", sql, self.mechanism_id, SqlRole.BASELINE, dict(params))]

    def target_units(self, sample_id: str, params: dict[str, Any], fixture: Fixture) -> list[SqlUnit]:
        table = self._table(fixture)
        sql = f'SET LOCAL enable_indexscan = off; SET LOCAL enable_bitmapscan = off; SELECT count(*) FROM "{table}" WHERE category = 7;'
        return [SqlUnit(f"{sample_id}-target", sql, self.mechanism_id, SqlRole.TARGET, dict(params))]


@register
class TooManyIndexesHandler(_SqlHandler):
    mechanism_id = "too_many_indexes"

    def setup(self, params: dict[str, Any], sample_id: str | None = None) -> Fixture:
        fixture = self._fixture(params, sample_id, _int(params, "batch_rows", 10000))
        table = self._table(fixture)
        n_indexes = _int(params, "n_indexes", 1)
        fixture.teardown_sql[0:0] = [f'DROP INDEX IF EXISTS "{table}_redundant_{index}";' for index in range(n_indexes)]
        fixture.extra["redundant_indexes"] = n_indexes
        return fixture

    def baseline_units(self, sample_id: str, params: dict[str, Any], fixture: Fixture) -> list[SqlUnit]:
        table = self._table(fixture)
        sql = f'SELECT count(*) FROM "{table}" WHERE id <= {_int(params, "batch_rows", 100)};'
        return [SqlUnit(f"{sample_id}-baseline", sql, self.mechanism_id, SqlRole.BASELINE, dict(params))]

    def target_units(self, sample_id: str, params: dict[str, Any], fixture: Fixture) -> list[SqlUnit]:
        table = self._table(fixture)
        n_indexes = int(fixture.extra.get("redundant_indexes", _int(params, "n_indexes", 1)))
        create_indexes = " ".join(
            f'CREATE INDEX IF NOT EXISTS "{table}_redundant_{index}" ON "{table}" (category);'
            for index in range(n_indexes)
        )
        sql = f'{create_indexes} INSERT INTO "{table}" (id, category, payload) VALUES ((SELECT COALESCE(max(id), 0) + 1 FROM "{table}"), 7, repeat(\'y\', 128));'
        return [SqlUnit(f"{sample_id}-target", sql, self.mechanism_id, SqlRole.TARGET, dict(params))]


@register
class CpuContentionHandler(_SqlHandler):
    mechanism_id = "cpu_contention"

    def baseline_units(self, sample_id: str, params: dict[str, Any], fixture: Fixture) -> list[SqlUnit]:
        table = self._table(fixture)
        return [SqlUnit(f"{sample_id}-baseline", f'SELECT count(*) FROM "{table}";', self.mechanism_id, SqlRole.BASELINE, dict(params))]

    def target_units(self, sample_id: str, params: dict[str, Any], fixture: Fixture) -> list[SqlUnit]:
        table = self._table(fixture)
        sql = f'SELECT count(*) FROM "{table}" CROSS JOIN LATERAL generate_series(1, 20) AS cpu(i);'
        return [SqlUnit(f"{sample_id}-target", sql, self.mechanism_id, SqlRole.TARGET, dict(params))]

    def actors(self, params: dict[str, Any], fixture: Fixture) -> list[Actor]:
        return [Actor(
            actor_id="cpu-workers",
            kind=ActorKind.CPU_WORKER,
            n_workers=_int(params, "n_workers", 1),
            duty_cycle=float(params.get("duty_cycle", 1.0)),
            statements=["SELECT sum(i * i) FROM generate_series(1, 1000000) AS cpu(i);"],
        )]


@register
class IoContentionHandler(_SqlHandler):
    mechanism_id = "io_contention"

    def setup(self, params: dict[str, Any], sample_id: str | None = None) -> Fixture:
        batch_rows = _int(params, "batch_rows", 100)
        fixture = self._fixture(params, sample_id, max(10000, batch_rows * 2))
        fixture.extra["target_rows"] = batch_rows
        return fixture

    def baseline_units(self, sample_id: str, params: dict[str, Any], fixture: Fixture) -> list[SqlUnit]:
        table = self._table(fixture)
        return [SqlUnit(f"{sample_id}-baseline", f'SELECT count(*) FROM "{table}";', self.mechanism_id, SqlRole.BASELINE, dict(params))]

    def target_units(self, sample_id: str, params: dict[str, Any], fixture: Fixture) -> list[SqlUnit]:
        table = self._table(fixture)
        rows = _int(params, "batch_rows", 100)
        payload_bytes = _int(params, "payload_bytes", 256)
        operation = str(params.get("operation", "update"))
        if operation == "insert":
            sql = f'INSERT INTO "{table}" (id, category, payload) SELECT COALESCE(max(id), 0) + row_number() OVER (), 7, repeat(\'z\', {payload_bytes}) FROM generate_series(1, {rows});'
        else:
            sql = f'UPDATE "{table}" SET payload = repeat(\'z\', {payload_bytes}) WHERE id IN (SELECT id FROM "{table}" ORDER BY id LIMIT {rows});'
        return [SqlUnit(f"{sample_id}-target", sql, self.mechanism_id, SqlRole.TARGET, dict(params))]

    def actors(self, params: dict[str, Any], fixture: Fixture) -> list[Actor]:
        table = self._table(fixture)
        rows = _int(params, "batch_rows", 100)
        payload_bytes = _int(params, "payload_bytes", 256)
        n_workers = _int(params, "n_workers", 1)
        operation = str(params.get("operation", "update"))
        if operation == "insert":
            statement = f'INSERT INTO "{table}" (id, category, payload) SELECT COALESCE(max(id), 0) + row_number() OVER (), 7, repeat(\'w\', {payload_bytes}) FROM generate_series(1, {rows});'
        else:
            statement = (
                f'UPDATE "{table}" SET payload = repeat(\'w\', {payload_bytes}) '
                f'WHERE id IN (SELECT id FROM "{table}" '
                f'WHERE id > {rows} AND id % {n_workers} = __DBSLOWGEN_WORKER_INDEX__ '
                f'ORDER BY id LIMIT {rows});'
            )
        return [Actor(actor_id="io-workers", kind=ActorKind.IO_WORKER, n_workers=n_workers, statements=[statement])]


@register
class VersionChainHandler(_SqlHandler):
    mechanism_id = "version_chain"

    def baseline_units(self, sample_id: str, params: dict[str, Any], fixture: Fixture) -> list[SqlUnit]:
        table = self._table(fixture)
        return [SqlUnit(f"{sample_id}-baseline", f'SELECT count(*) FROM "{table}";', self.mechanism_id, SqlRole.BASELINE, dict(params))]

    def target_units(self, sample_id: str, params: dict[str, Any], fixture: Fixture) -> list[SqlUnit]:
        table = self._table(fixture)
        loops = _int(params, "chain_length", 1)
        touch_ratio = float(params.get("touch_ratio", 0.01))
        sql = f"""DO $$
        BEGIN
            FOR iteration IN 1..{loops} LOOP
                UPDATE \"{table}\" SET payload = payload || 'v'
                WHERE id <= GREATEST(1, floor((SELECT count(*) FROM \"{table}\") * {touch_ratio}));
            END LOOP;
        END $$;"""
        return [SqlUnit(f"{sample_id}-target", sql, self.mechanism_id, SqlRole.TARGET, dict(params))]


@register
class LockContentionHandler(_SqlHandler):
    mechanism_id = "lock_contention"

    def baseline_units(self, sample_id: str, params: dict[str, Any], fixture: Fixture) -> list[SqlUnit]:
        table = self._table(fixture)
        return [SqlUnit(f"{sample_id}-baseline", f'SELECT payload FROM "{table}" WHERE id = 1;', self.mechanism_id, SqlRole.BASELINE, dict(params))]

    def target_units(self, sample_id: str, params: dict[str, Any], fixture: Fixture) -> list[SqlUnit]:
        table = self._table(fixture)
        sql = f'UPDATE "{table}" SET payload = payload || \'l\' WHERE id = 1;'
        return [
            SqlUnit(f"{sample_id}-target-{index + 1}", sql, self.mechanism_id, SqlRole.TARGET, dict(params))
            for index in range(_int(params, "n_waiters", 1))
        ]

    def actors(self, params: dict[str, Any], fixture: Fixture) -> list[Actor]:
        table = self._table(fixture)
        return [Actor(
            actor_id="lock-holder",
            kind=ActorKind.SQL_SESSION,
            statements=["BEGIN", f'SELECT id FROM "{table}" WHERE id = 1 FOR UPDATE'],
            hold_ms=_int(params, "hold_ms", 1000),
            release_sql="ROLLBACK",
        )]
