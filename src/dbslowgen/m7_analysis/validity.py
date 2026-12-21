"""M7 数据集有效性验证接口。"""


def validate_labels(labels: list[dict]) -> dict:
    """检查标签是否具备强度结果和期望机理。"""
    valid = [
        item for item in labels
        if item.get("expected_mechanism") and item.get("latency_ratio") is not None and item.get("verdict") == "confirmed"
    ]
    invalid = [item for item in labels if item not in valid]
    missing_latency = [item for item in labels if item.get("latency_ratio") is None]
    missing_signal_evidence = [
        item for item in labels
        if item.get("verdict") == "confirmed"
        and item.get("evidence", {}).get("signals", {}).get("gate_applied")
        and not item.get("evidence", {}).get("signals", {}).get("passed")
    ]
    return {
        "total": len(labels),
        "valid": len(valid),
        "invalid": len(invalid),
        "valid_rate": len(valid) / len(labels) if labels else 0.0,
        "missing_latency": len(missing_latency),
        "signal_gate_failures": len(missing_signal_evidence),
    }
