from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from .analysis import inspect_3mf, migration_risks
from .errors import PrintPilotError, UnsupportedInputError
from .planning import PROCESS_PROFILE_FILENAMES, generate_candidates
from .reporting import build_payload, write_reports
from .slicing import BambuStudioInstallation, flattened_profile, slice_candidate
from .slicing import (
    compare_filament_profiles,
    compatible_filament_profiles,
    load_reference_filament_profile,
    resolve_filament_profile,
)


def _log(event: str, **fields: object) -> None:
    print(
        json.dumps({"event": event, **fields}, ensure_ascii=False),
        file=sys.stderr,
        flush=True,
    )


def _safe_stem(value: str) -> str:
    cleaned = re.sub(r"[^\w.-]+", "-", value, flags=re.UNICODE).strip("-.")
    return cleaned[:60] or "project"


def _validate_material(requested: str, actual: tuple[str, ...]) -> None:
    if requested.lower() == "auto":
        return
    if not actual:
        raise UnsupportedInputError("原 3MF 没有材料类型，无法验证目标材料。")
    if not any(requested.lower() in item.lower() for item in actual):
        raise UnsupportedInputError(
            f"目标材料 {requested!r} 与原 3MF 材料 {list(actual)!r} 不一致；第一版暂不自动更换材料预设。"
        )


def _validate_target_material(
    requested: str, source_types: tuple[str, ...], target_profile: dict[str, object]
) -> None:
    target_type = str(target_profile.get("material", ""))
    if not target_type or target_type == "未知":
        raise UnsupportedInputError("目标耗材预设没有可识别的材料类型。")
    expected = requested if requested.lower() != "auto" else (source_types[0] if source_types else "")
    if expected and expected.lower() not in target_type.lower():
        raise UnsupportedInputError(
            f"目标耗材预设类型 {target_type!r} 与要求 {expected!r} 不一致。"
        )


def _filaments_command(args: argparse.Namespace) -> int:
    installation = BambuStudioInstallation.discover(args.bambu_home)
    profiles = compatible_filament_profiles(installation, args.material)
    print(json.dumps({"printer": installation.machine_profile.stem, "profiles": profiles}, ensure_ascii=False, indent=2))
    return 0


