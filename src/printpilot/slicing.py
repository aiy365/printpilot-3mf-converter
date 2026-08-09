from __future__ import annotations

import json
import os
import subprocess
import time
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .errors import (
    SlicerConfigurationError,
    SlicerExecutionError,
    SlicerTimeoutError,
)
from .planning import CandidatePlan


PROFILE_OVERRIDE_KEYS = (
    "layer_height",
    "initial_layer_print_height",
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
    "outer_wall_speed",
    "inner_wall_speed",
    "small_perimeter_speed",
    "sparse_infill_speed",
    "internal_solid_infill_speed",
    "gap_infill_speed",
    "top_surface_speed",
    "bridge_speed",
    "overhang_1_4_speed",
    "overhang_2_4_speed",
    "overhang_3_4_speed",
    "overhang_4_4_speed",
    "overhang_totally_speed",
    "support_speed",
    "support_interface_speed",
    "initial_layer_speed",
    "initial_layer_infill_speed",
    "travel_speed",
    "default_acceleration",
    "outer_wall_acceleration",
    "inner_wall_acceleration",
    "sparse_infill_acceleration",
    "top_surface_acceleration",
    "initial_layer_acceleration",
    "initial_layer_travel_acceleration",
    "travel_acceleration",
    "travel_short_distance_acceleration",
)


def _scalar(value: Any) -> str | None:
    if isinstance(value, list):
        return str(value[0]) if value else None
    return None if value is None else str(value)


@dataclass(frozen=True)
class BambuStudioInstallation:
    home: Path
    executable: Path
    profiles_root: Path

    @classmethod
    def discover(cls, home: str | Path | None = None) -> "BambuStudioInstallation":
        selected = Path(
            home
            or os.environ.get("BAMBU_STUDIO_HOME")
            or r"C:\Program Files\Bambu Studio"
        ).expanduser().resolve()
        executable = selected / "bambu-studio.exe"
        profiles_root = selected / "resources" / "profiles" / "BBL"
        required = (
            executable,
            profiles_root / "machine" / "Bambu Lab A1 0.6 nozzle.json",
        )
        missing = [str(path) for path in required if not path.exists()]
        if missing:
            raise SlicerConfigurationError(
                "Bambu Studio 安装不完整或路径错误：" + "；".join(missing)
            )
        return cls(selected, executable, profiles_root)

    @property
    def machine_profile(self) -> Path:
        return self.profiles_root / "machine" / "Bambu Lab A1 0.6 nozzle.json"

    def process_profile(self, filename: str) -> Path:
        path = self.profiles_root / "process" / filename
        if not path.is_file():
            raise SlicerConfigurationError(f"找不到 Bambu 工艺预设：{path}")
        return path

    def filament_profile(self, filename: str) -> Path:
        path = self.profiles_root / "filament" / filename
        if path.is_file():
            return path
        matches = list((self.profiles_root / "filament").rglob(filename))
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            raise SlicerConfigurationError(
                f"Bambu Studio 内有多个同名耗材预设，请提供相对路径：{filename}"
            )
        raise SlicerConfigurationError(f"找不到 Bambu 耗材预设：{path}")


@dataclass(frozen=True)
class PlateSliceResult:
    plate_id: int
    seconds: float
    filament_g: float
    object_count: int
    support_seconds: float
    feature_seconds: dict[str, float]
    warning: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class SlicingResult:
    plan_id: str
    success: bool
    return_code: int
    error: str
    total_seconds: float
    total_filament_g: float
    plates: tuple[PlateSliceResult, ...]
    artifact_path: str | None
    raw_result_path: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ResolvedFilamentProfile:
    source: str
    settings: dict[str, Any]

    @property
    def summary(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "name": str(self.settings.get("name", "")),
            "vendor": _scalar(self.settings.get("filament_vendor")) or "未知",
            "material": _scalar(self.settings.get("filament_type")) or "未知",
            "max_volumetric_speed_mm3_s": _scalar(
                self.settings.get("filament_max_volumetric_speed")
            ),
            "flow_ratio": _scalar(self.settings.get("filament_flow_ratio")),
            "nozzle_temperature_c": _scalar(
                self.settings.get("nozzle_temperature")
            ),
            "nozzle_temperature_range_c": [
                _scalar(self.settings.get("nozzle_temperature_range_low")),
                _scalar(self.settings.get("nozzle_temperature_range_high")),
            ],
            "compatible_printers": list(
                self.settings.get("compatible_printers", []) or []
            ),
        }


