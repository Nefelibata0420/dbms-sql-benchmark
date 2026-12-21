def diversity_report(labels: list[dict]) -> dict:
    confirmed = [item for item in labels if item.get("verdict") == "confirmed"]
    mechanisms = sorted({item.get("expected_mechanism") for item in confirmed})
    ratios = [item["latency_ratio"] for item in confirmed if item.get("latency_ratio") is not None]
    grades = sorted({item.get("slow_grade") for item in confirmed if item.get("slow_grade")})
    counts = {mechanism: sum(1 for item in confirmed if item.get("expected_mechanism") == mechanism) for mechanism in mechanisms}
    all_mechanisms = sorted({item.get("expected_mechanism") for item in labels if item.get("expected_mechanism")})
    all_grades = sorted({item.get("slow_grade") for item in labels if item.get("slow_grade")})
    grade_counts = {grade: sum(1 for item in confirmed if item.get("slow_grade") == grade) for grade in all_grades}
    purity = sum(item.get("expected_mechanism") in item.get("matched_mechanisms", []) for item in confirmed) / len(confirmed) if confirmed else 0.0
    return {
        "sample_count": len(labels),
        "confirmed_count": len(confirmed),
        "mechanism_count": len(mechanisms),
        "mechanisms": mechanisms,
        "mechanism_balance": counts,
        "mechanism_coverage": len(mechanisms) / len(all_mechanisms) if all_mechanisms else 0.0,
        "mechanism_purity": purity,
        "latency_ratio_span": [min(ratios), max(ratios)] if ratios else [],
        "slow_grades": grades,
        "slow_grade_distribution": grade_counts,
        "response_c": {
            "latency_ratio_min": min(ratios) if ratios else None,
            "latency_ratio_max": max(ratios) if ratios else None,
            "latency_ratio_mean": sum(ratios) / len(ratios) if ratios else None,
            "grade_count": len(grades),
        },
        # TODO: 增加 B 类机理可分性和 C 类响应形态的正式统计量。
    }
