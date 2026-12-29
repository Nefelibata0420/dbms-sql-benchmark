"""面向前端的应用服务层。

当前实现使用内存中的运行登记表和本地 SQLite 结果库，供接口联通测试使用。
后续可以将状态登记替换为持久化仓储，M0-M7 的调用边界保持不变。
"""

import os
import json
import threading
import time
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.request import urlopen

from dbslowgen.common.errors import ConfigError
from dbslowgen.common.errors import ValidationError
from dbslowgen.common.ids import stable_id
from dbslowgen.common.paths import layout
from dbslowgen.contracts.metrics import CORE_METRICS
from dbslowgen.contracts.label import MechanismLabel
from dbslowgen.contracts.metrics import MetricPoint
from dbslowgen.contracts.sample import SqlRole
from dbslowgen.m3_execution.executor import ExecutionEntry, ExecutionLog
from dbslowgen.m3_execution.database import PostgresExecutor
from dbslowgen.m4_collector.sources.prometheus import PrometheusSource
from dbslowgen.m0_orchestrator.orchestrator import Orchestrator, validate_scenario
from dbslowgen.m0_orchestrator.scenario import load_env, load_mechanisms, load_scenario
from dbslowgen.m1_env_prepare.handlers import registered_ids
from dbslowgen.m1_env_prepare.handlers import get_handler
from dbslowgen.m2_generator.generator import Generator
from dbslowgen.m6_store.store import Store
from dbslowgen.m6_store.dataset import export_records
from dbslowgen.m7_analysis.report import build_report, write_report
from dbslowgen.m7_analysis.validity import validate_labels
from dbslowgen.pipeline import build_snapshot, run_benchmark, run_offline


