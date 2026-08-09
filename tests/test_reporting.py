import unittest

from printpilot.analysis import ProjectSnapshot
from printpilot.planning import CandidatePlan
from printpilot.reporting import nozzle_decision
from printpilot.slicing import PlateSliceResult, SlicingResult


def snapshot() -> ProjectSnapshot:
    return ProjectSnapshot(
        source_path="box.3mf",
        printer_model="Bambu Lab A1",
        printer_variant="0.4",
        printer_settings_id="Bambu Lab A1 0.4 nozzle",
        process_settings_id="0.20mm Standard @BBL A1",
        nozzle_diameter_mm=0.4,
        layer_height_mm=0.2,
        initial_layer_height_mm=0.2,
        wall_loops=2,
        top_shell_layers=5,
        bottom_shell_layers=3,
        top_shell_thickness_mm=1.0,
        bottom_shell_thickness_mm=0,
        sparse_infill_percent=15,
        sparse_infill_pattern="line",
        filament_types=("PLA",),
        filament_vendors=("Maker",),
        filament_settings_ids=("Maker PLA",),
        filament_max_volumetric_speed=("22",),
        widths_mm={
            "line_width": 0.42,
            "outer_wall_line_width": 0.42,
            "inner_wall_line_width": 0.45,
        },
        support_enabled=False,
        support_type="",
        plate_count=1,
        plate_extruders={"1": ("1",)},
        object_override_keys=(),
    )


def plan(plan_id: str, wall_delta: float = 42.5) -> CandidatePlan:
    return CandidatePlan(
        plan_id=plan_id,
        name=plan_id,
        intent="test",
        process_profile_filename=None,
        filament_profile=None,
        target_nozzle_mm=0.4 if plan_id == "baseline" else 0.6,
        overrides={},
        calculation={
            "wall_thickness_delta_percent": wall_delta,
            "material_linear_speed_cap_mm_s": 118.3,
        },
        explanation=(),
        caution="test",
    )


def result(
    plan_id: str, seconds: float, grams: float, gap_seconds: float
) -> SlicingResult:
    plate = PlateSliceResult(
        plate_id=1,
        seconds=seconds,
        filament_g=grams,
        object_count=1,
        support_seconds=0,
        feature_seconds={"Gap infill": gap_seconds},
        warning="",
    )
    return SlicingResult(
        plan_id=plan_id,
        success=True,
        return_code=0,
        error="",
        total_seconds=seconds,
        total_filament_g=grams,
        plates=(plate,),
        artifact_path=f"{plan_id}.3mf",
        raw_result_path=f"{plan_id}.json",
    )


class ReportingDecisionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.plans = [
            plan("baseline", 0),
            plan("balanced"),
            plan("fast"),
            plan("strength"),
        ]
        self.results = [
            result("baseline", 1000, 100, 5),
            result("balanced", 925, 99, 280),
            result("fast", 900, 108, 240),
            result("strength", 950, 104, 290),
        ]

    def test_recommends_staying_on_04_when_benefit_is_weak_and_gap_fill_explodes(self) -> None:
        decision = nozzle_decision(
            snapshot(), self.plans, self.results, priority="balanced"
        )

        self.assertEqual(decision["verdict"], "stay_0.4")
        self.assertEqual(decision["recommended_plan_id"], "baseline")
        self.assertTrue(any("缝隙填充" in reason for reason in decision["reasons"]))

    def test_strength_priority_can_choose_06_without_calling_it_a_speed_upgrade(self) -> None:
        decision = nozzle_decision(
            snapshot(), self.plans, self.results, priority="strength"
        )

        self.assertEqual(decision["verdict"], "switch_0.6_for_strength")
        self.assertEqual(decision["recommended_plan_id"], "strength")


if __name__ == "__main__":
    unittest.main()
