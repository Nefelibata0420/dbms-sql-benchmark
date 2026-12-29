from dbslowgen.contracts.metrics import CORE_METRICS
from dbslowgen.m0_orchestrator.scenario import load_mechanisms, load_scenario, load_env
from dbslowgen.m0_orchestrator.orchestrator import Orchestrator, validate_scenario
from dbslowgen.pipeline import build_snapshot, run_offline
from dbslowgen.m1_env_prepare.handlers import get_handler, registered_ids
from dbslowgen.m1_env_prepare.preparer import EnvironmentPreparer
from dbslowgen.contracts.actor import ActorKind
from dbslowgen.m2_generator.generator import Generator
from dbslowgen.contracts.sample import SqlRole, SqlUnit
from dbslowgen.m3_execution.executor import Executor
from dbslowgen.contracts.metrics import MetricPoint
from dbslowgen.m4_collector.collector import Collector, counter_delta
from dbslowgen.m5_judge.judge import judge
from dbslowgen.m6_store.dataset import export_records
from dbslowgen.m6_store.store import Store
from dbslowgen.m7_analysis.report import build_report
from dbslowgen.api.service import ApiService
from dbslowgen.api.http import ApiHandler
from dbslowgen.common.paths import ProjectLayout
from http.server import ThreadingHTTPServer
from threading import Event, Thread
from urllib.request import Request, urlopen
import json
import time
from dbslowgen.m4_collector.sources.os_psutil import PsutilSource
from dbslowgen.m4_collector.sources.prometheus import PrometheusSource
from dbslowgen.m4_collector.sources.pg_stat import PostgresStatSource
from dbslowgen.m4_collector.exporter import _metrics_payload


def test_core_metric_count():
    assert len(CORE_METRICS) == 16


def test_all_six_mechanisms_load():
    assert set(load_mechanisms()) == {
        "missing_index", "too_many_indexes", "cpu_contention",
        "io_contention", "version_chain", "lock_contention",
    }


def test_smoke_plan():
    scenario = load_scenario("smoke")
    samples = Orchestrator(scenario, load_env("local_pg"), load_mechanisms()).plan()
    assert len(samples) == 1
    assert samples[0].mechanism_id == "missing_index"


def test_m0_repeats_create_distinct_sample_ids():
    scenario = load_scenario("smoke")
    scenario["mechanisms"][0]["repeats"] = 2
    samples = Orchestrator(scenario, load_env("local_pg"), load_mechanisms()).plan()

    assert len(samples) == 2
    assert len({sample.sample_id for sample in samples}) == 2


def test_m0_rejects_unknown_mechanism():
    scenario = load_scenario("smoke")
    scenario["mechanisms"][0]["id"] = "unknown"

    errors = validate_scenario(scenario, load_mechanisms())
    assert any("未注册机理" in error for error in errors)


def test_m1_handlers_and_state_hash_are_deterministic():
    scenario = load_scenario("smoke")
    sample = Orchestrator(scenario, load_env("local_pg"), load_mechanisms()).plan()[0]
    preparer = EnvironmentPreparer(load_env("local_pg"))

    first = preparer.prepare(sample)
    second = preparer.prepare(sample)

    assert len(registered_ids()) == 6
    assert first.state_hash == second.state_hash
    assert first.fixture.mechanism_id == sample.mechanism_id
    assert first.setup_notes
    assert get_handler(sample.mechanism_id).baseline_units(sample.sample_id, sample.params, first.fixture)


def test_m1_preparer_executes_setup_and_cleanup_when_executor_is_injected():
    class FakeExecutor:
        def __init__(self):
            self.calls = []

        def execute(self, sql):
            self.calls.append(sql)
            return 0.1

    scenario = load_scenario("smoke")
    sample = Orchestrator(scenario, load_env("local_pg"), load_mechanisms()).plan()[0]
    fake = FakeExecutor()
    prepared = EnvironmentPreparer(load_env("local_pg"), fake).prepare(sample)

    assert prepared.setup_completed is True
    assert prepared.setup_statements_executed == len(prepared.fixture.setup_sql)
    assert fake.calls[: len(prepared.fixture.setup_sql)] == prepared.fixture.setup_sql

    EnvironmentPreparer(load_env("local_pg"), fake).cleanup(sample, prepared)
    assert fake.calls[-len(prepared.fixture.teardown_sql):] == prepared.fixture.teardown_sql


