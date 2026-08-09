from __future__ import annotations

import json
import re
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .errors import InvalidProjectError


PROJECT_SETTINGS = "Metadata/project_settings.config"
MODEL_SETTINGS = "Metadata/model_settings.config"
PLATE_JSON_PATTERN = re.compile(r"^Metadata/plate_\d+\.json$")
WIDTH_KEYS = (
    "line_width",
    "initial_layer_line_width",
    "outer_wall_line_width",
    "inner_wall_line_width",
    "sparse_infill_line_width",
    "internal_solid_infill_line_width",
    "top_surface_line_width",
    "support_line_width",
    "skin_infill_line_width",
    "skeleton_infill_line_width",
)
OBJECT_OVERRIDE_KEYS = frozenset(
    {
        "layer_height",
        "wall_loops",
        "top_shell_layers",
        "bottom_shell_layers",
        "top_shell_thickness",
        "bottom_shell_thickness",
        "sparse_infill_density",
        "sparse_infill_pattern",
        *WIDTH_KEYS,
    }
)


def _scalar(value: Any, default: Any = None) -> Any:
    if isinstance(value, list):
        return value[0] if value else default
    return default if value is None else value


def _float(value: Any, default: float = 0.0) -> float:
    raw = _scalar(value, default)
    try:
        return float(str(raw).rstrip("%"))
    except (TypeError, ValueError):
        return default


def _int(value: Any, default: int = 0) -> int:
    return int(round(_float(value, float(default))))


