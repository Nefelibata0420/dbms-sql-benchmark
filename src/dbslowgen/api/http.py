"""标准库 HTTP API 适配器。"""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from dbslowgen.api.service import ApiService
from dbslowgen.common.errors import ValidationError


def _send_json(handler: BaseHTTPRequestHandler, status: int, payload: dict) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Access-Control-Allow-Origin", "*")
    handler.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, OPTIONS")
    handler.send_header("Access-Control-Allow-Headers", "Content-Type, Idempotency-Key")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def _envelope(request_id: str, data) -> dict:
    return {"request_id": request_id, "data": data}


def _read_json(handler: BaseHTTPRequestHandler) -> dict:
    length = int(handler.headers.get("Content-Length", "0"))
    if length == 0:
        return {}
    return json.loads(handler.rfile.read(length).decode("utf-8"))


class ApiHandler(BaseHTTPRequestHandler):
    service: ApiService

    def do_GET(self) -> None:
        self._dispatch("GET")

    def do_POST(self) -> None:
        self._dispatch("POST")

    def do_PUT(self) -> None:
        self._dispatch("PUT")

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Idempotency-Key")
        self.end_headers()

    def _dispatch(self, method: str) -> None:
        request_id = "req-local"
        parsed = urlparse(self.path)
        path = parsed.path.removeprefix("/api/v1").rstrip("/") or "/"
        try:
            status, data = self._route(method, path, parse_qs(parsed.query))
            if status == 200 and isinstance(data, dict) and data.get("_sse"):
                self._send_sse(data["events"])
                return
            if status == 200 and isinstance(data, dict) and data.get("_file") is not None:
                body = data["_file"]
                self.send_response(200)
                self.send_header("Content-Type", data.get("content_type", "application/octet-stream"))
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            _send_json(self, status, _envelope(request_id, data))
        except KeyError as exc:
            _send_json(self, 404, {"request_id": request_id, "error": {"code": "NOT_FOUND", "message": str(exc)}})
        except ValidationError as exc:
            _send_json(self, 422, {"request_id": request_id, "error": {"code": "VALIDATION_ERROR", "message": str(exc)}})
        except ValueError as exc:
            _send_json(self, 409, {"request_id": request_id, "error": {"code": "STATE_CONFLICT", "message": str(exc)}})
        except Exception as exc:
            _send_json(self, 500, {"request_id": request_id, "error": {"code": "INTERNAL_ERROR", "message": str(exc)}})

    def _route(self, method: str, path: str, query: dict[str, list[str]]):
        if method == "GET" and path == "/system/health":
            return 200, self.service.health()
        if method == "GET" and path == "/system/capabilities":
            return 200, self.service.capabilities()
        if method == "GET" and path == "/mechanisms":
            return 200, {"items": self.service.mechanism_list()}
        if method == "GET" and path.startswith("/mechanisms/"):
            result = self.service.mechanism(path.split("/", 2)[2])
            if result is None:
                raise KeyError("机理不存在")
            return 200, result
        if method == "GET" and path == "/metrics/catalog":
            return 200, {"items": self.service.metric_catalog()}
        if method == "GET" and path == "/metrics/snapshot":
            return 200, self.service.metrics_snapshot()
        if method == "GET" and path == "/scenarios":
            return 200, {"items": self.service.scenario_list(), "total": len(self.service.scenario_list())}
        if method == "POST" and path == "/scenarios":
            return 201, self.service.create_scenario(_read_json(self))
        if method == "POST" and path == "/scenarios/preview":
            return 200, self.service.preview_scenario_payload(_read_json(self))
        if method in {"GET", "POST", "PUT"} and path.startswith("/scenarios/"):
            parts = path.split("/")
            scenario_id = parts[2]
            if method == "POST" and len(parts) == 4 and parts[3] == "validate":
                return 200, self.service.validate_scenario(scenario_id)
            if method == "POST" and len(parts) == 4 and parts[3] == "preview":
                return 200, self.service.preview_scenario(scenario_id)
            if method == "POST" and len(parts) == 4 and parts[3] == "copy":
                return 201, self.service.copy_scenario(scenario_id, _read_json(self))
            if method == "PUT" and len(parts) == 3:
                version = (query.get("version") or [None])[0]
                return 200, self.service.update_scenario(scenario_id, _read_json(self), int(version) if version is not None else None)
            if method != "GET":
                raise KeyError("接口不存在")
            result = self.service.get_scenario(scenario_id)
            if result is None:
                raise KeyError("场景不存在")
            return 200, result
        if method == "POST" and path == "/runs":
            return 201, self.service.create_run(_read_json(self))
        if method == "GET" and path == "/runs":
            runs = self.service.run_list()
            return 200, {"items": runs, "total": len(runs)}
        if method in {"GET", "POST"} and path.startswith("/runs/"):
            parts = path.split("/")
            run_id = parts[2]
            if method == "POST" and len(parts) == 4 and parts[3] == "start":
                return 202, self.service.start_run(run_id)
            if method == "POST" and len(parts) == 4 and parts[3] == "pause":
                return 202, self.service.pause_run(run_id)
            if method == "POST" and len(parts) == 4 and parts[3] == "resume":
                return 202, self.service.resume_run(run_id)
            if method == "POST" and len(parts) == 4 and parts[3] == "cancel":
                return 202, self.service.cancel_run(run_id)
            if method == "POST" and len(parts) == 4 and parts[3] == "retry":
                return 202, self.service.retry_run(run_id)
            if method == "GET" and len(parts) == 4 and parts[3] == "samples":
                return 200, {"items": self.service.run_samples(run_id)}
            if method == "GET" and len(parts) == 4 and parts[3] == "events":
                return 200, {"_sse": True, "events": self.service.events_for(run_id)}
            if method == "GET" and len(parts) == 4 and parts[3] == "artifacts":
                if self.service.get_run(run_id) is None:
                    raise KeyError("运行不存在")
                return 200, {"items": []}
            if method != "GET":
                raise KeyError("接口不存在")
            result = self.service.get_run(run_id)
            if result is None:
                raise KeyError("运行不存在")
            return 200, result
        if method == "GET" and path == "/datasets":
            return 200, {"items": self.service.list_datasets(), "total": len(self.service.list_datasets())}
        if method == "POST" and path == "/datasets":
            return 202, self.service.create_dataset(_read_json(self))
        if path.startswith("/datasets/"):
            parts = path.split("/")
            dataset_id = parts[2]
            if method == "GET" and len(parts) == 3:
                result = self.service.get_dataset(dataset_id)
                if result is None:
                    raise KeyError("数据集不存在")
                return 200, result
            if method == "POST" and len(parts) == 4 and parts[3] == "validate":
                return 202, self.service.validate_dataset(dataset_id)
            if method == "GET" and len(parts) == 4 and parts[3] == "export":
                format_name = (query.get("format") or ["json"])[0]
                output = self.service.export_dataset(dataset_id, format_name)
                return 200, {"_file": output.read_bytes(), "content_type": "application/octet-stream"}
        if method == "POST" and path == "/analysis/jobs":
            return 202, self.service.create_analysis_job(_read_json(self))
        if method == "GET" and path.startswith("/analysis/jobs/"):
            result = self.service.get_analysis_job(path.split("/")[3])
            if result is None:
                raise KeyError("分析任务不存在")
            return 200, result
        if method == "GET" and path == "/reports":
            return 200, {"items": self.service.list_reports(), "total": len(self.service.list_reports())}
        if method == "GET" and path.startswith("/reports/"):
            parts = path.split("/")
            report = self.service.get_report(parts[2])
            if report is None:
                raise KeyError("报告不存在")
            if len(parts) == 3:
                return 200, report
            if len(parts) == 4 and parts[3] == "artifacts":
                return 200, {"items": report.get("artifact_urls", [])}
        if method == "GET" and path.startswith("/samples/"):
            parts = path.split("/")
            sample_id = parts[2]
            details = self.service.sample_details(sample_id)
            if details is None:
                raise KeyError("样本不存在")
            if len(parts) == 3:
                return 200, details
            if parts[3] == "execution":
                return 200, details["execution"]
            if parts[3] == "metrics":
                return 200, {"items": details["metrics"]}
            if parts[3] == "timeline":
                return 200, {"items": details.get("metrics", []), "windows": details["label"].get("evidence", {}).get("windows", []), "snapshot": details.get("snapshot")}
            if parts[3] == "sql":
                return 200, self.service.sample_sql(sample_id)
        if method == "POST" and path.startswith("/samples/") and path.endswith("/rejudge"):
            sample_id = path.split("/")[2]
            return 202, self.service.rejudge_sample(sample_id)
        raise KeyError("接口不存在")

    def _send_sse(self, events: list[dict]) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        for event in events:
            payload = json.dumps(event, ensure_ascii=False)
            self.wfile.write(("id: " + event["event_id"] + "\n").encode())
            self.wfile.write(("event: " + event["event_type"] + "\n").encode())
            self.wfile.write(("data: " + payload + "\n\n").encode())
        self.wfile.flush()

    def log_message(self, format: str, *args) -> None:
        return None


def serve_api(host: str = "0.0.0.0", port: int = 8080, service: ApiService | None = None) -> None:
    api_service = service or ApiService()

    class BoundHandler(ApiHandler):
        pass

    BoundHandler.service = api_service
    ThreadingHTTPServer((host, port), BoundHandler).serve_forever()