def _inspect_command(args: argparse.Namespace) -> int:
    snapshot = inspect_3mf(args.input)
    payload = {
        "source": snapshot.to_dict(),
        "risks": [risk.to_dict() for risk in migration_risks(snapshot)],
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def _plan_command(args: argparse.Namespace) -> int:
    source = Path(args.input).expanduser().resolve()
    snapshot = inspect_3mf(source)
    _validate_material(args.material, snapshot.filament_types)
    risks = migration_risks(snapshot, target_plate=args.plate)
    if any(risk.severity == "error" for risk in risks):
        raise UnsupportedInputError("原项目存在阻止自动迁移的风险，请先修复错误项。")

    installation = BambuStudioInstallation.discover(args.bambu_home)
    filament_source = args.filament_profile_file or args.filament_profile
    target_filament = resolve_filament_profile(installation, filament_source)
    _validate_target_material(
        args.material, snapshot.filament_types, target_filament.summary
    )
    target_filament_summary = target_filament.summary
    if args.reference_filament_profile_file:
        reference_filament = load_reference_filament_profile(
            installation, args.reference_filament_profile_file
        )
        comparison = compare_filament_profiles(reference_filament, target_filament)
        if not comparison["safe_to_use_official"]:
            raise UnsupportedInputError(
                "厂家预设与所选官方预设存在关键差异："
                + "；".join(comparison["critical_differences"])
            )
        target_filament_summary = {
            **target_filament_summary,
            "reference_comparison": comparison,
        }
    process_profiles = {
        filename: flattened_profile(installation.process_profile(filename))
        for filename in PROCESS_PROFILE_FILENAMES.values()
    }
    plans = generate_candidates(
        snapshot,
        args.priority,
        filament_profile=target_filament_summary,
        process_profiles=process_profiles,
    )
    if args.only:
        plans = [plan for plan in plans if plan.plan_id in {"baseline", args.only}]
    base_output = Path(args.output_dir).expanduser().resolve()
    run_name = (
        f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-"
        f"{_safe_stem(source.stem)}-{uuid4().hex[:8]}"
    )
    run_dir = base_output / run_name
    run_dir.mkdir(parents=True, exist_ok=False)

    _log(
        "plan_started",
        source=str(source),
        run_dir=str(run_dir),
        priority=args.priority,
        plate=args.plate,
        filament_profile=target_filament_summary,
    )
    results = []
    for plan in plans:
        _log("slice_started", plan_id=plan.plan_id, name=plan.name)
        result = slice_candidate(
            installation=installation,
            source_3mf=source,
            plan=plan,
            run_dir=run_dir / plan.plan_id,
            target_filament=target_filament,
            plate=args.plate,
            timeout_seconds=args.timeout,
        )
        results.append(result)
        _log(
            "slice_finished",
            plan_id=plan.plan_id,
            success=result.success,
            seconds=result.total_seconds,
            filament_g=result.total_filament_g,
        )

    payload = build_payload(snapshot, risks, plans, results, args.priority)
    json_path, markdown_path = write_reports(payload, run_dir)
    successful = sum(
        1 for result in results if result.success and result.plan_id != "baseline"
    )
    _log(
        "plan_finished",
        successful_migrated_candidates=successful,
        nozzle_verdict=payload["nozzle_decision"]["verdict"],
        recommended_plan_id=payload["recommended_plan_id"],
        json_report=str(json_path),
        markdown_report=str(markdown_path),
    )
    print(str(markdown_path))
    required_successes = 1 if args.only else 3
    return 0 if successful >= required_successes else 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="printpilot",
        description="把现有 0.4 mm 3MF 迁移并比较为 A1 0.6 mm 候选打印方案。",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    inspect_parser = subparsers.add_parser("inspect", help="读取原 3MF 和迁移风险")
    inspect_parser.add_argument("input", help="Bambu Studio 3MF 项目")
    inspect_parser.set_defaults(func=_inspect_command)

    filaments_parser = subparsers.add_parser(
        "filaments", help="列出兼容 A1 0.6 mm 的 Bambu Studio 内置耗材预设"
    )
    filaments_parser.add_argument(
        "--material", help="按材料类型筛选，例如 PETG 或 PLA"
    )
    filaments_parser.add_argument(
        "--bambu-home",
        help=r"Bambu Studio 安装目录，默认 C:\Program Files\Bambu Studio",
    )
    filaments_parser.set_defaults(func=_filaments_command)

    plan_parser = subparsers.add_parser("plan", help="生成并实际切片候选方案")
    plan_parser.add_argument("input", help="待分析和比较的 Bambu 3MF 项目")
    plan_parser.add_argument(
        "--priority",
        choices=("speed", "balanced", "strength"),
        default="balanced",
        help="首选取舍；仍会输出三个候选方案",
    )
    filament_group = plan_parser.add_mutually_exclusive_group(required=True)
    filament_group.add_argument(
        "--filament-profile",
        help="Bambu Studio 内置且兼容 A1 0.6 mm 的耗材预设文件名",
    )
    filament_group.add_argument(
        "--filament-profile-file",
        help="厂家提供的 .json 或 .bbsflmt 耗材预设绝对路径",
    )
    plan_parser.add_argument(
        "--reference-filament-profile-file",
        help="厂家0.4耗材预设证据；与所选官方0.6预设比较，关键参数兼容时自动采用官方预设",
    )
    plan_parser.add_argument(
        "--only",
        choices=("fast", "balanced", "strength"),
        help="只生成控制组和一个指定候选，便于针对性验证",
    )
    plan_parser.add_argument(
        "--material",
        default="auto",
        help="验证原 3MF 的材料类型，例如 PETG；auto 表示沿用原项目",
    )
    plan_parser.add_argument(
        "--plate",
        type=int,
        default=1,
        help="切片盘号；1 表示第一盘，0 表示全部盘",
    )
    plan_parser.add_argument(
        "--output-dir",
        default="runs",
        help="每次运行的父目录",
    )
    plan_parser.add_argument(
        "--bambu-home",
        help=r"Bambu Studio 安装目录，默认 C:\Program Files\Bambu Studio",
    )
    plan_parser.add_argument(
        "--timeout",
        type=int,
        default=180,
        help="每个候选方案等待切片的秒数",
    )
    plan_parser.set_defaults(func=_plan_command)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except PrintPilotError as exc:
        _log("error", code=exc.code, message=str(exc))
        return 1