def test_m1_all_handlers_generate_isolated_sql_contracts():
    env = load_env("local_pg")
    mechanisms = load_mechanisms()
    scenario = load_scenario("full_grid")
    samples = Orchestrator(scenario, env, mechanisms).plan()

    by_mechanism = {sample.mechanism_id: sample for sample in samples}
    assert set(by_mechanism) == set(mechanisms)
    table_names = set()
    for mechanism_id, sample in by_mechanism.items():
        handler = get_handler(mechanism_id)
        fixture = handler.setup(sample.params, sample.sample_id)
        baseline = handler.baseline_units(sample.sample_id, sample.params, fixture)
        target = handler.target_units(sample.sample_id, sample.params, fixture)

        assert fixture.tables
        assert fixture.setup_sql
        assert fixture.teardown_sql
        assert fixture.tables[0] not in table_names
        assert "TODO gen_id" not in baseline[0].sql_text
        assert "TODO gen_id" not in target[0].sql_text
        table_names.update(fixture.tables)

    too_many = by_mechanism["too_many_indexes"]
    too_many_handler = get_handler("too_many_indexes")
    too_many_fixture = too_many_handler.setup(too_many.params, too_many.sample_id)
    assert not any("redundant_" in statement for statement in too_many_fixture.setup_sql)
    assert "CREATE INDEX" in too_many_handler.target_units(too_many.sample_id, too_many.params, too_many_fixture)[0].sql_text

    cpu_actor = get_handler("cpu_contention").actors(by_mechanism["cpu_contention"].params, get_handler("cpu_contention").setup(by_mechanism["cpu_contention"].params, "cpu-sample"))[0]
    io_actor = get_handler("io_contention").actors(by_mechanism["io_contention"].params, get_handler("io_contention").setup(by_mechanism["io_contention"].params, "io-sample"))[0]
    lock_actor = get_handler("lock_contention").actors(by_mechanism["lock_contention"].params, get_handler("lock_contention").setup(by_mechanism["lock_contention"].params, "lock-sample"))[0]

    assert cpu_actor.kind == ActorKind.CPU_WORKER
    assert io_actor.kind == ActorKind.IO_WORKER
    assert "__DBSLOWGEN_WORKER_INDEX__" in io_actor.statements[0]
    assert "id >" in io_actor.statements[0]
    assert lock_actor.kind == ActorKind.SQL_SESSION
    assert lock_actor.hold_ms > 0


def test_m2_generation_result_contains_two_sql_roles():
    scenario = load_scenario("smoke")
    sample = Orchestrator(scenario, load_env("local_pg"), load_mechanisms()).plan()[0]
    prepared = EnvironmentPreparer(load_env("local_pg")).prepare(sample)
    result = Generator().generate(sample, get_handler(sample.mechanism_id), prepared.fixture)

    assert result.gen_id.startswith("gen-")
    assert result.params == sample.params
    assert result.baseline_units[0].role.value == "baseline"
    assert result.target_units[0].role.value == "target"
    assert result.baseline_units[0].mechanism_id == sample.mechanism_id
    assert "dbslowgen-role=baseline" in result.baseline_units[0].sql_text
    assert "dbslowgen-role=target" in result.target_units[0].sql_text


def test_m2_grid_strategy_changes_parameter_level():
    mechanism = load_mechanisms()["missing_index"]
    generator = Generator()

    first = generator.propose(mechanism)
    second = generator.propose(mechanism)

    assert first != second
    assert first["rows"] == 10000
    assert second["rows"] == 50000


def test_m3_records_window_order_and_execution_phase():
    calls = []

    def execute(sql):
        calls.append(sql)
        return 5.0

    baseline = [SqlUnit("b", "baseline", "test", SqlRole.BASELINE)]
    target = [SqlUnit("t", "target", "test", SqlRole.TARGET)]
    warmup = [SqlUnit("w", "warmup", "test", SqlRole.WARMUP)]
    log = Executor(execute).run("sample-1", baseline, target, n_baseline=2, n_target=2, warmup_units=warmup)

    assert [window["phase"] for window in log.windows] == ["warmup", "baseline", "target"]
    assert [entry.role for entry in log.entries] == [SqlRole.WARMUP, SqlRole.BASELINE, SqlRole.BASELINE, SqlRole.TARGET, SqlRole.TARGET]
    assert all(entry.phase in {"warmup", "baseline", "target"} for entry in log.entries)
    assert len(calls) == 5


