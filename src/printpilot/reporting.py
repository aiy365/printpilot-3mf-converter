from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .analysis import ProjectSnapshot, Risk
from .planning import CandidatePlan
from .slicing import SlicingResult


def format_duration(seconds: float) -> str:
    total = int(round(seconds))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}h {minutes:02d}m {secs:02d}s"
    return f"{minutes}m {secs:02d}s"


def _feature_seconds(result: SlicingResult, name: str) -> float:
    return sum(plate.feature_seconds.get(name, 0.0) for plate in result.plates)


def _number(value: object, fallback: float = 0.0) -> float:
    try:
        return float(str(value).rstrip("%"))
    except (TypeError, ValueError):
        return fallback


def _source_linear_speed_cap(snapshot: ProjectSnapshot) -> float:
    max_volumetric_speed = _number(
        snapshot.filament_max_volumetric_speed[0]
        if snapshot.filament_max_volumetric_speed
        else 0
    )
    default_width = snapshot.widths_mm.get("line_width", 0.0)
    inner_width = snapshot.widths_mm.get("inner_wall_line_width", default_width)
    cross_section = inner_width * snapshot.layer_height_mm
    return max_volumetric_speed / cross_section if cross_section > 0 else 0.0


def nozzle_decision(
    snapshot: ProjectSnapshot,
    plans: list[CandidatePlan],
    results: list[SlicingResult],
    priority: str,
) -> dict[str, Any]:
    baseline = next(
        (result for result in results if result.plan_id == "baseline" and result.success),
        None,
    )
    candidates = [
        result for result in results if result.plan_id != "baseline" and result.success
    ]
    if baseline is None or not candidates:
        return {
            "verdict": "inconclusive",
            "recommended_plan_id": candidates[0].plan_id if candidates else None,
            "summary": "缺少成功的控制组或0.6候选，无法判断是否值得换喷嘴。",
            "reasons": [],
            "metrics": {},
        }

    plan_by_id = {plan.plan_id: plan for plan in plans}
    baseline_gap_seconds = _feature_seconds(baseline, "Gap infill")
    baseline_gap_share = (
        baseline_gap_seconds / baseline.total_seconds if baseline.total_seconds > 0 else 0.0
    )
    metrics_by_plan: dict[str, dict[str, float]] = {}
    for result in candidates:
        plan = plan_by_id[result.plan_id]
        gap_seconds = _feature_seconds(result, "Gap infill")
        metrics_by_plan[result.plan_id] = {
            "time_saving_percent": (
                (1 - result.total_seconds / baseline.total_seconds) * 100
                if baseline.total_seconds > 0
                else 0.0
            ),
            "material_saving_percent": (
                (1 - result.total_filament_g / baseline.total_filament_g) * 100
                if baseline.total_filament_g > 0
                else 0.0
            ),
            "gap_infill_seconds": gap_seconds,
            "gap_infill_share_percent": (
                gap_seconds / result.total_seconds * 100
                if result.total_seconds > 0
                else 0.0
            ),
            "wall_thickness_delta_percent": _number(
                plan.calculation.get("wall_thickness_delta_percent")
            ),
            "material_linear_speed_cap_mm_s": _number(
                plan.calculation.get("material_linear_speed_cap_mm_s")
            ),
        }

    fastest = max(
        candidates,
        key=lambda result: metrics_by_plan[result.plan_id]["time_saving_percent"],
    )
    max_time_saving = metrics_by_plan[fastest.plan_id]["time_saving_percent"]
    max_material_saving = max(
        item["material_saving_percent"] for item in metrics_by_plan.values()
    )
    preferred_id = {
        "speed": fastest.plan_id,
        "balanced": "balanced",
        "strength": "strength",
    }.get(priority, "balanced")
    if preferred_id not in metrics_by_plan:
        preferred_id = fastest.plan_id
    reference = metrics_by_plan[preferred_id]
    reference_name = plan_by_id[preferred_id].name
    source_speed_cap = _source_linear_speed_cap(snapshot)
    target_speed_cap = reference["material_linear_speed_cap_mm_s"]
    weak_benefit = max_time_saving < 15 and max_material_saving < 10
    gap_explosion = (
        reference["gap_infill_share_percent"] >= 15
        and reference["gap_infill_share_percent"] - baseline_gap_share * 100 >= 10
    )
    overbuild = reference["wall_thickness_delta_percent"] > 25
    flow_cap_drop = (
        source_speed_cap > 0 and target_speed_cap > 0 and target_speed_cap < source_speed_cap * 0.65
    )

    reasons: list[str] = []
    if weak_benefit:
        reasons.append(
            f"全部0.6候选最多只节省 {max_time_saving:.1f}% 时间、{max_material_saving:.1f}% 材料，未达到换喷嘴的默认收益门槛。"
        )
    if gap_explosion:
        reasons.append(
            f"{reference_name}的缝隙填充占比为 {reference['gap_infill_share_percent']:.1f}%，原0.4仅 {baseline_gap_share * 100:.1f}%；薄壁与0.62 mm路径不匹配。"
        )
    if overbuild:
        reasons.append(
            f"{reference_name}的墙壳比原方案厚 {reference['wall_thickness_delta_percent']:.1f}%，0.6没有减少墙数，而是在增加材料。"
        )
    if flow_cap_drop:
        reasons.append(
            f"在材料最大体积流量约束下，连续线速度上限由约 {source_speed_cap:.1f} 降至 {target_speed_cap:.1f} mm/s，抵消了层数减少。"
        )

    if priority == "strength":
        recommended = preferred_id
        verdict = "switch_0.6_for_strength"
        summary = "若目标是增厚和耐用性，可换0.6；不要把它描述为速度升级。"
    elif weak_benefit or (gap_explosion and max_time_saving < 25):
        recommended = "baseline"
        verdict = "stay_0.4"
        summary = "正式建议保持0.4 mm；当前模型从0.6获得的收益不足以抵消换喷嘴和细节风险。"
    else:
        recommended = preferred_id
        verdict = "switch_0.6"
        summary = "0.6 mm 已产生可观的时间或材料收益，可以进入实物验证。"

    return {
        "verdict": verdict,
        "recommended_plan_id": recommended,
        "summary": summary,
        "reasons": reasons,
        "thresholds": {
            "minimum_time_saving_percent": 15,
            "minimum_material_saving_percent": 10,
            "gap_infill_share_warning_percent": 15,
            "gap_infill_increase_warning_points": 10,
            "wall_overbuild_warning_percent": 25,
        },
        "metrics": {
            "source_linear_speed_cap_mm_s": source_speed_cap,
            "baseline_gap_infill_seconds": baseline_gap_seconds,
            "baseline_gap_infill_share_percent": baseline_gap_share * 100,
            "fastest_plan_id": fastest.plan_id,
            "maximum_time_saving_percent": max_time_saving,
            "maximum_material_saving_percent": max_material_saving,
            "plans": metrics_by_plan,
        },
    }


