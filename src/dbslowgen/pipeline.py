"""将 M0-M7 串联起来的离线 benchmark 流程。

该流程用于框架联通性测试和前后端联调前的 smoke 验证。它不会连接
PostgreSQL，也不会执行真实异常注入。真实执行器接入后可以复用同一条
流程，只替换 SQL 执行器、Actor Runner 和 MetricSource。
"""

from dataclasses import asdict, dataclass
import os
from pathlib import Path
from typing import Any

from dbslowgen.common.paths import layout
from dbslowgen.contracts.env import EnvSpec
from dbslowgen.contracts.sample import Sample, SqlRole, SqlUnit
from dbslowgen.m0_orchestrator.orchestrator import Orchestrator
from dbslowgen.m0_orchestrator.scenario import load_env, load_mechanisms, load_scenario
from dbslowgen.m1_env_prepare.handlers import get_handler
from dbslowgen.m1_env_prepare.preparer import EnvironmentPreparer
from dbslowgen.m3_execution.background import BackgroundController
from dbslowgen.m3_execution.database import PostgresExecutor
from dbslowgen.m3_execution.executor import Executor
from dbslowgen.m4_collector.collector import Collector
from dbslowgen.m4_collector.sources.os_psutil import PsutilSource
from dbslowgen.m4_collector.sources.pg_stat import PostgresStatSource
from dbslowgen.m4_collector.sources.prometheus import PrometheusSource
from dbslowgen.m5_judge.judge import judge
from dbslowgen.m6_store.store import Store
from dbslowgen.m7_analysis.diversity import diversity_report
from dbslowgen.m7_analysis.validity import validate_labels
from dbslowgen.m7_analysis.report import build_report
from dbslowgen.m2_generator.generator import Generator

METRIC_DISPLAY = {
    "os.cpu.percent": {"name": "CPU 使用率", "unit": "%"},
    "os.cpu.load1": {"name": "系统负载", "unit": ""},
    "os.disk.read_bytes": {"name": "磁盘读取", "unit": "bytes"},
    "os.disk.write_bytes": {"name": "磁盘写入", "unit": "bytes"},
    "os.io.wait_percent": {"name": "I/O 等待", "unit": "%"},
    "pg.active_sessions": {"name": "PostgreSQL 活跃连接", "unit": "个"},
    "pg.buffers_hit_ratio": {"name": "缓冲区命中率", "unit": "%"},
    "pg.seq_scan": {"name": "顺序扫描", "unit": "次"},
    "pg.seq_tup_read": {"name": "顺序读取行数", "unit": "行"},
    "pg.idx_scan": {"name": "索引扫描", "unit": "次"},
    "pg.dead_tuples": {"name": "死元组", "unit": "行"},
    "pg.live_tuples": {"name": "有效元组", "unit": "行"},
    "pg.table_size_bytes": {"name": "表大小", "unit": "bytes"},
    "pg.index_size_bytes": {"name": "索引大小", "unit": "bytes"},
    "pg.lock_waits": {"name": "锁等待", "unit": "次"},
    "pg.wait_event_locks": {"name": "等待事件锁", "unit": "次"},
}

def build_snapshot(points: list[Any]) -> dict[str, Any]:
    grouped: dict[str, dict[str, Any]] = {}
    phase_timestamps: dict[str, list[float]] = {}
    for point in points:
        item = asdict(point) if hasattr(point, "__dataclass_fields__") else dict(point)
        metric = item["metric"]
        phase_timestamps.setdefault(item["phase"], []).append(float(item["ts"]))
        grouped.setdefault(metric, {"metric": metric, **METRIC_DISPLAY.get(metric, {"name": metric, "unit": ""}), "before": None, "after": None, "before_ts": None, "after_ts": None})
        if item["phase"] == "baseline":
            grouped[metric]["before"] = item["value"]
            grouped[metric]["before_ts"] = item["ts"]
        if item["phase"] == "target":
            grouped[metric]["after"] = item["value"]
            grouped[metric]["after_ts"] = item["ts"]
    for item in grouped.values():
        before, after = item["before"], item["after"]
        item["delta"] = None if before is None or after is None else after - before
        item["change_ratio"] = None if before in (None, 0) or after is None else (after - before) / abs(before)
        item["before_label"] = "注入前（baseline）"
        item["after_label"] = "注入后（target）"

    timestamps = [timestamp for values in phase_timestamps.values() for timestamp in values]
    grafana = {
        "dashboard_path": "/grafana/d/dbslowgen-monitoring/dbms-sql-experiment-monitoring",
        "org_id": "1",
        "from": None,
        "to": None,
        "from_ts": None,
        "to_ts": None,
        "phase_windows": [
            {
                "phase": phase,
                "start_ts": min(values),
                "end_ts": max(values),
            }
            for phase, values in phase_timestamps.items()
        ],
    }
    if timestamps:
        start = min(timestamps) - 15
        end = max(timestamps) + 15
        if end - start < 60:
            extension = (60 - (end - start)) / 2
            start -= extension
            end += extension
        grafana.update({
            "from": int(start * 1000),
            "to": int(end * 1000),
            "from_ts": start,
            "to_ts": end,
        })
    return {
        "comparison": "baseline_vs_target",
        "before_phase": "baseline",
        "after_phase": "target",
        "items": list(grouped.values()),
        "grafana": grafana,
    }


