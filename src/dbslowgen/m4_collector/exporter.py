"""为 Prometheus 提供自定义指标的最小 HTTP 服务。"""

from http.server import BaseHTTPRequestHandler, HTTPServer

import psutil


def _metrics_payload() -> bytes:
    cpu_percent = psutil.cpu_percent(interval=None)
    load1 = psutil.getloadavg()[0] if hasattr(psutil, "getloadavg") else 0.0
    disk = psutil.disk_io_counters()
    read_bytes = disk.read_bytes if disk else 0
    write_bytes = disk.write_bytes if disk else 0
    io_wait = getattr(psutil.cpu_times_percent(interval=None), "iowait", 0.0)
    lines = [
        "# HELP dbslowgen_exporter_up Framework exporter status",
        "# TYPE dbslowgen_exporter_up gauge",
        "dbslowgen_exporter_up 1",
        "# HELP dbslowgen_os_cpu_percent Sender CPU utilization",
        "# TYPE dbslowgen_os_cpu_percent gauge",
        f"dbslowgen_os_cpu_percent {cpu_percent}",
        "# HELP dbslowgen_os_cpu_load1 Sender one minute load average",
        "# TYPE dbslowgen_os_cpu_load1 gauge",
        f"dbslowgen_os_cpu_load1 {load1}",
        "# HELP dbslowgen_os_disk_read_bytes Sender cumulative disk reads",
        "# TYPE dbslowgen_os_disk_read_bytes counter",
        f"dbslowgen_os_disk_read_bytes {read_bytes}",
        "# HELP dbslowgen_os_disk_write_bytes Sender cumulative disk writes",
        "# TYPE dbslowgen_os_disk_write_bytes counter",
        f"dbslowgen_os_disk_write_bytes {write_bytes}",
        "# HELP dbslowgen_os_io_wait_percent Sender IO wait percentage",
        "# TYPE dbslowgen_os_io_wait_percent gauge",
        f"dbslowgen_os_io_wait_percent {io_wait}",
    ]
    return ("\n".join(lines) + "\n").encode("utf-8")


class MetricsHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path != "/metrics":
            self.send_response(404)
            self.end_headers()
            return
        payload = _metrics_payload()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format: str, *args: object) -> None:
        return None


def serve(host: str = "0.0.0.0", port: int = 9100) -> None:
    # TODO: 将 M4 的实验窗口指标暴露为正式 Prometheus 指标。
    HTTPServer((host, port), MetricsHandler).serve_forever()