def build_payload(
    snapshot: ProjectSnapshot,
    risks: list[Risk],
    plans: list[CandidatePlan],
    results: list[SlicingResult],
    priority: str,
) -> dict[str, Any]:
    decision = nozzle_decision(snapshot, plans, results, priority)
    return {
        "schema_version": 3,
        "target": {
            "printer": "Bambu Lab A1",
            "nozzle_mm": 0.6,
            "priority": priority,
        },
        "source": snapshot.to_dict(),
        "risks": [risk.to_dict() for risk in risks],
        "plans": [plan.to_dict() for plan in plans],
        "slice_results": [result.to_dict() for result in results],
        "nozzle_decision": decision,
        "recommended_plan_id": decision["recommended_plan_id"],
        "safety": "候选方案只代表工艺取向；实际承载、耐温和寿命必须通过实物测试确认。",
    }


def write_reports(payload: dict[str, Any], output_dir: Path) -> tuple[Path, Path]:
    json_path = output_dir / "printpilot-report.json"
    markdown_path = output_dir / "printpilot-report.md"
    json_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    source = payload["source"]
    plan_by_id = {plan["plan_id"]: plan for plan in payload["plans"]}
    lines = [
        "# PrintPilot 方案对比",
        "",
        "## 原项目",
        "",
        f"- 文件：`{source['source_path']}`",
        f"- 机器：{source['printer_settings_id'] or source['printer_model']}",
        f"- 喷嘴：{source['nozzle_diameter_mm']:g} mm",
        f"- 材料：{', '.join(source['filament_types']) or '未知'}",
        f"- 原工艺：层高 {source['layer_height_mm']:g} mm，墙数 {source['wall_loops']}，填充 {source['sparse_infill_percent']:g}%",
        f"- 原物理厚度：墙壳约 {source['wall_thickness_mm']:.2f} mm，顶/底壳约 {source['top_thickness_mm']:.2f}/{source['bottom_thickness_mm']:.2f} mm",
        "",
        "## 工艺风险与待检查项",
        "",
    ]
    for risk in payload["risks"]:
        lines.append(
            f"- **{risk['severity'].upper()} · {risk['code']}**：{risk['message']} {risk['action']}"
        )
    if not payload["risks"]:
        lines.append("- 未发现预置规则覆盖的工艺风险。")

    target_filament = next(
        (
            plan["filament_profile"]
            for plan in payload["plans"]
            if plan["plan_id"] != "baseline" and plan.get("filament_profile")
        ),
        None,
    )
    if target_filament:
        temperature_range = target_filament.get("nozzle_temperature_range_c", [])
        low = temperature_range[0] if len(temperature_range) > 0 else None
        high = temperature_range[1] if len(temperature_range) > 1 else None
        lines.extend(
            [
                "",
                "## 目标耗材预设（速度硬约束）",
                "",
                f"- 预设：{target_filament['name']}",
                f"- 来源：`{target_filament['source']}`",
                f"- 厂商/材料：{target_filament['vendor']} / {target_filament['material']}",
                f"- 最大体积流量：{target_filament['max_volumetric_speed_mm3_s']} mm³/s",
                f"- 流量比例：{target_filament['flow_ratio']}",
                f"- 喷嘴温度：{target_filament['nozzle_temperature_c']} °C（范围 {low or '未知'}–{high or '未知'} °C）",
                "",
                "> 工艺预设中的 mm/s 是运动目标；切片器还会用此耗材预设的最大体积流量限制实际挤出速度。",
            ]
        )
        comparison = target_filament.get("reference_comparison")
        if comparison:
            reference = comparison["reference"]
            lines.extend(
                [
                    "",
                    "### 厂家预设兼容判断",
                    "",
                    f"- 厂家证据：{reference['name']}（`{reference['source']}`）",
                    f"- 结论：{comparison['recommendation']}",
                ]
            )
            if comparison["quality_differences"]:
                lines.append("- 仅质量偏好差异：")
                for item in comparison["quality_differences"]:
                    lines.append(
                        f"  - `{item['field']}`：厂家 {item['reference']!r} → 官方 {item['target']!r}"
                    )

    lines.extend(
        [
            "",
            "## 0.4 → 0.6 物理厚度换算",
            "",
            "| 方案 | 墙数 | 墙壳厚度 | 相对原墙壳 | 顶/底壳厚度 | 耗材理论线速上限* | 换算规则 |",
            "|---|---:|---:|---:|---:|---:|---|",
        ]
    )
    for plan in payload["plans"]:
        if plan["plan_id"] == "baseline":
            continue
        calc = plan["calculation"]
        lines.append(
            f"| {plan['name']} | {calc['target_wall_loops']} | "
            f"{calc['target_wall_thickness_mm']:.2f} mm | "
            f"{calc['wall_thickness_delta_percent']:+.1f}% | "
            f"{calc['target_top_thickness_mm']:.2f}/{calc['target_bottom_thickness_mm']:.2f} mm | "
            f"{calc['material_linear_speed_cap_mm_s']:.1f} mm/s | "
            f"{calc['rule']} |"
        )
    lines.extend(
        [
            "",
            "*理论线速上限按 `最大体积流量 ÷ (内墙线宽 × 层高)` 估算；实际速度还受特征、冷却、加速度和最小层时间限制。",
        ]
    )

    decision = payload.get("nozzle_decision", {})
    if decision:
        verdict_labels = {
            "stay_0.4": "保持 0.4 mm",
            "switch_0.6": "可以切换 0.6 mm",
            "switch_0.6_for_strength": "仅为增厚/强度切换 0.6 mm",
            "inconclusive": "证据不足",
        }
        lines.extend(
            [
                "",
                "## 喷嘴适配结论",
                "",
                f"**{verdict_labels.get(decision.get('verdict'), decision.get('verdict', '未知'))}**",
                "",
                decision.get("summary", ""),
            ]
        )
        for reason in decision.get("reasons", []):
            lines.append(f"- {reason}")

    lines.extend(
        [
            "",
            "## 实际切片对比",
            "",
            "| 方案 | 状态 | 时间 | 相对基线 | 耗材 | 相对基线 | 缝隙填充 | 产物 |",
            "|---|---:|---:|---:|---:|---:|---:|---|",
        ]
    )
    baseline = next(
        (
            item
            for item in payload["slice_results"]
            if item["plan_id"] == "baseline" and item["success"]
        ),
        None,
    )

    def delta(value: float, baseline_value: float, is_baseline: bool) -> str:
        if is_baseline:
            return "基线"
        if baseline_value <= 0:
            return "—"
        return f"{(value / baseline_value - 1) * 100:+.1f}%"

    def feature_seconds(result: dict[str, Any], name: str) -> float:
        return sum(
            float(plate.get("feature_seconds", {}).get(name, 0) or 0)
            for plate in result.get("plates", [])
        )

    for result in payload["slice_results"]:
        plan = plan_by_id[result["plan_id"]]
        artifact = result["artifact_path"] or "—"
        is_baseline = result["plan_id"] == "baseline"
        time_delta = delta(
            result["total_seconds"],
            baseline["total_seconds"] if baseline else 0,
            is_baseline,
        )
        material_delta = delta(
            result["total_filament_g"],
            baseline["total_filament_g"] if baseline else 0,
            is_baseline,
        )
        gap_seconds = feature_seconds(result, "Gap infill")
        gap_share = (
            gap_seconds / result["total_seconds"] * 100
            if result["total_seconds"] > 0
            else 0.0
        )
        lines.append(
            f"| {plan['name']} | {'成功' if result['success'] else '失败'} | "
            f"{format_duration(result['total_seconds']) if result['success'] else '—'} | "
            f"{time_delta} | {result['total_filament_g']:.2f} g | {material_delta} | "
            f"{format_duration(gap_seconds)} ({gap_share:.1f}%) | `{artifact}` |"
        )

    lines.extend(
        [
            "",
            "### 关键路径耗时",
            "",
            "| 方案 | 外墙 | 内墙 | 缝隙填充 |",
            "|---|---:|---:|---:|",
        ]
    )
    for result in payload["slice_results"]:
        if not result["success"]:
            continue
        plan = plan_by_id[result["plan_id"]]
        lines.append(
            f"| {plan['name']} | {format_duration(feature_seconds(result, 'Outer wall'))} | "
            f"{format_duration(feature_seconds(result, 'Inner wall'))} | "
            f"{format_duration(feature_seconds(result, 'Gap infill'))} |"
        )

    recommended = payload.get("recommended_plan_id")
    lines.extend(["", "## 建议", ""])
    if recommended:
        plan = plan_by_id[recommended]
        if recommended == "baseline":
            lines.append("正式建议 **保持原 0.4 mm 方案**；三个 0.6 mm 文件只作为对照，不建议为了当前目标换喷嘴。")
        else:
            lines.append(f"当前优先级下建议先在 Bambu Studio 中检查 **{plan['name']}**。")
        lines.append("")
        lines.append(plan["intent"])
        lines.append("")
        lines.append(f"注意：{plan['caution']}")
    else:
        lines.append("没有候选方案成功切片，不能给出推荐。请查看 JSON 中的错误。")

    lines.extend(
        [
            "",
            "> 自动生成的 3MF 必须在 Bambu Studio 中检查切片预览后再打印。",
            "> 参数加强不等于承重认证；实际性能需要实物测试。",
            "",
        ]
    )
    markdown_path.write_text("\n".join(lines), encoding="utf-8")
    return json_path, markdown_path
