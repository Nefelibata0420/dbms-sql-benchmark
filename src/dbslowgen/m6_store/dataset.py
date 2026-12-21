"""M6 数据集导出接口。"""

import csv
import json
from pathlib import Path
from typing import Any


def export_json(records: list[dict], output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")


def export_csv(records: list[dict], output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    fields = sorted({key for record in records for key in record})
    with output.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(records)


def export_records(records: list[dict], output: Path, format_name: str) -> None:
    """按接口层格式参数导出数据集。"""

    if format_name == "json":
        export_json(records, output)
        return
    if format_name == "csv":
        export_csv(records, output)
        return
    if format_name == "parquet":
        raise NotImplementedError("TODO: 接入 parquet 依赖后实现导出")
    raise ValueError(f"不支持的数据集格式: {format_name}")