def _strings(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    values = value if isinstance(value, list) else [value]
    return tuple(str(item) for item in values if str(item).strip())


@dataclass(frozen=True)
class ProjectSnapshot:
    source_path: str
    printer_model: str
    printer_variant: str
    printer_settings_id: str
    process_settings_id: str
    nozzle_diameter_mm: float
    layer_height_mm: float
    initial_layer_height_mm: float
    wall_loops: int
    top_shell_layers: int
    bottom_shell_layers: int
    top_shell_thickness_mm: float
    bottom_shell_thickness_mm: float
    sparse_infill_percent: float
    sparse_infill_pattern: str
    filament_types: tuple[str, ...]
    filament_vendors: tuple[str, ...]
    filament_settings_ids: tuple[str, ...]
    filament_max_volumetric_speed: tuple[str, ...]
    widths_mm: dict[str, float]
    support_enabled: bool
    support_type: str
    plate_count: int
    plate_extruders: dict[str, tuple[str, ...]]
    object_override_keys: tuple[str, ...]

    @property
    def wall_thickness_mm(self) -> float:
        if self.wall_loops <= 0:
            return 0.0
        default_width = self.widths_mm.get("line_width", 0.0)
        outer_width = self.widths_mm.get("outer_wall_line_width", default_width)
        inner_width = self.widths_mm.get("inner_wall_line_width", default_width)
        if outer_width <= 0:
            outer_width = self.nozzle_diameter_mm
        if inner_width <= 0:
            inner_width = outer_width
        return outer_width + max(self.wall_loops - 1, 0) * inner_width

    @property
    def top_thickness_mm(self) -> float:
        return max(
            self.top_shell_layers * self.layer_height_mm,
            self.top_shell_thickness_mm,
        )

    @property
    def bottom_thickness_mm(self) -> float:
        return max(
            self.bottom_shell_layers * self.layer_height_mm,
            self.bottom_shell_thickness_mm,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            **asdict(self),
            "wall_thickness_mm": self.wall_thickness_mm,
            "top_thickness_mm": self.top_thickness_mm,
            "bottom_thickness_mm": self.bottom_thickness_mm,
        }


@dataclass(frozen=True)
class Risk:
    severity: str
    code: str
    message: str
    action: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


def inspect_3mf(path: str | Path) -> ProjectSnapshot:
    source = Path(path).expanduser().resolve()
    if source.suffix.lower() != ".3mf":
        raise InvalidProjectError(f"第一版只接受 3MF 项目：{source}")
    if not source.is_file():
        raise InvalidProjectError(f"找不到 3MF：{source}")

    try:
        with zipfile.ZipFile(source) as archive:
            names = archive.namelist()
            if PROJECT_SETTINGS not in names:
                raise InvalidProjectError(
                    f"3MF 不包含 {PROJECT_SETTINGS}，无法恢复原工艺设置"
                )
            settings = json.loads(archive.read(PROJECT_SETTINGS).decode("utf-8"))
            plate_count = sum(1 for name in names if PLATE_JSON_PATTERN.match(name))
            model_settings = None
            if MODEL_SETTINGS in names:
                model_settings = ET.fromstring(archive.read(MODEL_SETTINGS))
            if plate_count == 0 and model_settings is not None:
                plate_count = len(model_settings.findall("plate"))
    except zipfile.BadZipFile as exc:
        raise InvalidProjectError(f"3MF 不是有效的 ZIP/3MF 文件：{source}") from exc
    except (UnicodeDecodeError, json.JSONDecodeError, ET.ParseError) as exc:
        raise InvalidProjectError(f"3MF 项目设置无法解析：{source}") from exc

    widths = {
        key: _float(settings.get(key))
        for key in WIDTH_KEYS
        if settings.get(key) is not None
    }
    support_raw = str(_scalar(settings.get("enable_support"), "0")).lower()
    object_override_keys: set[str] = set()
    plate_extruders: dict[str, tuple[str, ...]] = {}
    if model_settings is not None:
        object_extruders: dict[str, str] = {}
        for owner in (*model_settings.findall("object"), *model_settings.findall(".//part")):
            for metadata in owner.findall("metadata"):
                key = str(metadata.get("key", ""))
                if key in OBJECT_OVERRIDE_KEYS:
                    object_override_keys.add(key)
                if owner.tag == "object" and key == "extruder":
                    object_extruders[str(owner.get("id", ""))] = str(
                        metadata.get("value", "")
                    )
        for plate in model_settings.findall("plate"):
            plate_id = ""
            used_extruders: set[str] = set()
            for metadata in plate.findall("metadata"):
                if metadata.get("key") == "plater_id":
                    plate_id = str(metadata.get("value", ""))
            for instance in plate.findall("model_instance"):
                object_id_node = instance.find("metadata[@key='object_id']")
                if object_id_node is None:
                    continue
                extruder = object_extruders.get(
                    str(object_id_node.get("value", "")), ""
                )
                if extruder:
                    used_extruders.add(extruder)
            if plate_id:
                plate_extruders[plate_id] = tuple(sorted(used_extruders))

    return ProjectSnapshot(
        source_path=str(source),
        printer_model=str(_scalar(settings.get("printer_model"), "")),
        printer_variant=str(_scalar(settings.get("printer_variant"), "")),
        printer_settings_id=str(_scalar(settings.get("printer_settings_id"), "")),
        process_settings_id=str(_scalar(settings.get("print_settings_id"), "")),
        nozzle_diameter_mm=_float(settings.get("nozzle_diameter")),
        layer_height_mm=_float(settings.get("layer_height")),
        initial_layer_height_mm=_float(settings.get("initial_layer_print_height")),
        wall_loops=_int(settings.get("wall_loops")),
        top_shell_layers=_int(settings.get("top_shell_layers")),
        bottom_shell_layers=_int(settings.get("bottom_shell_layers")),
        top_shell_thickness_mm=_float(settings.get("top_shell_thickness")),
        bottom_shell_thickness_mm=_float(settings.get("bottom_shell_thickness")),
        sparse_infill_percent=_float(settings.get("sparse_infill_density")),
        sparse_infill_pattern=str(_scalar(settings.get("sparse_infill_pattern"), "")),
        filament_types=_strings(settings.get("filament_type")),
        filament_vendors=_strings(settings.get("filament_vendor")),
        filament_settings_ids=_strings(settings.get("filament_settings_id")),
        filament_max_volumetric_speed=_strings(
            settings.get("filament_max_volumetric_speed")
        ),
        widths_mm=widths,
        support_enabled=support_raw in {"1", "true", "yes"},
        support_type=str(_scalar(settings.get("support_type"), "")),
        plate_count=max(plate_count, 1),
        plate_extruders=plate_extruders,
        object_override_keys=tuple(sorted(object_override_keys)),
    )


def migration_risks(
    snapshot: ProjectSnapshot,
    target_nozzle_mm: float = 0.6,
    target_plate: int | None = None,
) -> list[Risk]:
    risks: list[Risk] = []

    if snapshot.printer_model != "Bambu Lab A1":
        risks.append(
            Risk(
                "error",
                "UNSUPPORTED_PRINTER",
                f"第一版只验证 Bambu Lab A1，原项目机器为 {snapshot.printer_model or '未知'}。",
                "不要强制转换；改用 A1 0.4 mm 原项目，或等待对应机器规则。",
            )
        )

    if snapshot.nozzle_diameter_mm <= 0:
        risks.append(
            Risk(
                "error",
                "SOURCE_NOZZLE_UNKNOWN",
                "原项目没有可识别的喷嘴直径。",
                "在 Bambu Studio 中确认原机器预设后重新保存 3MF。",
            )
        )
    elif abs(snapshot.nozzle_diameter_mm - 0.4) > 0.001:
        risks.append(
            Risk(
                "error",
                "UNSUPPORTED_SOURCE_NOZZLE",
                f"第一版只处理 0.4 → 0.6 mm，原项目喷嘴为 {snapshot.nozzle_diameter_mm:g} mm。",
                "请提供真正以 A1 0.4 mm 机器预设保存的源 3MF。",
            )
        )
    elif target_nozzle_mm > snapshot.nozzle_diameter_mm:
        risks.append(
            Risk(
                "warning",
                "DETAIL_LOSS_POSSIBLE",
                f"喷嘴从 {snapshot.nozzle_diameter_mm:g} mm 增大到 {target_nozzle_mm:g} mm，细字、薄壁、小孔和卡扣间隙可能改变。",
                "打印前检查切片预览中的缺失线条、孔和配合特征。",
            )
        )

    narrow_widths = {
        key: value
        for key, value in snapshot.widths_mm.items()
        if value and value < target_nozzle_mm
    }
    if narrow_widths:
        labels = "、".join(f"{key}={value:g}" for key, value in narrow_widths.items())
        risks.append(
            Risk(
                "warning",
                "EXTRUSION_WIDTH_REBASE_REQUIRED",
                f"原项目存在小于目标喷嘴的挤出宽度：{labels}。",
                "候选方案会把关键挤出宽度重置到官方 0.6 mm 工艺基线。",
            )
        )

    if snapshot.layer_height_mm and snapshot.layer_height_mm < 0.12:
        risks.append(
            Risk(
                "warning",
                "LAYER_HEIGHT_BELOW_A1_06_MIN",
                f"原层高 {snapshot.layer_height_mm:g} mm 低于 A1 0.6 官方机器预设的最小层高 0.12 mm。",
                "使用 0.6 mm 官方工艺层高重新切片。",
            )
        )

    if snapshot.support_enabled:
        risks.append(
            Risk(
                "info",
                "SUPPORT_REVIEW_REQUIRED",
                f"原项目启用了支撑（{snapshot.support_type or '类型未知'}）。",
                "0.6 mm 迁移后检查支撑接触面和难拆区域；第一版不会自动改变模型方向。",
            )
        )

    if len(snapshot.filament_settings_ids) > 1:
        if target_plate is None:
            severity = (
                "info"
                if snapshot.plate_extruders
                and all(len(items) <= 1 for items in snapshot.plate_extruders.values())
                else "error"
            )
            risks.append(
                Risk(
                    severity,
                    "MULTI_MATERIAL_PROJECT",
                    f"项目包含 {len(snapshot.filament_settings_ids)} 个耗材预设；各盘使用槽位为 {snapshot.plate_extruders or '未知'}。",
                    "生成方案时必须指定单材料目标盘，并逐盘处理。",
                )
            )
        else:
            selected_extruders = (
                {
                    extruder
                    for values in snapshot.plate_extruders.values()
                    for extruder in values
                }
                if target_plate == 0
                else set(snapshot.plate_extruders.get(str(target_plate), ()))
            )
            if len(selected_extruders) != 1:
                risks.append(
                    Risk(
                        "error",
                        "TARGET_PLATE_MULTI_MATERIAL_UNSUPPORTED",
                        f"目标盘 {target_plate} 使用耗材槽位 {sorted(selected_extruders) or '未知'}，不能绑定单一目标预设。",
                        "选择只使用一个耗材槽的盘，或拆分后再转换。",
                    )
                )
            elif selected_extruders != {"1"}:
                risks.append(
                    Risk(
                        "error",
                        "NON_PRIMARY_EXTRUDER_UNSUPPORTED",
                        f"目标盘 {target_plate} 使用耗材槽 {next(iter(selected_extruders))}，当前版本只能可靠替换槽 1。",
                        "把该盘对象改用耗材槽 1 后另存 3MF，再执行转换。",
                    )
                )
            else:
                risks.append(
                    Risk(
                        "info",
                        "TARGET_PLATE_SINGLE_MATERIAL",
                        f"项目虽有多个耗材预设，但目标盘 {target_plate} 仅使用耗材槽 1，可按单材料处理。",
                        "本次只转换该盘；其他盘保持未处理状态。",
                    )
                )

    if snapshot.object_override_keys:
        risks.append(
            Risk(
                "error",
                "OBJECT_OVERRIDES_UNSUPPORTED",
                "模型或零件级参数会覆盖全局迁移："
                + "、".join(snapshot.object_override_keys),
                "先在 Bambu Studio 中移除这些对象级覆盖，或逐对象人工迁移。",
            )
        )

    if snapshot.plate_count > 1:
        risks.append(
            Risk(
                "info",
                "MULTI_PLATE_PROJECT",
                f"项目包含 {snapshot.plate_count} 个盘。",
                "首轮验证建议用 --plate 1 比较单件盘，再按需切全部盘。",
            )
        )

    return risks
