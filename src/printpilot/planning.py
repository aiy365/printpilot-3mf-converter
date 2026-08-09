from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any

from .analysis import ProjectSnapshot


PROCESS_PROFILE_FILENAMES = {
    "fast": "0.36mm Draft @BBL A1 0.6 nozzle.json",
    "balanced": "0.30mm Standard @BBL A1 0.6 nozzle.json",
    "strength": "0.30mm Strength @BBL A1 0.6 nozzle.json",
}

FALLBACK_GEOMETRY = {
    "fast": {
        "layer_height": "0.36",
        "outer_wall_line_width": "0.62",
        "inner_wall_line_width": "0.62",
        "top_shell_layers": "3",
        "bottom_shell_layers": "3",
    },
    "balanced": {
        "layer_height": "0.30",
        "outer_wall_line_width": "0.62",
        "inner_wall_line_width": "0.62",
        "top_shell_layers": "3",
        "bottom_shell_layers": "3",
    },
    "strength": {
        "layer_height": "0.30",
        "outer_wall_line_width": "0.62",
        "inner_wall_line_width": "0.62",
        "top_shell_layers": "3",
        "bottom_shell_layers": "3",
    },
}


@dataclass(frozen=True)
class CandidatePlan:
    plan_id: str
    name: str
    intent: str
    process_profile_filename: str | None
    filament_profile: dict[str, Any] | None
    target_nozzle_mm: float
    overrides: dict[str, str]
    calculation: dict[str, Any]
    explanation: tuple[str, ...]
    caution: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _scalar(value: Any, fallback: str = "") -> str:
    if isinstance(value, list):
        return str(value[0]) if value else fallback
    return fallback if value is None else str(value)


def _number(value: Any, fallback: float = 0.0) -> float:
    try:
        return float(_scalar(value, str(fallback)).rstrip("%"))
    except ValueError:
        return fallback


def _profile_geometry(
    plan_id: str, process_profiles: dict[str, dict[str, Any]] | None
) -> dict[str, Any]:
    filename = PROCESS_PROFILE_FILENAMES[plan_id]
    if process_profiles and filename in process_profiles:
        return process_profiles[filename]
    return FALLBACK_GEOMETRY[plan_id]


def _shell_thickness(loops: int, outer_width: float, inner_width: float) -> float:
    return outer_width + max(loops - 1, 0) * inner_width if loops > 0 else 0.0


def _minimum_shell_count(
    source_thickness: float,
    outer_width: float,
    inner_width: float,
    retained_ratio: float,
) -> int:
    threshold = source_thickness * retained_ratio
    for loops in range(2, 21):
        if _shell_thickness(loops, outer_width, inner_width) + 1e-9 >= threshold:
            return loops
    return 20


def _nearest_shell_count(
    source_thickness: float, outer_width: float, inner_width: float
) -> int:
    return min(
        range(2, 21),
        key=lambda loops: (
            abs(_shell_thickness(loops, outer_width, inner_width) - source_thickness),
            loops,
        ),
    )


def _minimum_layer_count(
    source_thickness: float,
    target_layer_height: float,
    minimum_layers: int,
    retained_ratio: float,
) -> int:
    if source_thickness <= 0 or target_layer_height <= 0:
        return minimum_layers
    return max(
        minimum_layers,
        int(math.ceil((source_thickness * retained_ratio - 1e-9) / target_layer_height)),
    )


def _nearest_layer_count(
    source_thickness: float, target_layer_height: float, minimum_layers: int
) -> int:
    if source_thickness <= 0 or target_layer_height <= 0:
        return minimum_layers
    upper = max(minimum_layers + 1, int(math.ceil(source_thickness / target_layer_height)) + 2)
    return min(
        range(minimum_layers, upper + 1),
        key=lambda layers: (abs(layers * target_layer_height - source_thickness), layers),
    )


def _percent(value: float, fallback: float) -> str:
    chosen = value if value > 0 else fallback
    return f"{chosen:g}%"


