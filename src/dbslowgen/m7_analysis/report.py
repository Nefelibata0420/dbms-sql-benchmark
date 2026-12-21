import json
from pathlib import Path
from typing import Any

from dbslowgen.m7_analysis.diversity import diversity_report
from dbslowgen.m7_analysis.validity import validate_labels

def write_report(report: dict, output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


def build_report(labels: list[dict], dataset_id: str = "offline-dataset") -> dict[str, Any]:
    """组装 M7 的 B+C 多样性、有效性和报告元数据。"""

    return {
        "report_id": "report-" + dataset_id,
        "dataset_id": dataset_id,
        "report_type": "diversity_and_validity",
        "b_metrics": diversity_report(labels),
        "c_metrics": diversity_report(labels).get("response_c", {}),
        "validity": validate_labels(labels),
        "model_validation": {
            "status": "pending",
            "note": "TODO: 接入诊断模型和留出机理、留出强度实验",
        },
        "artifact_urls": [],
    }