def test_m3_phase_callback_and_actor_cleanup_run_after_target_failure():
    class Runner:
        def __init__(self):
            self.started = 0
            self.stopped = 0

        def start_all(self, _actors):
            self.started += 1
            return []

        def stop_all(self, _actors):
            self.stopped += 1
            return []

    phases = []
    runner = Runner()

    def fail_target(sql):
        if sql == "target":
            raise RuntimeError("target failed")
        return 1.0

    baseline = [SqlUnit("b", "baseline", "test", SqlRole.BASELINE)]
    target = [SqlUnit("t", "target", "test", SqlRole.TARGET)]
    log = Executor(fail_target).run("sample-1", baseline, target, n_baseline=1, n_target=1, actor_controller=runner, actors=[object()], phase_callback=phases.append)

    assert runner.started == 1
    assert runner.stopped == 1
    assert phases == ["baseline", "inject", "target", "recover"]
    assert log.entries[-1].error == "target failed"


class _FakeMetricSource:
    name = "fake"

    def __init__(self, values=None, failing=False):
        self.values = values or {}
        self.failing = failing

    def read(self, metric):
        if self.failing:
            raise RuntimeError("source unavailable")
        return self.values.get(metric)


def test_m4_uses_fallback_source_and_keeps_unavailable_state():
    primary = _FakeMetricSource(failing=True)
    fallback = _FakeMetricSource({"os.cpu.percent": 42.5})
    points = Collector("sample-1", [primary, fallback]).snapshot("inject")
    by_metric = {point.metric: point for point in points}

    assert by_metric["os.cpu.percent"].value == 42.5
    assert by_metric["os.cpu.percent"].source == "fake"
    assert by_metric["os.cpu.percent"].availability == "available"
    assert by_metric["pg.seq_scan"].value is None
    assert by_metric["pg.seq_scan"].availability == "unavailable"


def test_m4_accepts_target_phase_for_real_execution_window():
    points = Collector("sample-1", [_FakeMetricSource({"os.cpu.percent": 20.0})]).snapshot("target")
    assert len(points) == 16
    assert all(point.phase == "target" for point in points)


def test_m4_counter_delta_handles_normal_and_reset_values():
    start = MetricPoint("sample-1", "os.disk.read_bytes", 100.0, "baseline", 1.0, "fake")
    end = MetricPoint("sample-1", "os.disk.read_bytes", 175.0, "inject", 2.0, "fake")
    reset = MetricPoint("sample-1", "os.disk.read_bytes", 10.0, "inject", 2.0, "fake")

    assert counter_delta(start, end) == 75.0
    assert counter_delta(start, reset) is None
    assert counter_delta(start, MetricPoint("sample-1", "os.cpu.percent", 175.0, "inject", 2.0, "fake")) is None


def test_m4_prometheus_source_parses_instant_query(monkeypatch):
    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self):
            return b'{"status":"success","data":{"result":[{"value":["1", "42.5"]}]}}'

    monkeypatch.setattr("dbslowgen.m4_collector.sources.prometheus.urlopen", lambda *_args, **_kwargs: Response())
    assert PrometheusSource().read("pg.seq_scan") == 42.5


def test_m4_psutil_source_reads_supported_os_metrics():
    source = PsutilSource()
    assert source.read("os.cpu.percent") is not None
    assert source.read("os.disk.read_bytes") is not None
    assert source.read("pg.seq_scan") is None


def test_m4_postgres_stat_source_reads_metric_with_fake_connection():
    class Cursor:
        description = None

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def execute(self, query):
            assert "pg_stat_user_tables" in query

        def fetchone(self):
            return (12,)

    class Connection:
        closed = False

        def cursor(self):
            return Cursor()

        def commit(self):
            return None

        def close(self):
            self.closed = True

    source = PostgresStatSource(load_env("local_pg"))
    source.conn = Connection()
    assert source.read("pg.seq_scan") == 12.0