def _source_geometry(snapshot: ProjectSnapshot) -> tuple[float, float, float]:
    default_width = snapshot.widths_mm.get("line_width", 0.0)
    if default_width <= 0:
        default_width = snapshot.nozzle_diameter_mm * 1.05
    outer = snapshot.widths_mm.get("outer_wall_line_width", default_width)
    inner = snapshot.widths_mm.get("inner_wall_line_width", default_width)
    loops = snapshot.wall_loops if snapshot.wall_loops > 0 else 2
    return outer, inner, _shell_thickness(loops, outer, inner)


def _candidate(
    *,
    plan_id: str,
    name: str,
    intent: str,
    retained_ratio: float | None,
    snapshot: ProjectSnapshot,
    process_profiles: dict[str, dict[str, Any]] | None,
    filament_profile: dict[str, Any],
    caution: str,
) -> CandidatePlan:
    profile = _profile_geometry(plan_id, process_profiles)
    target_layer = _number(profile.get("layer_height"))
    target_outer = _number(profile.get("outer_wall_line_width"), 0.62)
    target_inner = _number(profile.get("inner_wall_line_width"), 0.62)
    min_top = int(_number(profile.get("top_shell_layers"), 3))
    min_bottom = int(_number(profile.get("bottom_shell_layers"), 3))
    source_outer, source_inner, source_shell = _source_geometry(snapshot)

    if retained_ratio is None:
        target_walls = _nearest_shell_count(source_shell, target_outer, target_inner)
        top_layers = _nearest_layer_count(
            snapshot.top_thickness_mm, target_layer, min_top
        )
        bottom_layers = _nearest_layer_count(
            snapshot.bottom_thickness_mm, target_layer, min_bottom
        )
        rule = "取与原物理厚度差值最小的离散层数"
    else:
        target_walls = _minimum_shell_count(
            source_shell, target_outer, target_inner, retained_ratio
        )
        top_layers = _minimum_layer_count(
            snapshot.top_thickness_mm, target_layer, min_top, retained_ratio
        )
        bottom_layers = _minimum_layer_count(
            snapshot.bottom_thickness_mm, target_layer, min_bottom, retained_ratio
        )
        rule = f"物理厚度不低于原方案的 {retained_ratio * 100:g}%"

    target_shell = _shell_thickness(target_walls, target_outer, target_inner)
    target_top = top_layers * target_layer
    target_bottom = bottom_layers * target_layer
    material_mvs = _number(
        filament_profile.get("max_volumetric_speed_mm3_s"), 0.0
    )
    material_linear_speed_cap = (
        material_mvs / (target_inner * target_layer)
        if material_mvs > 0 and target_inner > 0 and target_layer > 0
        else 0.0
    )
    infill = _percent(snapshot.sparse_infill_percent, 15)
    pattern = snapshot.sparse_infill_pattern or "grid"
    overrides = {
        "wall_loops": str(target_walls),
        "top_shell_layers": str(top_layers),
        "bottom_shell_layers": str(bottom_layers),
        "top_shell_thickness": f"{target_top:g}",
        "bottom_shell_thickness": f"{target_bottom:g}",
        "sparse_infill_density": infill,
        "skeleton_infill_density": infill,
        "skin_infill_density": infill,
        "sparse_infill_pattern": pattern,
    }
    return CandidatePlan(
        plan_id=plan_id,
        name=name,
        intent=intent,
        process_profile_filename=PROCESS_PROFILE_FILENAMES[plan_id],
        filament_profile=filament_profile,
        target_nozzle_mm=0.6,
        overrides=overrides,
        calculation={
            "rule": rule,
            "source_outer_wall_width_mm": source_outer,
            "source_inner_wall_width_mm": source_inner,
            "source_wall_loops": snapshot.wall_loops,
            "source_wall_thickness_mm": source_shell,
            "target_outer_wall_width_mm": target_outer,
            "target_inner_wall_width_mm": target_inner,
            "target_wall_loops": target_walls,
            "target_wall_thickness_mm": target_shell,
            "wall_thickness_delta_percent": (
                (target_shell / source_shell - 1) * 100 if source_shell > 0 else 0.0
            ),
            "source_top_thickness_mm": snapshot.top_thickness_mm,
            "target_top_thickness_mm": target_top,
            "source_bottom_thickness_mm": snapshot.bottom_thickness_mm,
            "target_bottom_thickness_mm": target_bottom,
            "material_max_volumetric_speed_mm3_s": material_mvs,
            "material_linear_speed_cap_mm_s": material_linear_speed_cap,
        },
        explanation=(
            f"墙壳按外墙 {source_outer:g} + (墙数-1)×内墙 {source_inner:g} mm 计算，不再用默认线宽乘墙数。",
            f"原墙壳约 {source_shell:.2f} mm；目标为 {target_walls} 道×0.6 工艺线宽，约 {target_shell:.2f} mm（{(target_shell / source_shell - 1) * 100:+.1f}%）。",
            f"顶/底壳按真实毫米厚度换算为 {top_layers}/{bottom_layers} 层；填充密度与图案保持原项目，避免同时改变过多变量。",
            f"目标耗材最大体积流量为 {material_mvs:g} mm³/s；以 {target_inner:g}×{target_layer:g} mm 挤出截面估算，连续线速度上限约 {material_linear_speed_cap:.1f} mm/s。",
        ),
        caution=caution,
    )