class ApiService:
    """实现 OpenAPI v1 中的核心查询和离线运行命令。"""

    def __init__(self, project_layout=None):
        self.layout = project_layout or layout()
        self.mechanisms = load_mechanisms()
        self.scenarios: dict[str, dict[str, Any]] = {}
        self.runs: dict[str, dict[str, Any]] = {}
        self.events: dict[str, list[dict[str, Any]]] = {}
        self.datasets: dict[str, dict[str, Any]] = {}
        self.analysis_jobs: dict[str, dict[str, Any]] = {}
        self.reports: dict[str, dict[str, Any]] = {}
        self._lock = threading.RLock()
        self._workers: dict[str, threading.Thread] = {}
        self._restore_runtime_state()

    def _persist_runtime_state(self) -> None:
        with self._lock:
            self.layout.ensure_runtime_dirs()
            state_path = self.layout.registry / "api-state.json"
            temp_path = state_path.with_name(f".{state_path.name}.tmp")
            try:
                temp_path.write_text(
                    json.dumps({"scenarios": self.scenarios, "runs": self.runs}, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                os.replace(temp_path, state_path)
            finally:
                temp_path.unlink(missing_ok=True)

    def _restore_runtime_state(self) -> None:
        state_path = self.layout.registry / "api-state.json"
        if not state_path.exists():
            return
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        with self._lock:
            self.scenarios.update({str(key): value for key, value in dict(state.get("scenarios", {})).items()})
            self.runs.update({str(key): value for key, value in dict(state.get("runs", {})).items()})
        interrupted = False
        for run_id, run in self.runs.items():
            self.events.setdefault(run_id, [])
            if not isinstance(run, dict) or run.get("status") != "running":
                continue
            run["status"] = "failed"
            run["error"] = {
                "code": "RUN_INTERRUPTED",
                "message": "API 服务在运行过程中中断，任务已标记为失败，可重新启动",
            }
            self._event(run_id, "run.error", run_id, run["error"])
            interrupted = True
        if interrupted:
            self._persist_runtime_state()

    def health(self) -> dict[str, Any]:
        postgresql = "unavailable"
        prometheus = "unavailable"
        try:
            env = load_env("docker_pg")
            executor = PostgresExecutor(env)
            try:
                postgresql = "healthy" if executor.health() else "unavailable"
            finally:
                executor.close()
        except Exception:
            postgresql = "unavailable"
        try:
            prometheus_url = os.getenv("DBSLOWGEN_PROMETHEUS_URL", "http://prometheus:9090")
            with urlopen(prometheus_url.rstrip("/") + "/-/ready", timeout=1.0) as response:
                prometheus = "healthy" if response.status == 200 else "unavailable"
        except Exception:
            prometheus = "unavailable"
        overall = "healthy" if postgresql == "healthy" and prometheus == "healthy" else "degraded"
        return {
            "status": overall,
            "components": {
                "api": "healthy",
                "configuration": "healthy",
                "postgresql": postgresql,
                "prometheus": prometheus,
                "store": "healthy",
            },
        }

    def capabilities(self) -> dict[str, Any]:
        return {
            "api_version": "v1",
            "mechanisms": registered_ids(),
            "metrics": list(CORE_METRICS),
            "execution_modes": ["preview", "dry_run", "benchmark"],
            "primary_collector": "prometheus",
            "benchmark_mode": "postgresql_executor_connected",
        }

    def mechanism_list(self) -> list[dict[str, Any]]:
        return [asdict(spec) for spec in self.mechanisms.values()]

    def mechanism(self, mechanism_id: str) -> dict[str, Any] | None:
        spec = self.mechanisms.get(mechanism_id)
        return asdict(spec) if spec else None

    def metric_catalog(self) -> list[str]:
        return list(CORE_METRICS)

    def metrics_snapshot(self) -> dict[str, Any]:
        """只从 Prometheus 主通道读取监控页需要的最新指标。"""

        source = PrometheusSource(os.getenv("DBSLOWGEN_PROMETHEUS_URL", "http://prometheus:9090"))
        items = []
        for metric in CORE_METRICS:
            error = "Prometheus 没有返回数据"
            try:
                value = source.read(metric)
                availability = "available" if value is not None else "unavailable"
            except Exception as exc:
                value = None
                availability = "unavailable"
                error = str(exc)
            item = {
                "metric": metric,
                "value": value,
                "source": "prometheus",
                "availability": availability,
            }
            if availability == "unavailable":
                item["error"] = error
            items.append(item)
        return {"items": items, "source": "prometheus", "primary": "Prometheus + postgres_exporter"}

    def scenario_list(self) -> list[dict[str, Any]]:
        builtin: list[dict[str, Any]] = []
        for path in sorted((self.layout.config / "scenario").glob("*.yaml")):
            try:
                scenario = load_scenario(path.stem)
            except (ConfigError, OSError):
                continue
            scenario = dict(scenario)
            scenario["source"] = "builtin"
            scenario["editable"] = False
            scenario["version"] = int(scenario.get("version", 1))
            builtin.append(scenario)
        with self._lock:
            user_scenarios = [
                {**scenario, "source": "user", "editable": True}
                for scenario in self.scenarios.values()
            ]
        return builtin + user_scenarios

    def create_scenario(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            scenario_id = str(payload.get("scenario_id") or stable_id("scenario", payload))
            scenario = dict(payload)
            scenario["scenario_id"] = scenario_id
            scenario["version"] = int(scenario.get("version", 1))
            scenario["source"] = "user"
            scenario["editable"] = True
            self.scenarios[scenario_id] = scenario
            self._persist_runtime_state()
            return dict(scenario)

    def copy_scenario(self, scenario_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._lock:
            source = self.get_scenario(scenario_id)
            if source is None:
                raise KeyError("场景不存在")
            payload = payload or {}
            new_id = str(payload.get("scenario_id") or f"{scenario_id}-copy")
            if new_id in self.scenarios or any(item.get("scenario_id") == new_id for item in self.scenario_list()):
                suffix = 2
                candidate = f"{new_id}-{suffix}"
                while candidate in self.scenarios or any(item.get("scenario_id") == candidate for item in self.scenario_list()):
                    suffix += 1
                    candidate = f"{new_id}-{suffix}"
                new_id = candidate
            copied = json.loads(json.dumps(source, ensure_ascii=False))
            copied["scenario_id"] = new_id
            copied["name"] = payload.get("name") or f"{source.get('name', scenario_id)}（副本）"
            copied["version"] = 1
            copied["source"] = "user"
            copied["editable"] = True
            self.scenarios[new_id] = copied
            self._persist_runtime_state()
            return dict(copied)

    def update_scenario(self, scenario_id: str, payload: dict[str, Any], version: int | None = None) -> dict[str, Any]:
        with self._lock:
            scenario = self.scenarios.get(scenario_id)
            if scenario is None:
                raise KeyError("场景不存在或不是可编辑草稿")
            current_version = int(scenario.get("version", 1))
            if version is not None and version != current_version:
                raise ValueError(f"场景版本冲突，当前版本为 {current_version}")
            updated = dict(payload)
            updated["scenario_id"] = scenario_id
            updated["version"] = current_version + 1
            self.scenarios[scenario_id] = updated
            self._persist_runtime_state()
            return dict(updated)

    def get_scenario(self, scenario_id: str) -> dict[str, Any] | None:
        with self._lock:
            if scenario_id in self.scenarios:
                return {**self.scenarios[scenario_id], "source": "user", "editable": True}
        try:
            scenario = load_scenario(scenario_id)
            return {**scenario, "source": "builtin", "editable": False, "version": int(scenario.get("version", 1))}
        except (ConfigError, OSError):
            return None

    def validate_scenario(self, scenario_id: str) -> dict[str, Any]:
        scenario = self.get_scenario(scenario_id)
        if scenario is None:
            return {"valid": False, "errors": ["场景不存在"]}
        errors = validate_scenario(scenario, self.mechanisms)
        return {"valid": not errors, "errors": errors}

    def preview_scenario(self, scenario_id: str) -> dict[str, Any]:
        scenario = self.get_scenario(scenario_id)
        if scenario is None:
            raise KeyError("场景不存在")
        return self.preview_scenario_payload(scenario)

    def preview_scenario_payload(self, scenario: dict[str, Any]) -> dict[str, Any]:
        scenario = dict(scenario)
        scenario.setdefault("scenario_id", "preview-scenario")
        errors = validate_scenario(scenario, self.mechanisms)
        if errors:
            return {"valid": False, "errors": errors, "sample_count": 0, "items": []}
        env = load_env(str(scenario.get("env", scenario.get("env_id", "local_pg"))))
        samples = Orchestrator(scenario, env, self.mechanisms).plan()
        details = []
        for sample in samples:
            handler = get_handler(sample.mechanism_id)
            fixture = handler.setup(sample.params, sample.sample_id)
            generated = Generator().generate(sample, handler, fixture)
            details.append({
                "sample": asdict(sample),
                "fixture": asdict(fixture),
                "baseline_sql": [unit.sql_text for unit in generated.baseline_units],
                "target_sql": [unit.sql_text for unit in generated.target_units],
                "actors": [asdict(actor) for actor in handler.actors(sample.params, fixture)],
            })
        return {
            "valid": True,
            "sample_count": len(samples),
            "items": [asdict(sample) for sample in samples],
            "details": details,
        }

    def create_run(self, payload: dict[str, Any]) -> dict[str, Any]:
        scenario_id_value = payload.get("scenario_id")
        if not scenario_id_value:
            raise ValidationError("scenario_id 不能为空")
        scenario_id = str(scenario_id_value)
        with self._lock:
            if self.get_scenario(scenario_id) is None:
                raise KeyError("场景不存在")
            run_id = stable_id("run", [scenario_id, len(self.runs), payload])
            run = {
                "run_id": run_id,
                "scenario_id": scenario_id,
                "status": "draft",
                "execution_mode": payload.get("execution_mode", "benchmark"),
                "progress": {"total": 0, "completed": 0, "failed": 0, "percent": 0.0},
                "current_sample_id": None,
                "version": 1,
                "summary": None,
            }
            self.runs[run_id] = run
            self.events[run_id] = []
            self._persist_runtime_state()
            self._event(run_id, "run.status", run_id, {"status": "draft"})
            return dict(run)

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            run = self.runs.get(run_id)
            return dict(run) if run is not None else None

    def run_list(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(run) for run in self.runs.values()]

    def start_run(self, run_id: str) -> dict[str, Any]:
        with self._lock:
            run = self._require_run(run_id)
            status = run["status"]
            if status not in {"draft", "queued", "failed"}:
                raise ValueError(
                    f"当前运行状态为 {status}，只允许从 draft、queued 或 failed 启动"
                )
            active = next(
                (item for item in self.runs.values() if item.get("status") == "running"),
                None,
            )
            if active is not None:
                raise ValueError(
                    f"已有运行 {active['run_id']} 正在执行，请等待完成后再启动"
                )
            try:
                scenario = self.scenarios.get(run["scenario_id"]) or load_scenario(
                    run["scenario_id"]
                )
            except Exception as exc:
                run["status"] = "failed"
                run["error"] = {"code": "SCENARIO_LOAD_FAILED", "message": str(exc)}
                self._event(run_id, "run.error", run_id, run["error"])
                self._persist_runtime_state()
                return dict(run)

            started_at = time.time()
            run["started_at"] = started_at
            run["completed_at"] = None
            run["monitoring_from"] = started_at - 30
            run["monitoring_to"] = None
            run["error"] = None
            run["status"] = "running"
            self._event(run_id, "run.status", run_id, {"status": "running"})
            self._persist_runtime_state()

            worker = threading.Thread(
                target=self._execute_run,
                args=(run_id, dict(scenario), run["execution_mode"]),
                name=f"dbslowgen-{run_id[:12]}",
                daemon=True,
            )
            self._workers[run_id] = worker
            try:
                worker.start()
            except RuntimeError as exc:
                self._workers.pop(run_id, None)
                run["status"] = "failed"
                run["error"] = {"code": "WORKER_START_FAILED", "message": str(exc)}
                self._event(run_id, "run.error", run_id, run["error"])
                self._persist_runtime_state()
            return dict(run)

    def _execute_run(
        self,
        run_id: str,
        scenario: dict[str, Any],
        execution_mode: str,
    ) -> None:
        store_path = self.layout.registry / (run_id + ".sqlite3")
        try:
            if execution_mode == "benchmark":
                summary = run_benchmark(scenario, store_path)
            else:
                summary = run_offline(scenario, store_path)
        except Exception as exc:
            error_code = (
                "BENCHMARK_EXECUTION_FAILED"
                if execution_mode == "benchmark"
                else "RUN_EXECUTION_FAILED"
            )
            with self._lock:
                run = self.runs.get(run_id)
                if run is not None and run.get("status") == "running":
                    run["status"] = "failed"
                    run["error"] = {"code": error_code, "message": str(exc)}
                    self._event(run_id, "run.error", run_id, run["error"])
                    self._persist_runtime_state()
        else:
            with self._lock:
                run = self.runs.get(run_id)
                if run is not None and run.get("status") == "running":
                    completed_at = time.time()
                    run["status"] = "completed"
                    run["completed_at"] = completed_at
                    run["monitoring_to"] = completed_at + 30
                    run["progress"] = {
                        "total": summary.sample_count,
                        "completed": summary.sample_count,
                        "failed": summary.invalid_count,
                        "percent": 100.0,
                    }
                    run["summary"] = summary.as_dict()
                    if summary.labels:
                        run["current_sample_id"] = summary.labels[-1]["sample_id"]
                    self._event(run_id, "run.progress", run_id, run["progress"])
                    self._event(run_id, "run.completed", run_id, {"status": "completed"})
                    self._persist_runtime_state()
        finally:
            with self._lock:
                self._workers.pop(run_id, None)

    def pause_run(self, run_id: str) -> dict[str, Any]:
        with self._lock:
            run = self._require_run(run_id)
            if run["status"] not in {"draft", "queued", "failed"}:
                raise ValueError("当前运行只能在样本边界暂停")
            run["status"] = "paused"
            self._event(run_id, "run.status", run_id, {"status": "paused"})
            self._persist_runtime_state()
            return dict(run)

    def resume_run(self, run_id: str) -> dict[str, Any]:
        with self._lock:
            run = self._require_run(run_id)
            if run["status"] != "paused":
                raise ValueError("当前运行不处于 paused 状态")
            run["status"] = "queued"
            self._event(run_id, "run.status", run_id, {"status": "queued"})
            self._persist_runtime_state()
            return dict(run)

    def cancel_run(self, run_id: str) -> dict[str, Any]:
        with self._lock:
            run = self._require_run(run_id)
            if run["status"] == "running":
                raise ValueError("运行正在后台执行，暂不支持取消，请等待完成")
            if run["status"] in {"completed", "canceled"}:
                raise ValueError("当前运行已结束，不能取消")
            run["status"] = "canceled"
            self._event(run_id, "run.status", run_id, {"status": "canceled"})
            self._persist_runtime_state()
            return dict(run)

    def retry_run(self, run_id: str) -> dict[str, Any]:
        with self._lock:
            run = self._require_run(run_id)
            if run["status"] != "failed":
                raise ValueError("只有 failed 运行可以重试")
            run["status"] = "queued"
            run["error"] = None
            self._event(run_id, "run.status", run_id, {"status": "queued"})
            self._persist_runtime_state()
            return dict(run)

    def run_samples(self, run_id: str) -> list[dict[str, Any]]:
        with self._lock:
            run = self.runs.get(run_id)
            if run is None:
                raise KeyError("运行不存在")
            if not run.get("summary"):
                return []
            return list(run["summary"].get("labels", []))

    def sample(self, sample_id: str) -> dict[str, Any] | None:
        with self._lock:
            for run in self.runs.values():
                if not run.get("summary"):
                    continue
                for label in run["summary"].get("labels", []):
                    if label.get("sample_id") == sample_id:
                        return label
        return None

    def sample_details(self, sample_id: str) -> dict[str, Any] | None:
        with self._lock:
            runs = [dict(run) for run in self.runs.values()]
        candidates = [(run, self.layout.registry / (run["run_id"] + ".sqlite3")) for run in runs]
        known_paths = {path for _, path in candidates}
        candidates.extend((None, path) for path in self.layout.registry.glob("*.sqlite3") if path not in known_paths)
        for run, path in candidates:
            if not path.exists():
                continue
            with Store(path) as store:
                sample = store.get_sample(sample_id)
                if sample:
                    metrics = store.metrics(sample_id)
                    snapshot = store.get_snapshot(sample_id) or build_snapshot(metrics)
                    if snapshot.get("grafana") is None:
                        snapshot = build_snapshot(metrics)
                    if snapshot.get("items"):
                        store.save_snapshot(sample_id, snapshot)
                    run_data = None if run is None else {
                        "run_id": run["run_id"],
                        "started_at": run.get("started_at"),
                        "completed_at": run.get("completed_at"),
                        "monitoring_from": run.get("monitoring_from"),
                        "monitoring_to": run.get("monitoring_to"),
                    }
                    return {
                        "sample": sample,
                        "label": store.get_label(sample_id),
                        "execution": store.get_execution_log(sample_id),
                        "metrics": metrics,
                        "snapshot": snapshot,
                        "run": run_data,
                    }
        return None

    def sample_sql(self, sample_id: str) -> dict[str, Any] | None:
        details = self.sample_details(sample_id)
        if details is None:
            return None
        entries = details.get("execution", {}).get("entries", [])
        return {
            "sample_id": sample_id,
            "items": [
                {
                    "gen_id": entry.get("gen_id"),
                    "role": entry.get("role"),
                    "phase": entry.get("phase"),
                    "attempt": entry.get("attempt"),
                    "latency_ms": entry.get("latency_ms"),
                    "error": entry.get("error"),
                    "sql_text": None,
                    "note": "SQL 文本未在当前 Store 版本持久化，仅返回执行元数据",
                }
                for entry in entries
            ],
        }

    def rejudge_sample(self, sample_id: str) -> dict[str, Any]:
        details = self.sample_details(sample_id)
        if details is None:
            raise KeyError("样本不存在")
        execution_data = details.get("execution")
        if not execution_data:
            raise ValueError("样本缺少执行日志，无法重判定")
        execution = ExecutionLog(
            sample_id=execution_data["sample_id"],
            entries=[
                ExecutionEntry(
                    gen_id=item["gen_id"],
                    role=SqlRole(item["role"]),
                    attempt=int(item["attempt"]),
                    latency_ms=item.get("latency_ms"),
                    error=item.get("error"),
                    phase=item.get("phase", "target"),
                )
                for item in execution_data.get("entries", [])
            ],
            notes=list(execution_data.get("notes", [])),
            windows=list(execution_data.get("windows", [])),
            actor_reports=list(execution_data.get("actor_reports", [])),
        )
        metrics = [MetricPoint(**item) for item in details.get("metrics", [])]
        previous = details.get("label") or {}
        label = MechanismLabel(
            sample_id=sample_id,
            expected_mechanism=str(previous.get("expected_mechanism", "unknown")),
        )
        from dbslowgen.m5_judge.judge import judge

        label = judge(execution, label.expected_mechanism, metrics)
        with self._lock:
            run_ids = [run["run_id"] for run in self.runs.values()]
        for run_id in run_ids:
            path = self.layout.registry / (run_id + ".sqlite3")
            if path.exists():
                with Store(path) as store:
                    if store.get_sample(sample_id):
                        store.save_label(label)
                        return asdict(label)
        return asdict(label)

    def events_for(self, run_id: str) -> list[dict[str, Any]]:
        with self._lock:
            if run_id not in self.runs:
                raise KeyError("运行不存在")
            return list(self.events.get(run_id, []))

    def list_datasets(self) -> list[dict[str, Any]]:
        return list(self.datasets.values())

    def create_dataset(self, payload: dict[str, Any]) -> dict[str, Any]:
        source_run_ids = [str(item) for item in payload.get("source_run_ids", [])]
        if not source_run_ids:
            raise ValidationError("source_run_ids 不能为空")
        records: list[dict[str, Any]] = []
        with self._lock:
            for run_id in source_run_ids:
                run = self.runs.get(run_id)
                if run is None or not run.get("summary"):
                    raise KeyError("运行不存在或尚未完成")
                records.extend(run["summary"].get("labels", []))
        dataset_id = stable_id("dataset", [source_run_ids, payload.get("filters", {})])
        dataset = {
            "dataset_id": dataset_id,
            "name": payload.get("name", dataset_id),
            "source_run_ids": source_run_ids,
            "records": records,
            "sample_count": len(records),
            "validity": validate_labels(records),
            "created_at": datetime.now(timezone.utc).isoformat(),
            "version": 1,
        }
        self.datasets[dataset_id] = dataset
        return {key: value for key, value in dataset.items() if key != "records"}

    def get_dataset(self, dataset_id: str) -> dict[str, Any] | None:
        dataset = self.datasets.get(dataset_id)
        if dataset is None:
            return None
        return {key: value for key, value in dataset.items() if key != "records"}

    def validate_dataset(self, dataset_id: str) -> dict[str, Any]:
        dataset = self.datasets.get(dataset_id)
        if dataset is None:
            raise KeyError("数据集不存在")
        result = validate_labels(dataset["records"])
        dataset["validity"] = result
        return {"dataset_id": dataset_id, **result}

    def export_dataset(self, dataset_id: str, format_name: str) -> Path:
        dataset = self.datasets.get(dataset_id)
        if dataset is None:
            raise KeyError("数据集不存在")
        output = self.layout.root / "data" / "datasets" / f"{dataset_id}.{format_name}"
        export_records(dataset["records"], output, format_name)
        return output

    def create_analysis_job(self, payload: dict[str, Any]) -> dict[str, Any]:
        dataset_id = str(payload.get("dataset_id", ""))
        dataset = self.datasets.get(dataset_id)
        if dataset is None:
            raise KeyError("数据集不存在")
        job_id = stable_id("analysis", [dataset_id, payload.get("analysis_types", [])])
        report = build_report(dataset["records"], dataset_id)
        self.reports[report["report_id"]] = report
        job = {"job_id": job_id, "dataset_id": dataset_id, "status": "completed", "report_id": report["report_id"], "analysis_types": payload.get("analysis_types", [])}
        self.analysis_jobs[job_id] = job
        return job

    def get_analysis_job(self, job_id: str) -> dict[str, Any] | None:
        return self.analysis_jobs.get(job_id)

    def get_report(self, report_id: str) -> dict[str, Any] | None:
        return self.reports.get(report_id)

    def list_reports(self) -> list[dict[str, Any]]:
        return list(self.reports.values())

    def _event(self, run_id: str, event_type: str, resource_id: str, payload: dict[str, Any]) -> None:
        with self._lock:
            event = {
                "event_id": stable_id("event", [run_id, len(self.events.get(run_id, [])), event_type, resource_id]),
                "run_id": run_id,
                "event_type": event_type,
                "occurred_at": "generated-at-runtime",
                "resource_id": resource_id,
                "payload": payload,
            }
            self.events.setdefault(run_id, []).append(event)

    def _require_run(self, run_id: str) -> dict[str, Any]:
        run = self.runs.get(run_id)
        if run is None:
            raise KeyError("运行不存在")
        return run
