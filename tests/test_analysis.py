import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from printpilot.analysis import inspect_3mf, migration_risks


class AnalysisTests(unittest.TestCase):
    def test_inspects_bambu_project_and_finds_06_migration_risk(self) -> None:
        settings = {
            "printer_model": "Bambu Lab A1",
            "printer_variant": "0.4",
            "printer_settings_id": "Bambu Lab A1 0.4 nozzle",
            "print_settings_id": "0.20mm Standard @BBL A1",
            "nozzle_diameter": ["0.4"],
            "layer_height": "0.2",
            "initial_layer_print_height": "0.2",
            "wall_loops": "3",
            "top_shell_layers": "5",
            "bottom_shell_layers": "5",
            "top_shell_thickness": "0.8",
            "bottom_shell_thickness": "0",
            "sparse_infill_density": "25%",
            "sparse_infill_pattern": "grid",
            "filament_type": ["PETG"],
            "filament_vendor": ["Generic"],
            "filament_settings_id": ["Generic PETG @BBL A1"],
            "filament_max_volumetric_speed": ["8"],
            "outer_wall_line_width": "0.42",
            "inner_wall_line_width": "0.45",
            "enable_support": "1",
            "support_type": "tree(auto)",
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sample.3mf"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr(
                    "Metadata/project_settings.config",
                    json.dumps(settings),
                )
                archive.writestr("Metadata/plate_1.json", "{}")
            snapshot = inspect_3mf(path)

        self.assertEqual(snapshot.nozzle_diameter_mm, 0.4)
        self.assertEqual(snapshot.filament_types, ("PETG",))
        self.assertEqual(snapshot.plate_count, 1)
        self.assertAlmostEqual(snapshot.wall_thickness_mm, 1.32)
        self.assertAlmostEqual(snapshot.top_thickness_mm, 1.0)
        codes = {risk.code for risk in migration_risks(snapshot)}
        self.assertIn("DETAIL_LOSS_POSSIBLE", codes)
        self.assertIn("EXTRUSION_WIDTH_REBASE_REQUIRED", codes)
        self.assertIn("SUPPORT_REVIEW_REQUIRED", codes)

    def test_counts_plates_from_model_settings_when_plate_json_is_absent(self) -> None:
        settings = {
            "printer_model": "Bambu Lab A1",
            "nozzle_diameter": ["0.4"],
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "multi-plate.3mf"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr(
                    "Metadata/project_settings.config",
                    json.dumps(settings),
                )
                archive.writestr(
                    "Metadata/model_settings.config",
                    "<config><plate/><plate/></config>",
                )
            snapshot = inspect_3mf(path)

        self.assertEqual(snapshot.plate_count, 2)

    def test_does_not_infer_compatibility_from_filament_profile_name(self) -> None:
        settings = {
            "printer_model": "Bambu Lab A1",
            "nozzle_diameter": ["0.6"],
            "filament_settings_id": ["Bambu PETG HF @BBL A1 0.8 nozzle"],
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mismatch.3mf"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr(
                    "Metadata/project_settings.config",
                    json.dumps(settings),
                )
            snapshot = inspect_3mf(path)

        codes = {risk.code for risk in migration_risks(snapshot)}
        self.assertNotIn("FILAMENT_PROFILE_NOZZLE_MISMATCH", codes)

    def test_fails_safely_when_object_level_process_overrides_exist(self) -> None:
        settings = {
            "printer_model": "Bambu Lab A1",
            "nozzle_diameter": ["0.4"],
            "filament_settings_id": ["Generic PETG @BBL A1"],
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "override.3mf"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr(
                    "Metadata/project_settings.config", json.dumps(settings)
                )
                archive.writestr(
                    "Metadata/model_settings.config",
                    '<config><object id="1"><metadata key="wall_loops" value="5"/></object></config>',
                )
            snapshot = inspect_3mf(path)

        self.assertEqual(snapshot.object_override_keys, ("wall_loops",))
        codes = {risk.code for risk in migration_risks(snapshot)}
        self.assertIn("OBJECT_OVERRIDES_UNSUPPORTED", codes)

    def test_allows_single_material_plate_inside_multi_material_project(self) -> None:
        settings = {
            "printer_model": "Bambu Lab A1",
            "nozzle_diameter": ["0.4"],
            "filament_settings_id": ["Matte PLA", "Basic PLA"],
        }
        model_settings = """<config>
          <object id="1"><metadata key="extruder" value="1"/></object>
          <object id="2"><metadata key="extruder" value="2"/></object>
          <plate><metadata key="plater_id" value="1"/><model_instance><metadata key="object_id" value="1"/></model_instance></plate>
          <plate><metadata key="plater_id" value="2"/><model_instance><metadata key="object_id" value="2"/></model_instance></plate>
        </config>"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "two-plates.3mf"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr(
                    "Metadata/project_settings.config", json.dumps(settings)
                )
                archive.writestr("Metadata/model_settings.config", model_settings)
            snapshot = inspect_3mf(path)

        self.assertEqual(snapshot.plate_extruders, {"1": ("1",), "2": ("2",)})
        plate_one = migration_risks(snapshot, target_plate=1)
        self.assertFalse(any(risk.severity == "error" for risk in plate_one))
        all_plates = migration_risks(snapshot, target_plate=0)
        self.assertTrue(any(risk.severity == "error" for risk in all_plates))


if __name__ == "__main__":
    unittest.main()