def generate_candidates(
    snapshot: ProjectSnapshot,
    priority: str = "balanced",
    filament_profile: dict[str, Any] | None = None,
    process_profiles: dict[str, dict[str, Any]] | None = None,
) -> list[CandidatePlan]:
    source_nozzle = (
        f"{snapshot.nozzle_diameter_mm:g} mm"
        if snapshot.nozzle_diameter_mm > 0
        else "未知喷嘴"
    )
    baseline = CandidatePlan(
        plan_id="baseline",
        name=f"原始 {source_nozzle} 基线",
        intent="使用原 3MF 设置重新切片，作为三个 0.6 mm 方案的共同控制组。",
        process_profile_filename=None,
        filament_profile=None,
        target_nozzle_mm=snapshot.nozzle_diameter_mm,
        overrides={},
        calculation={
            "source_wall_thickness_mm": snapshot.wall_thickness_mm,
            "source_top_thickness_mm": snapshot.top_thickness_mm,
            "source_bottom_thickness_mm": snapshot.bottom_thickness_mm,
        },
        explanation=("不修改原项目，只生成真实切片指标。",),
        caution="这是 0.4 mm 控制组，不可用 0.6 mm 热端直接打印。",
    )

    if filament_profile is None:
        raise ValueError("三个 0.6 mm 候选必须绑定明确的目标耗材预设")

    fast = _candidate(
        plan_id="fast",
        name="0.6快速方案（允许最多减薄 15%）",
        intent="优先缩短时间，在明确的物理厚度下限内减少墙壳，并保持原填充策略。",
        retained_ratio=0.85,
        snapshot=snapshot,
        process_profiles=process_profiles,
        filament_profile=filament_profile,
        caution="层纹和离散厚度变化更明显；只适合非关键承载件或已安排实物测试的场景。",
    )
    balanced = _candidate(
        plan_id="balanced",
        name="0.6均衡方案（最接近原厚度）",
        intent="把墙壳和顶底壳换算到最接近原方案的真实毫米厚度，减少无意的强度膨胀。",
        retained_ratio=None,
        snapshot=snapshot,
        process_profiles=process_profiles,
        filament_profile=filament_profile,
        caution="这是默认首测方案，但离散墙数可能略薄于原方案，必须查看报告中的厚度差。",
    )
    strength = _candidate(
        plan_id="strength",
        name="0.6保守方案（不减薄）",
        intent="目标墙壳和顶底壳不低于原物理厚度，不再机械固定为五道墙或 35% 填充。",
        retained_ratio=1.0,
        snapshot=snapshot,
        process_profiles=process_profiles,
        filament_profile=filament_profile,
        caution="不减薄不等于承载认证；模型方向、应力集中、材料状态仍可能主导失效。",
    )

    plans = [fast, balanced, strength]
    order = {
        "speed": ("fast", "balanced", "strength"),
        "balanced": ("balanced", "fast", "strength"),
        "strength": ("strength", "balanced", "fast"),
    }.get(priority, ("balanced", "fast", "strength"))
    by_id = {plan.plan_id: plan for plan in plans}
    return [baseline, *[by_id[plan_id] for plan_id in order]]
