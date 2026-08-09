import unittest
from dataclasses import replace

from printpilot.analysis import ProjectSnapshot
from printpilot.planning import generate_candidates


FILAMENT_PROFILE = {
    "source": "Bambu PETG Basic @BBL A1 0.8 nozzle.json",
    "name": "Bambu PETG Basic @BBL A1 0.8 nozzle",
    "vendor": "Bambu Lab",
    "material": "PETG",
    "max_volumetric_speed_mm3_s": "13",
    "flow_ratio": "0.94",
    "nozzle_temperature_c": "245",
    "compatible_printers": ["Bambu Lab A1 0.6 nozzle"],
}


def snapshot() -> ProjectSnapshot:
    return ProjectSnapshot(
        source_path="sample.3mf",
        printer_model="Bambu Lab A1",
        printer_variant="0.4",
        printer_settings_id="Bambu Lab A1 0.4 nozzle",
        process_settings_id="0.20mm Standard @BBL A1",
        nozzle_diameter_mm=0.4,
        layer_height_mm=0.2,
        initial_layer_height_mm=0.2,
        wall_loops=3,
        top_shell_layers=5,
        bottom_shell_layers=5,
        top_shell_thickness_mm=0.8,
        bottom_shell_thickness_mm=0,
        sparse_infill_percent=25,
        sparse_infill_pattern="grid",
        filament_types=("PETG",),
        filament_vendors=("Generic",),
        filament_settings_ids=("Generic PETG @BBL A1",),
        filament_max_volumetric_speed=("8",),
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


class PlanningTests(unittest.TestCase):
    def test_priority_changes_order_but_keeps_tradeoff_set(self) -> None:
        plans = generate_candidates(snapshot(), "strength", FILAMENT_PROFILE)
        self.assertEqual(plans[0].plan_id, "baseline")
        self.assertEqual(plans[1].plan_id, "strength")
        self.assertEqual(
            {plan.plan_id for plan in plans},
            {"baseline", "fast", "balanced", "strength"},
        )

    def test_three_profiles_use_physical_thickness_not_source_wall_count(self) -> None:
        plans = {
            item.plan_id: item
            for item in generate_candidates(snapshot(), filament_profile=FILAMENT_PROFILE)
        }

        self.assertEqual(plans["fast"].overrides["wall_loops"], "2")
        self.assertEqual(plans["balanced"].overrides["wall_loops"], "2")
        self.assertEqual(plans["strength"].overrides["wall_loops"], "3")
        self.assertAlmostEqual(
            plans["balanced"].calculation["source_wall_thickness_mm"], 1.32
        )
        self.assertAlmostEqual(
            plans["balanced"].calculation["target_wall_thickness_mm"], 1.24
        )

    def test_infill_is_preserved_instead_of_being_blindly_strengthened(self) -> None:
        plans = generate_candidates(snapshot(), filament_profile=FILAMENT_PROFILE)
        for plan in plans[1:]:
            self.assertEqual(plan.overrides["sparse_infill_density"], "25%")
            self.assertEqual(plan.overrides["sparse_infill_pattern"], "grid")

    def test_top_and_bottom_are_converted_by_millimetres(self) -> None:
        plans = {
            item.plan_id: item
            for item in generate_candidates(snapshot(), filament_profile=FILAMENT_PROFILE)
        }

        self.assertEqual(plans["fast"].overrides["top_shell_layers"], "3")
        self.assertEqual(plans["balanced"].overrides["top_shell_layers"], "3")
        self.assertEqual(plans["strength"].overrides["top_shell_layers"], "4")

    def test_baseline_name_reflects_actual_source_nozzle(self) -> None:
        source = replace(snapshot(), nozzle_diameter_mm=0.6)
        baseline = generate_candidates(source, filament_profile=FILAMENT_PROFILE)[0]

        self.assertEqual(baseline.name, "原始 0.6 mm 基线")

    def test_target_filament_is_applied_only_to_migrated_candidates(self) -> None:
        plans = generate_candidates(
            snapshot(),
            filament_profile=FILAMENT_PROFILE,
        )

        self.assertIsNone(plans[0].filament_profile)
        self.assertTrue(
            all(
                plan.filament_profile == FILAMENT_PROFILE
                for plan in plans[1:]
            )
        )

    def test_refuses_to_plan_without_explicit_target_filament(self) -> None:
        with self.assertRaisesRegex(ValueError, "目标耗材预设"):
            generate_candidates(snapshot())


if __name__ == "__main__":
    unittest.main()