def test_m4_metrics_exporter_exposes_os_metrics():
    payload = _metrics_payload().decode("utf-8")
    assert "dbslowgen_os_cpu_percent" in payload
    assert "dbslowgen_os_disk_write_bytes" in payload
    assert "dbslowgen_os_io_wait_percent" in payload


def test_m5_latency_is_primary_and_signal_gate_is_optional():
    baseline = [SqlUnit("b", "baseline", "test", SqlRole.BASELINE)]
    target = [SqlUnit("t", "target", "test", SqlRole.TARGET)]
    log = Executor(lambda sql: 10.0 if sql == "baseline" else 20.0).run("sample-1", baseline, target, 2, 2)

    without_gate = judge(log, "missing_index")
    with_missing_signal = judge(log, "missing_index", [], ["pg.seq_scan"])
    with_signal = judge(
        log,
        "missing_index",
        [MetricPoint("sample-1", "pg.seq_scan", 12.0, "target", 1.0, "fake")],
        ["pg.seq_scan"],
    )

    assert without_gate.verdict == "confirmed"
    assert with_missing_signal.verdict == "invalid"
    assert with_signal.verdict == "confirmed"
    assert with_missing_signal.evidence["signals"]["missing"] == ["pg.seq_scan"]


def test_m6_store_supports_queries_and_dataset_export(tmp_path):
    summary = run_offline("smoke", tmp_path / "store.sqlite3")
    sample_id = summary.labels[0]["sample_id"]

    with Store(tmp_path / "store.sqlite3") as store:
        assert store.get_sample(sample_id)["phase"] == "confirmed"
        assert store.get_label(sample_id)["verdict"] == "confirmed"
        assert len(store.get_execution_log(sample_id)["entries"]) == 7
        assert len(store.metrics(sample_id, "inject")) == 16
        records = store.dataset_records()

    assert len(records) == 1
    output = tmp_path / "dataset.json"
    export_records(records, output, "json")
    assert output.exists()
    assert sample_id in output.read_text(encoding="utf-8")


def test_sample_snapshot_persists_grafana_time_window():
    points = [
        MetricPoint("sample-1", "os.cpu.percent", 20.0, "baseline", 100.0, "fake"),
        MetricPoint("sample-1", "os.cpu.percent", 80.0, "target", 130.0, "fake"),
    ]

    snapshot = build_snapshot(points)
    grafana = snapshot["grafana"]

    assert grafana["from_ts"] <= 100.0
    assert grafana["to_ts"] >= 130.0
    assert grafana["from"] == int(grafana["from_ts"] * 1000)
    assert grafana["to"] == int(grafana["to_ts"] * 1000)
    assert {window["phase"] for window in grafana["phase_windows"]} == {"baseline", "target"}


def test_m7_report_contains_b_c_and_validity_sections():
    summary = run_offline("smoke")
    report = build_report(summary.labels, "dataset-1")

    assert report["report_id"] == "report-dataset-1"
    assert report["b_metrics"]["mechanism_coverage"] == 1.0
    assert report["c_metrics"]["latency_ratio_min"] == 2.0
    assert report["validity"]["valid_rate"] == 1.0
    assert report["model_validation"]["status"] == "pending"


