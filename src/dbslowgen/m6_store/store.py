import json
import sqlite3
from pathlib import Path
from dataclasses import asdict
from dbslowgen.contracts.label import MechanismLabel
from dbslowgen.contracts.sample import Sample
from dbslowgen.contracts.metrics import MetricPoint
from dbslowgen.m3_execution.executor import ExecutionLog

class Store:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.init_schema()

    def close(self) -> None:
        self.conn.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()

    def init_schema(self) -> None:
        self.conn.executescript("""
        CREATE TABLE IF NOT EXISTS samples (sample_id TEXT PRIMARY KEY, payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS labels (sample_id TEXT PRIMARY KEY, payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS execution_logs (sample_id TEXT PRIMARY KEY, payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS metric_points (sample_id TEXT NOT NULL, metric TEXT NOT NULL, phase TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY (sample_id, metric, phase));
        CREATE TABLE IF NOT EXISTS sample_snapshots (sample_id TEXT PRIMARY KEY, payload TEXT NOT NULL);
        """)
        self.conn.commit()

    def save_sample(self, sample: Sample) -> None:
        self.conn.execute("INSERT OR REPLACE INTO samples VALUES (?, ?)", (sample.sample_id, json.dumps(asdict(sample), ensure_ascii=False)))
        self.conn.commit()

    def save_label(self, label: MechanismLabel) -> None:
        self.conn.execute("INSERT OR REPLACE INTO labels VALUES (?, ?)", (label.sample_id, json.dumps(asdict(label), ensure_ascii=False)))
        self.conn.commit()

    def save_execution_log(self, log: ExecutionLog) -> None:
        self.conn.execute("INSERT OR REPLACE INTO execution_logs VALUES (?, ?)", (log.sample_id, json.dumps(asdict(log), ensure_ascii=False, default=str)))
        self.conn.commit()

    def save_metrics(self, points: list[MetricPoint]) -> None:
        self.conn.executemany("INSERT OR REPLACE INTO metric_points VALUES (?, ?, ?, ?)", [(point.sample_id, point.metric, point.phase, json.dumps(asdict(point), ensure_ascii=False)) for point in points])
        self.conn.commit()

    def save_snapshot(self, sample_id: str, snapshot: dict) -> None:
        self.conn.execute("INSERT OR REPLACE INTO sample_snapshots VALUES (?, ?)", (sample_id, json.dumps(snapshot, ensure_ascii=False)))
        self.conn.commit()

    def labels(self) -> list[dict]:
        return [json.loads(row[0]) for row in self.conn.execute("SELECT payload FROM labels ORDER BY sample_id")]

    def samples(self) -> list[dict]:
        return [json.loads(row[0]) for row in self.conn.execute("SELECT payload FROM samples ORDER BY sample_id")]

    def get_sample(self, sample_id: str) -> dict | None:
        row = self.conn.execute("SELECT payload FROM samples WHERE sample_id = ?", (sample_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def get_label(self, sample_id: str) -> dict | None:
        row = self.conn.execute("SELECT payload FROM labels WHERE sample_id = ?", (sample_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def get_execution_log(self, sample_id: str) -> dict | None:
        row = self.conn.execute("SELECT payload FROM execution_logs WHERE sample_id = ?", (sample_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def get_snapshot(self, sample_id: str) -> dict | None:
        row = self.conn.execute("SELECT payload FROM sample_snapshots WHERE sample_id = ?", (sample_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def metrics(self, sample_id: str, phase: str | None = None) -> list[dict]:
        if phase is None:
            rows = self.conn.execute(
                "SELECT payload FROM metric_points WHERE sample_id = ? ORDER BY phase, metric",
                (sample_id,),
            )
        else:
            rows = self.conn.execute(
                "SELECT payload FROM metric_points WHERE sample_id = ? AND phase = ? ORDER BY metric",
                (sample_id, phase),
            )
        return [json.loads(row[0]) for row in rows]

    def dataset_records(self, confirmed_only: bool = True) -> list[dict]:
        """返回供 M7 和文件导出的扁平样本记录。"""

        records: list[dict] = []
        for sample in self.samples():
            label = self.get_label(sample["sample_id"])
            if label is None:
                continue
            if confirmed_only and label.get("verdict") != "confirmed":
                continue
            records.append({**sample, **label})
        return records