@dataclass
class OfflineRunSummary:
    """离线运行结果，供 CLI、测试和后续 API 适配器使用。"""

    run_id: str
    scenario_id: str
    sample_count: int
    confirmed_count: int
    invalid_count: int
    labels: list[dict[str, Any]]
    diversity: dict[str, Any]
    validity: dict[str, Any]
    report: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class OfflineLatencyModel:
    """为 dry-run 提供确定性 Latency，不代表真实数据库性能。"""

    def __call__(self, sql_text: str) -> float:
        if "dbslowgen-role=target" in sql_text:
            return 20.0
        if "dbslowgen-role=baseline" in sql_text:
            return 10.0
        return 1.0


def _run_sample(sample: Sample, env: EnvSpec, store: Store, preparer: EnvironmentPreparer) -> dict[str, Any]:
    """执行一个离线样本并保存全链路事实。"""

    sample.phase = "preparing"
    prepared = preparer.prepare(sample)
    sample.state_hash = prepared.state_hash
    handler = get_handler(sample.mechanism_id)
    generator = Generator()
    generation = generator.generate(sample, handler, prepared.fixture)
    baseline_units = generation.baseline_units
    target_units = generation.target_units
    warmup_units = [
        SqlUnit(
            gen_id=unit.gen_id + "-warmup",
            sql_text=unit.sql_text,
            mechanism_id=unit.mechanism_id,
            role=SqlRole.WARMUP,
            params=dict(unit.params),
        )
        for unit in baseline_units
    ]
    actors = handler.actors(sample.params, prepared.fixture)

    controller = BackgroundController()
    sample.phase = "warmup"
    collector = Collector(sample.sample_id)
    metric_points: list[Any] = []
    def collect(phase: str) -> None:
        metric_points.extend(collector.snapshot(phase))

    sample.phase = "injecting"
    executor = Executor(execute_sql=OfflineLatencyModel())
    log = executor.run(
        sample.sample_id,
        baseline_units,
        target_units,
        n_baseline=3,
        n_target=3,
        warmup_units=warmup_units,
        actor_controller=controller,
        actors=actors,
        phase_callback=collect,
    )
    sample.phase = "recovering"

    for report in log.actor_reports:
        log.notes.extend(report.get("notes", []))
    log.notes.append("TODO: offline runner used environment " + env.env_id)
    label = judge(log, sample.mechanism_id)
    sample.phase = "judging"
    sample.baseline_latency_ms = label.baseline_latency_ms
    sample.observed_latency_ms = label.observed_latency_ms
    sample.latency_ratio = label.latency_ratio
    sample.slow_grade = label.slow_grade
    sample.verdict = label.verdict
    sample.status = "completed" if label.verdict == "confirmed" else "invalid"
    sample.phase = "confirmed" if label.verdict == "confirmed" else "rejected"

    store.save_sample(sample)
    store.save_execution_log(log)
    store.save_metrics(metric_points)
    store.save_snapshot(sample.sample_id, build_snapshot(metric_points))
    store.save_label(label)
    preparer.cleanup(sample, prepared)
    return asdict(label)


def run_offline(scenario_name: str | dict[str, Any] = "smoke", store_path: Path | None = None) -> OfflineRunSummary:
    """运行一次不依赖外部数据库的完整 smoke benchmark。"""

    scenario = scenario_name if isinstance(scenario_name, dict) else load_scenario(scenario_name)
    env = load_env(str(scenario.get("env", "local_pg")))
    mechanisms = load_mechanisms()
    samples = Orchestrator(scenario, env, mechanisms).plan()
    if store_path is None:
        store_path = layout().registry / ("offline-" + str(scenario["scenario_id"]) + ".sqlite3")

    store = Store(store_path)
    preparer = EnvironmentPreparer(env)
    labels = [_run_sample(sample, env, store, preparer) for sample in samples]
    return OfflineRunSummary(
        run_id="offline-" + str(scenario["scenario_id"]),
        scenario_id=str(scenario["scenario_id"]),
        sample_count=len(labels),
        confirmed_count=sum(label["verdict"] == "confirmed" for label in labels),
        invalid_count=sum(label["verdict"] != "confirmed" for label in labels),
        labels=labels,
        diversity=diversity_report(labels),
        validity=validate_labels(labels),
        report=build_report(labels, "offline-" + str(scenario["scenario_id"])),
    )