def _load_profile_chain(profile: Path, profile_dir: Path) -> dict[str, Any]:
    merged: dict[str, Any] = {}
    seen: set[str] = set()
    current = profile

    while current.is_file():
        data = json.loads(current.read_text(encoding="utf-8"))
        name = str(data.get("name", current.stem))
        if name in seen:
            raise SlicerConfigurationError(f"预设继承形成循环：{name}")
        seen.add(name)
        merged = {**data, **merged}
        parent = data.get("inherits")
        if not parent:
            break
        current = profile_dir / f"{parent}.json"

    if not current.is_file():
        raise SlicerConfigurationError(f"找不到预设继承项：{current}")

    return merged


def flattened_profile(profile: Path) -> dict[str, Any]:
    merged = _load_profile_chain(profile, profile.parent)
    merged.pop("inherits", None)
    return merged


def _validate_filament_settings(
    settings: dict[str, Any], source: str, machine_name: str
) -> ResolvedFilamentProfile:
    compatible_printers = list(settings.get("compatible_printers", []) or [])
    if machine_name not in compatible_printers:
        available = "、".join(
            item for item in compatible_printers if "Bambu Lab A1" in item
        ) or "未声明 A1 兼容项"
        raise SlicerConfigurationError(
            f"耗材预设不兼容 {machine_name}：{source}；已有兼容项：{available}"
        )

    required = (
        "name",
        "filament_type",
        "filament_max_volumetric_speed",
        "filament_flow_ratio",
        "nozzle_temperature",
    )
    missing = [key for key in required if not _scalar(settings.get(key))]
    if missing:
        raise SlicerConfigurationError(
            f"耗材预设缺少速度/挤出必需字段 {missing}：{source}"
        )
    positive_keys = (
        "filament_max_volumetric_speed",
        "filament_flow_ratio",
        "nozzle_temperature",
    )
    invalid = []
    for key in positive_keys:
        try:
            if float((_scalar(settings.get(key)) or "0").rstrip("%")) <= 0:
                invalid.append(key)
        except ValueError:
            invalid.append(key)
    if invalid:
        raise SlicerConfigurationError(
            f"耗材预设的关键字段不是有效正数 {invalid}：{source}"
        )
    return ResolvedFilamentProfile(source=source, settings=settings)