def test_api_preview_and_offline_run_http_flow(tmp_path):
    service = ApiService()
    scenario = load_scenario("smoke")
    created = service.create_scenario(scenario)
    assert service.validate_scenario(created["scenario_id"])["valid"] is True
    assert service.preview_scenario(created["scenario_id"])["sample_count"] == 1

    class BoundHandler(ApiHandler):
        pass

    BoundHandler.service = service
    server = ThreadingHTTPServer(("127.0.0.1", 0), BoundHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = "http://127.0.0.1:" + str(server.server_port) + "/api/v1"
        health = json.loads(urlopen(base + "/system/health").read())
        assert health["data"]["components"]["api"] == "healthy"
        request = Request(base + "/runs", data=json.dumps({"scenario_id": "smoke", "execution_mode": "dry_run"}).encode(), headers={"Content-Type": "application/json"}, method="POST")
        run = json.loads(urlopen(request).read())["data"]
        start = Request(base + "/runs/" + run["run_id"] + "/start", data=b"{}", method="POST")
        started = json.loads(urlopen(start).read())["data"]
        assert started["status"] == "running"
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            current = json.loads(urlopen(base + "/runs/" + run["run_id"]).read())["data"]
            if current["status"] != "running":
                break
            time.sleep(0.02)
        assert current["status"] == "completed"
        samples = json.loads(urlopen(base + "/runs/" + run["run_id"] + "/samples").read())["data"]["items"]
        assert len(samples) == 1
    finally:
        server.shutdown()


def test_api_scenario_preview_includes_fixture_sql_and_actor_details(tmp_path):
    service = ApiService(ProjectLayout(tmp_path))
    preview = service.preview_scenario_payload({
        "scenario_id": "cpu-preview",
        "name": "CPU preview",
        "env": "local_pg",
        "samples_per_mechanism": 1,
        "fixture": {"rows": 1234, "payload_bytes": 256, "category_modulus": 10, "table_prefix": "lab", "initial_sql": "ANALYZE;", "cleanup_sql": "-- cleanup"},
        "mechanisms": [{"id": "cpu_contention", "enabled": True, "levels": [1], "params": {"n_workers": 2, "duty_cycle": 0.5}}],
    })
    assert preview["valid"] is True
    detail = preview["details"][0]
    assert detail["sample"]["params"]["n_workers"] == 2
    assert detail["fixture"]["tables"][0].startswith("lab_cpu_contention_")
    assert "ANALYZE" in detail["fixture"]["setup_sql"][-1]
    assert len(detail["actors"]) == 1
def test_api_health_reports_unavailable_dependencies_without_failing():
    health = ApiService().health()
    assert health["components"]["api"] == "healthy"
    assert health["status"] in {"healthy", "degraded"}
    assert health["components"]["postgresql"] in {"healthy", "unavailable"}
    assert health["components"]["prometheus"] in {"healthy", "unavailable"}


def test_api_prometheus_snapshot_keeps_primary_source_contract(monkeypatch):
    class FakePrometheus:
        def __init__(self, _url):
            pass

        def read(self, metric):
            return 1.0 if metric == "pg.seq_scan" else None

    monkeypatch.setattr("dbslowgen.api.service.PrometheusSource", FakePrometheus)
    snapshot = ApiService().metrics_snapshot()
    assert snapshot["source"] == "prometheus"
    assert snapshot["primary"] == "Prometheus + postgres_exporter"
    assert snapshot["items"][0]["source"] == "prometheus"


def test_api_dataset_analysis_and_export_flow(tmp_path):
    service = ApiService()
    service.layout = service.layout.__class__(tmp_path)
    scenario = service.create_scenario(load_scenario("smoke"))
    run = service.create_run({"scenario_id": scenario["scenario_id"], "execution_mode": "dry_run"})
    service.start_run(run["run_id"])
    deadline = time.monotonic() + 5
    while service.get_run(run["run_id"])["status"] == "running" and time.monotonic() < deadline:
        time.sleep(0.02)
    assert service.get_run(run["run_id"])["status"] == "completed"

    dataset = service.create_dataset({"source_run_ids": [run["run_id"]]})
    assert dataset["sample_count"] == 1
    assert service.validate_dataset(dataset["dataset_id"])["valid"] == 1
    output = service.export_dataset(dataset["dataset_id"], "json")
    assert output.exists()

    job = service.create_analysis_job({"dataset_id": dataset["dataset_id"], "analysis_types": ["diversity_b", "response_c", "validity"]})
    assert job["status"] == "completed"
    assert service.get_report(job["report_id"])["dataset_id"] == dataset["dataset_id"]


def test_api_run_control_and_scenario_version_flow(monkeypatch):
    service = ApiService()
    created = service.create_scenario(load_scenario("smoke"))
    updated = dict(created)
    updated["target_band"] = "medium"
    changed = service.update_scenario(created["scenario_id"], updated, created["version"])
    assert changed["version"] == created["version"] + 1

    run = service.create_run({"scenario_id": created["scenario_id"], "execution_mode": "dry_run"})
    paused = service.pause_run(run["run_id"])
    assert paused["status"] == "paused"
    resumed = service.resume_run(run["run_id"])
    assert resumed["status"] == "queued"
    canceled = service.cancel_run(run["run_id"])
    assert canceled["status"] == "canceled"

    def fail_offline(_scenario, _path):
        raise RuntimeError("offline failure")

    monkeypatch.setattr("dbslowgen.api.service.run_offline", fail_offline)
    failed = service.create_run({"scenario_id": created["scenario_id"], "execution_mode": "dry_run"})
    service.start_run(failed["run_id"])
    deadline = time.monotonic() + 5
    while service.get_run(failed["run_id"])["status"] == "running" and time.monotonic() < deadline:
        time.sleep(0.02)
    failed = service.get_run(failed["run_id"])
    assert failed["status"] == "failed"
    assert failed["error"]["code"] == "RUN_EXECUTION_FAILED"
    assert service.retry_run(failed["run_id"])["status"] == "queued"


def test_api_start_run_persists_running_and_runs_in_background(tmp_path, monkeypatch):
    service = ApiService(ProjectLayout(tmp_path))
    scenario = service.create_scenario(load_scenario("smoke"))
    first = service.create_run({"scenario_id": scenario["scenario_id"], "execution_mode": "benchmark"})
    second = service.create_run({"scenario_id": scenario["scenario_id"], "execution_mode": "dry_run"})
    started = Event()
    release = Event()

    def slow_benchmark(run_scenario, store_path):
        started.set()
        assert release.wait(5)
        return run_offline(run_scenario, store_path)

    monkeypatch.setattr("dbslowgen.api.service.run_benchmark", slow_benchmark)
    try:
        response = service.start_run(first["run_id"])
        assert response["status"] == "running"
        assert started.wait(2)
        state = json.loads((tmp_path / "registry" / "api-state.json").read_text(encoding="utf-8"))
        assert state["runs"][first["run_id"]]["status"] == "running"
        try:
            service.start_run(second["run_id"])
        except ValueError as exc:
            assert "正在执行" in str(exc)
        else:
            raise AssertionError("第二个后台运行不应同时启动")
    finally:
        release.set()

    deadline = time.monotonic() + 5
    while service.get_run(first["run_id"])["status"] == "running" and time.monotonic() < deadline:
        time.sleep(0.02)
    assert service.get_run(first["run_id"])["status"] == "completed"
    persisted = json.loads((tmp_path / "registry" / "api-state.json").read_text(encoding="utf-8"))
    assert persisted["runs"][first["run_id"]]["status"] == "completed"

    service.start_run(second["run_id"])
    deadline = time.monotonic() + 5
    while service.get_run(second["run_id"])["status"] == "running" and time.monotonic() < deadline:
        time.sleep(0.02)
    assert service.get_run(second["run_id"])["status"] == "completed"


def test_api_restart_marks_interrupted_running_as_retryable(tmp_path):
    project_layout = ProjectLayout(tmp_path)
    project_layout.ensure_runtime_dirs()
    run = {
        "run_id": "run-interrupted",
        "scenario_id": "smoke",
        "status": "running",
        "execution_mode": "benchmark",
        "progress": {"total": 0, "completed": 0, "failed": 0, "percent": 0.0},
        "current_sample_id": None,
        "version": 1,
        "summary": None,
    }
    (project_layout.registry / "api-state.json").write_text(
        json.dumps({"scenarios": {}, "runs": {run["run_id"]: run}}, ensure_ascii=False),
        encoding="utf-8",
    )

    service = ApiService(project_layout)
    recovered = service.get_run(run["run_id"])
    assert recovered["status"] == "failed"
    assert recovered["error"]["code"] == "RUN_INTERRUPTED"
    persisted = json.loads((project_layout.registry / "api-state.json").read_text(encoding="utf-8"))
    assert persisted["runs"][run["run_id"]]["status"] == "failed"
    assert service.retry_run(run["run_id"])["status"] == "queued"


def test_offline_smoke_pipeline(tmp_path):
    summary = run_offline("smoke", tmp_path / "smoke.sqlite3")

    assert summary.sample_count == 1
    assert summary.confirmed_count == 1
    assert summary.invalid_count == 0
    assert summary.validity["valid"] == 1
    assert summary.labels[0]["latency_ratio"] == 2.0
    assert summary.diversity["mechanisms"] == ["missing_index"]
    assert (tmp_path / "smoke.sqlite3").exists()