def _real_sources(env: EnvSpec) -> list[Any]:
    """创建真实运行的 M4 主通道和副通道。"""

    prometheus_url = os.getenv("DBSLOWGEN_PROMETHEUS_URL", "http://prometheus:9090")
    # 直接读取当前 API 容器和 PostgreSQL，避免独立 metrics_exporter 容器的
    # 空闲资源数据覆盖真实 Actor 的采样结果。Prometheus 作为跨容器回退通道。
    return [PostgresStatSource(env), PsutilSource(), PrometheusSource(prometheus_url)]


def _run_real_sample(
    sample: Sample,
    env: EnvSpec,
    store: Store,
    preparer: EnvironmentPreparer,
    executor: PostgresExecutor,
    required_signals: list[str] | None = None,
    inject_duration_s: float = 0.0,
) -> dict[str, Any]:
    """在 PostgreSQL 中执行一个完整样本并保存 M0-M7 所需事实。"""

    sample.phase = "preparing"
    prepared = preparer.prepare(sample)
    sample.state_hash = prepared.state_hash
    collector = Collector(sample.sample_id, _real_sources(env))
    handler = get_handler(sample.mechanism_id)
    generation = Generator().generate(sample, handler, prepared.fixture)
    warmup_units = [
        SqlUnit(
            gen_id=unit.gen_id + "-warmup",
            sql_text=unit.sql_text,
            mechanism_id=unit.mechanism_id,
            role=SqlRole.WARMUP,
            params=dict(unit.params),
        )
        for unit in generation.baseline_units
    ]
    actors = handler.actors(sample.params, prepared.fixture)
    controller = BackgroundController(env=env)
    metric_points = []
    sample.phase = "warmup"

    def collect(phase: str) -> None:
        metric_points.extend(collector.snapshot(phase))

    try:
        log = Executor(executor.execute).run(
            sample.sample_id,
            generation.baseline_units,
            generation.target_units,
            n_baseline=3,
            n_target=3,
            warmup_units=warmup_units,
            actor_controller=controller,
            actors=actors,
            phase_callback=collect,
            inject_duration_s=inject_duration_s,
        )
        label = judge(log, sample.mechanism_id, metric_points, required_signals)
        sample.phase = "judging"
        sample.baseline_latency_ms = label.baseline_latency_ms
        sample.observed_latency_ms = label.observed_latency_ms
        sample.latency_ratio = label.latency_ratio
        sample.slow_grade = label.slow_grade
        sample.verdict = label.verdict
        sample.status = "completed" if label.verdict == "confirmed" else "invalid"
        sample.phase = "confirmed" if label.verdict == "confirmed" else "rejected"
        store.save_sample(sample)
        store.save_execution_log(log)
        store.save_metrics(metric_points)
        store.save_snapshot(sample.sample_id, build_snapshot(metric_points))
        store.save_label(label)
        return asdict(label)
    finally:
        for source in collector.sources:
            close = getattr(source, "close", None)
            if close is not None:
                close()
        if prepared.setup_completed:
            preparer.cleanup(sample, prepared)


def run_benchmark(scenario_name: str = "smoke", store_path: Path | None = None) -> OfflineRunSummary:
    """运行连接 PostgreSQL 的真实 benchmark 主流程。"""

    scenario = scenario_name if isinstance(scenario_name, dict) else load_scenario(scenario_name)
    env = load_env(str(scenario.get("env", "docker_pg")))
    mechanisms = load_mechanisms()
    samples = Orchestrator(scenario, env, mechanisms).plan()
    if store_path is None:
        store_path = layout().registry / ("benchmark-" + str(scenario["scenario_id"]) + ".sqlite3")

    executor = PostgresExecutor(env)
    if not executor.health():
        executor.close()
        raise RuntimeError(f"无法连接 PostgreSQL: {env.host}:{env.port}/{env.dbname}")

    store = Store(store_path)
    preparer = EnvironmentPreparer(env, executor)
    labels: list[dict[str, Any]] = []
    try:
        for sample in samples:
            spec = mechanisms[sample.mechanism_id]
            required_signals = [
                signal if isinstance(signal, str) else str(signal.get("metric", ""))
                for signal in spec.expect_signals
            ]
            required_signals = [signal for signal in required_signals if signal]
            labels.append(_run_real_sample(sample, env, store, preparer, executor, required_signals, float(scenario.get("background_duration_s", 0))))
    finally:
        executor.close()

    run_id = "benchmark-" + str(scenario["scenario_id"])
    return OfflineRunSummary(
        run_id=run_id,
        scenario_id=str(scenario["scenario_id"]),
        sample_count=len(labels),
        confirmed_count=sum(label["verdict"] == "confirmed" for label in labels),
        invalid_count=sum(label["verdict"] != "confirmed" for label in labels),
        labels=labels,
        diversity=diversity_report(labels),
        validity=validate_labels(labels),
        report=build_report(labels, run_id),
    )