def _load_bbsflmt(path: Path, machine_name: str) -> dict[str, Any]:
    try:
        with zipfile.ZipFile(path) as archive:
            profiles: list[tuple[str, dict[str, Any]]] = []
            for member in archive.namelist():
                if not member.lower().endswith(".json") or member.endswith(
                    "bundle_structure.json"
                ):
                    continue
                data = json.loads(archive.read(member).decode("utf-8"))
                if machine_name in list(data.get("compatible_printers", []) or []):
                    profiles.append((member, data))
    except (zipfile.BadZipFile, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SlicerConfigurationError(f"无法解析厂家 BBSFLMT 耗材包：{path}") from exc

    if len(profiles) == 1:
        return profiles[0][1]
    if len(profiles) > 1:
        names = "、".join(str(data.get("name", member)) for member, data in profiles)
        raise SlicerConfigurationError(
            f"厂家耗材包内有多个 {machine_name} 预设，不能自动替用户选择：{names}"
        )

    available: set[str] = set()
    try:
        with zipfile.ZipFile(path) as archive:
            for member in archive.namelist():
                if not member.lower().endswith(".json") or member.endswith(
                    "bundle_structure.json"
                ):
                    continue
                data = json.loads(archive.read(member).decode("utf-8"))
                available.update(
                    item
                    for item in list(data.get("compatible_printers", []) or [])
                    if "Bambu Lab A1" in item
                )
    except (zipfile.BadZipFile, UnicodeDecodeError, json.JSONDecodeError):
        pass
    detail = "、".join(sorted(available)) or "没有 A1 兼容声明"
    raise SlicerConfigurationError(
        f"厂家耗材包没有 {machine_name} 预设：{path}；包内为：{detail}"
    )


def resolve_filament_profile(
    installation: BambuStudioInstallation, source: str | Path
) -> ResolvedFilamentProfile:
    source_text = str(source)
    external = Path(source_text).expanduser()
    machine_name = installation.machine_profile.stem
    if external.is_file():
        external = external.resolve()
        if external.suffix.lower() == ".bbsflmt":
            settings = _load_bbsflmt(external, machine_name)
        elif external.suffix.lower() == ".json":
            try:
                settings = flattened_profile(external)
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise SlicerConfigurationError(
                    f"无法解析厂家 JSON 耗材预设：{external}"
                ) from exc
        else:
            raise SlicerConfigurationError(
                f"厂家耗材预设只接受 .json 或 .bbsflmt：{external}"
            )
        return _validate_filament_settings(settings, str(external), machine_name)

    built_in = installation.filament_profile(source_text)
    settings = flattened_profile(built_in)
    return _validate_filament_settings(settings, str(built_in), machine_name)


def load_reference_filament_profile(
    installation: BambuStudioInstallation, source: str | Path
) -> ResolvedFilamentProfile:
    path = Path(source).expanduser().resolve()
    if not path.is_file():
        raise SlicerConfigurationError(f"找不到厂家参考耗材预设：{path}")
    if path.suffix.lower() == ".bbsflmt":
        settings = _load_bbsflmt(path, "Bambu Lab A1 0.4 nozzle")
    elif path.suffix.lower() == ".json":
        try:
            settings = flattened_profile(path)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SlicerConfigurationError(
                f"无法解析厂家参考 JSON 耗材预设：{path}"
            ) from exc
    else:
        raise SlicerConfigurationError(
            f"厂家参考耗材预设只接受 .json 或 .bbsflmt：{path}"
        )
    return _validate_filament_settings(
        settings, str(path), "Bambu Lab A1 0.4 nozzle"
    )


def compare_filament_profiles(
    reference: ResolvedFilamentProfile, target: ResolvedFilamentProfile
) -> dict[str, Any]:
    reference_settings = reference.settings
    target_settings = target.settings

    def number(settings: dict[str, Any], key: str) -> float:
        try:
            return float((_scalar(settings.get(key)) or "0").rstrip("%"))
        except ValueError:
            return 0.0

    critical_differences: list[str] = []
    reference_type = _scalar(reference_settings.get("filament_type")) or ""
    target_type = _scalar(target_settings.get("filament_type")) or ""
    if reference_type != target_type:
        critical_differences.append(
            f"材料类型不同：厂家 {reference_type or '未知'}，官方 {target_type or '未知'}"
        )

    reference_mvs = number(reference_settings, "filament_max_volumetric_speed")
    target_mvs = number(target_settings, "filament_max_volumetric_speed")
    if reference_mvs <= 0 or target_mvs > reference_mvs * 1.05:
        critical_differences.append(
            f"官方最大体积流量 {target_mvs:g} mm³/s 高于厂家 {reference_mvs:g} mm³/s 的安全容差"
        )

    reference_flow = number(reference_settings, "filament_flow_ratio")
    target_flow = number(target_settings, "filament_flow_ratio")
    if abs(reference_flow - target_flow) > 0.02:
        critical_differences.append(
            f"流量比例不同：厂家 {reference_flow:g}，官方 {target_flow:g}"
        )

    reference_temp = number(reference_settings, "nozzle_temperature")
    target_temp = number(target_settings, "nozzle_temperature")
    if abs(reference_temp - target_temp) > 10:
        critical_differences.append(
            f"喷嘴温度不同：厂家 {reference_temp:g}°C，官方 {target_temp:g}°C"
        )

    for key, label in (
        ("textured_plate_temp", "纹理板温度"),
        ("filament_is_support", "支撑材料属性"),
        ("filament_soluble", "可溶材料属性"),
    ):
        reference_value = _scalar(reference_settings.get(key))
        target_value = _scalar(target_settings.get(key))
        if key.endswith("_temp"):
            if reference_value and target_value and abs(number(reference_settings, key) - number(target_settings, key)) > 10:
                critical_differences.append(
                    f"{label}不同：厂家 {reference_value}，官方 {target_value}"
                )
        elif (reference_value or "0") != (target_value or "0"):
            critical_differences.append(
                f"{label}不同：厂家 {reference_value!r}，官方 {target_value!r}"
            )

    quality_differences: list[dict[str, str | None]] = []
    for key in (
        "nozzle_temperature_range_low",
        "nozzle_temperature_range_high",
        "fan_min_speed",
        "fan_max_speed",
        "overhang_fan_speed",
        "fan_cooling_layer_time",
        "slow_down_layer_time",
        "slow_down_min_speed",
        "close_fan_the_first_x_layers",
        "full_fan_speed_layer",
    ):
        reference_value = _scalar(reference_settings.get(key))
        target_value = _scalar(target_settings.get(key))
        if reference_value != target_value:
            quality_differences.append(
                {
                    "field": key,
                    "reference": reference_value,
                    "target": target_value,
                }
            )

    safe = not critical_differences
    return {
        "safe_to_use_official": safe,
        "recommendation": (
            "关键挤出与温度参数兼容，可直接使用官方0.6预设；质量偏好差异保留在报告中。"
            if safe
            else "存在关键材料差异，不能自动替换为官方预设。"
        ),
        "reference": reference.summary,
        "target": target.summary,
        "critical_differences": critical_differences,
        "quality_differences": quality_differences,
    }


def compatible_filament_profiles(
    installation: BambuStudioInstallation, material: str | None = None
) -> list[dict[str, Any]]:
    filament_root = installation.profiles_root / "filament"
    results: list[dict[str, Any]] = []
    for path in filament_root.rglob("*.json"):
        try:
            settings = flattened_profile(path)
            resolved = _validate_filament_settings(
                settings,
                str(path.relative_to(filament_root)),
                installation.machine_profile.stem,
            )
        except (OSError, json.JSONDecodeError, SlicerConfigurationError):
            continue
        summary = resolved.summary
        if material and material.lower() not in str(summary["material"]).lower():
            continue
        results.append(summary)
    return sorted(results, key=lambda item: (item["material"], item["vendor"], item["name"]))


def profile_overrides(profile: Path) -> dict[str, str]:
    merged = _load_profile_chain(profile, profile.parent)
    overrides: dict[str, str] = {}
    for key in PROFILE_OVERRIDE_KEYS:
        value = _scalar(merged.get(key))
        if value is not None:
            overrides[key] = value
    missing = [key for key in ("layer_height", "line_width") if key not in overrides]
    if missing:
        raise SlicerConfigurationError(
            f"0.6 工艺预设缺少关键字段 {missing}：{profile}"
        )
    return overrides


def parse_slice_result(plan_id: str, raw: dict[str, Any], result_path: Path) -> SlicingResult:
    plates: list[PlateSliceResult] = []
    for plate in raw.get("sliced_plates", []) or []:
        filaments = plate.get("filaments", []) or []
        filament_g = sum(float(item.get("total_used_g", 0) or 0) for item in filaments)
        feature_times = plate.get("feature_type_times", {}) or {}
        normalized_feature_times = {
            str(name): float(seconds or 0)
            for name, seconds in feature_times.items()
        }
        support_seconds = float(feature_times.get("Support", 0) or 0) + float(
            feature_times.get("Support interface", 0) or 0
        )
        plates.append(
            PlateSliceResult(
                plate_id=int(plate.get("id", 0) or 0),
                seconds=float(plate.get("total_predication", 0) or 0),
                filament_g=filament_g,
                object_count=len(plate.get("objects", []) or []),
                support_seconds=support_seconds,
                feature_seconds=normalized_feature_times,
                warning=str(plate.get("warning_message", "") or ""),
            )
        )

    return_code = int(raw.get("return_code", -1) or 0)
    return SlicingResult(
        plan_id=plan_id,
        success=return_code == 0 and bool(plates),
        return_code=return_code,
        error=str(raw.get("error_string", "未知切片错误")),
        total_seconds=sum(plate.seconds for plate in plates),
        total_filament_g=sum(plate.filament_g for plate in plates),
        plates=tuple(plates),
        artifact_path=None,
        raw_result_path=str(result_path),
    )


def _wait_for_result(result_path: Path, output_path: Path, timeout_seconds: int) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_seconds
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        if result_path.is_file():
            try:
                raw = json.loads(result_path.read_text(encoding="utf-8"))
                if int(raw.get("return_code", -1) or 0) != 0 or output_path.is_file():
                    return raw
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                last_error = exc
        time.sleep(0.25)
    detail = f"；最后读取错误：{last_error}" if last_error else ""
    raise SlicerTimeoutError(
        f"等待 Bambu Studio 切片超过 {timeout_seconds} 秒：{result_path}{detail}"
    )


def _validate_export(
    path: Path,
    expected_nozzle: str = "0.6",
    expected_filament_profile: str | None = None,
    expected_max_volumetric_speed: str | None = None,
    expected_settings: dict[str, str] | None = None,
) -> None:
    if not path.is_file():
        raise SlicerExecutionError(f"切片器报告成功但没有生成 3MF：{path}")
    try:
        with zipfile.ZipFile(path) as archive:
            settings = json.loads(
                archive.read("Metadata/project_settings.config").decode("utf-8")
            )
            nozzle = _scalar(settings.get("nozzle_diameter"))
            if nozzle != expected_nozzle:
                raise SlicerExecutionError(
                    f"导出 3MF 的喷嘴仍为 {nozzle!r}，期望 {expected_nozzle!r}：{path}"
                )
            if "Metadata/slice_info.config" not in archive.namelist():
                raise SlicerExecutionError(f"导出 3MF 缺少切片信息：{path}")
            if expected_filament_profile is not None:
                actual_profile = _scalar(settings.get("filament_settings_id"))
                if actual_profile != expected_filament_profile:
                    raise SlicerExecutionError(
                        f"导出 3MF 的耗材预设为 {actual_profile!r}，期望 {expected_filament_profile!r}：{path}"
                    )
            if expected_max_volumetric_speed is not None:
                actual_speed = _scalar(
                    settings.get("filament_max_volumetric_speed")
                )
                if actual_speed != expected_max_volumetric_speed:
                    raise SlicerExecutionError(
                        f"导出 3MF 的最大体积流量为 {actual_speed!r}，期望 {expected_max_volumetric_speed!r}：{path}"
                    )
            for key, expected in (expected_settings or {}).items():
                actual = _scalar(settings.get(key))
                if not _setting_matches(actual, expected):
                    raise SlicerExecutionError(
                        f"导出 3MF 的 {key} 为 {actual!r}，期望 {expected!r}：{path}"
                    )
    except (zipfile.BadZipFile, KeyError, json.JSONDecodeError) as exc:
        raise SlicerExecutionError(f"导出 3MF 无法验证：{path}") from exc


def _setting_matches(actual: str | None, expected: str) -> bool:
    if actual is None:
        return False
    try:
        actual_number = float(actual.rstrip("%"))
        expected_number = float(expected.rstrip("%"))
        return abs(actual_number - expected_number) < 1e-6
    except ValueError:
        return actual.strip().lower() == expected.strip().lower()


def slice_candidate(
    installation: BambuStudioInstallation,
    source_3mf: Path,
    plan: CandidatePlan,
    run_dir: Path,
    target_filament: ResolvedFilamentProfile | None = None,
    plate: int = 1,
    timeout_seconds: int = 180,
) -> SlicingResult:
    run_dir.mkdir(parents=True, exist_ok=False)
    result_path = run_dir / "result.json"
    nozzle_label = f"{plan.target_nozzle_mm:g}"
    output_path = run_dir / (
        f"{source_3mf.stem}-{plan.plan_id}-A1-{nozzle_label}-sliced.3mf"
    )
    command = [
        str(installation.executable),
        "--debug",
        "5",
    ]
    expected_settings: dict[str, str] = {}
    if plan.process_profile_filename is not None:
        process_profile = installation.process_profile(plan.process_profile_filename)
        overrides = {**profile_overrides(process_profile), **plan.overrides}
        expected_settings = overrides
        settings_arg = f"{installation.machine_profile};{process_profile}"
        command.extend(("--load-settings", settings_arg))
        for key, value in overrides.items():
            command.extend((f"--{key.replace('_', '-')}", value))
    expected_filament_profile: str | None = None
    expected_max_volumetric_speed: str | None = None
    if plan.plan_id != "baseline":
        if target_filament is None:
            raise SlicerConfigurationError(
                f"方案 {plan.plan_id} 没有绑定经过验证的目标耗材预设"
            )
        filament_profile = target_filament.settings
        flattened_path = run_dir / "filament-profile.json"
        flattened_path.write_text(
            json.dumps(filament_profile, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        expected_filament_profile = str(filament_profile.get("name", ""))
        expected_max_volumetric_speed = _scalar(
            filament_profile.get("filament_max_volumetric_speed")
        )
        command.extend(("--load-filaments", str(flattened_path)))
    command.extend(
        (
            "--slice",
            str(plate),
            "--export-3mf",
            str(output_path),
            "--export-slicedata",
            str(run_dir),
            str(source_3mf),
        )
    )

    subprocess.Popen(
        command,
        cwd=run_dir,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    raw = _wait_for_result(result_path, output_path, timeout_seconds)
    parsed = parse_slice_result(plan.plan_id, raw, result_path)
    if parsed.success:
        _validate_export(
            output_path,
            f"{plan.target_nozzle_mm:g}",
            expected_filament_profile,
            expected_max_volumetric_speed,
            expected_settings,
        )
        parsed = SlicingResult(
            **{
                **parsed.to_dict(),
                "plates": parsed.plates,
                "artifact_path": str(output_path),
            }
        )
    return parsed
