import tempfile
import unittest
import json
import zipfile
from pathlib import Path

from printpilot.errors import SlicerConfigurationError
from printpilot.slicing import (
    BambuStudioInstallation,
    flattened_profile,
    parse_slice_result,
    compare_filament_profiles,
    resolve_filament_profile,
)


class SlicingTests(unittest.TestCase):
    def _installation(self, root: Path) -> BambuStudioInstallation:
        profiles = root / "resources" / "profiles" / "BBL"
        (profiles / "machine").mkdir(parents=True)
        (profiles / "filament").mkdir(parents=True)
        (profiles / "machine" / "Bambu Lab A1 0.6 nozzle.json").write_text(
            "{}", encoding="utf-8"
        )
        return BambuStudioInstallation(root, root / "bambu-studio.exe", profiles)

    def _filament(self, compatible_printer: str) -> dict[str, object]:
        return {
            "name": "Maker PETG A1",
            "filament_type": ["PETG"],
            "filament_vendor": ["Maker"],
            "filament_max_volumetric_speed": ["11"],
            "filament_flow_ratio": ["0.95"],
            "nozzle_temperature": ["250"],
            "compatible_printers": [compatible_printer],
        }

    def test_flattens_inherited_profile_for_cli_loading(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "base.json").write_text(
                json.dumps({"name": "base", "temperature": ["240"]}),
                encoding="utf-8",
            )
            leaf = root / "leaf.json"
            leaf.write_text(
                json.dumps(
                    {"name": "leaf", "inherits": "base", "temperature": ["245"]}
                ),
                encoding="utf-8",
            )

            profile = flattened_profile(leaf)

        self.assertEqual(profile["name"], "leaf")
        self.assertEqual(profile["temperature"], ["245"])
        self.assertNotIn("inherits", profile)

    def test_parses_plate_time_filament_and_support(self) -> None:
        raw = {
            "return_code": 0,
            "error_string": "Success.",
            "sliced_plates": [
                {
                    "id": 1,
                    "total_predication": 123.5,
                    "filaments": [{"total_used_g": 7.25}],
                    "objects": [{"id": 1}],
                    "feature_type_times": {"Support": 4, "Support interface": 1.5},
                    "warning_message": "",
                }
            ],
        }
        with tempfile.TemporaryDirectory() as directory:
            result = parse_slice_result("balanced", raw, Path(directory) / "result.json")
        self.assertTrue(result.success)
        self.assertEqual(result.total_seconds, 123.5)
        self.assertEqual(result.total_filament_g, 7.25)
        self.assertEqual(result.plates[0].support_seconds, 5.5)
        self.assertEqual(result.plates[0].feature_seconds["Support"], 4.0)

    def test_loads_compatible_manufacturer_json_profile(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            installation = self._installation(root)
            profile_path = root / "maker-petg.json"
            profile_path.write_text(
                json.dumps(self._filament("Bambu Lab A1 0.6 nozzle")),
                encoding="utf-8",
            )

            profile = resolve_filament_profile(installation, profile_path)

        self.assertEqual(profile.summary["material"], "PETG")
        self.assertEqual(profile.summary["max_volumetric_speed_mm3_s"], "11")

    def test_rejects_bbsflmt_that_only_declares_a1_04(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            installation = self._installation(root)
            profile_path = root / "maker-petg.bbsflmt"
            with zipfile.ZipFile(profile_path, "w") as archive:
                archive.writestr(
                    "Maker/Maker PETG @A1.json",
                    json.dumps(self._filament("Bambu Lab A1 0.4 nozzle")),
                )

            with self.assertRaisesRegex(SlicerConfigurationError, "没有 Bambu Lab A1 0.6 nozzle"):
                resolve_filament_profile(installation, profile_path)

    def test_official_profile_can_replace_reference_when_only_quality_fields_differ(self) -> None:
        reference_settings = self._filament("Bambu Lab A1 0.4 nozzle")
        target_settings = self._filament("Bambu Lab A1 0.6 nozzle")
        reference_settings["fan_max_speed"] = ["80"]
        target_settings["fan_max_speed"] = ["100"]
        target_settings["filament_is_support"] = ["0"]
        from printpilot.slicing import ResolvedFilamentProfile

        comparison = compare_filament_profiles(
            ResolvedFilamentProfile("maker.json", reference_settings),
            ResolvedFilamentProfile("official.json", target_settings),
        )

        self.assertTrue(comparison["safe_to_use_official"])
        self.assertEqual(comparison["quality_differences"][0]["field"], "fan_max_speed")

    def test_official_profile_is_rejected_when_mvs_is_more_aggressive(self) -> None:
        reference_settings = self._filament("Bambu Lab A1 0.4 nozzle")
        target_settings = self._filament("Bambu Lab A1 0.6 nozzle")
        reference_settings["filament_max_volumetric_speed"] = ["10"]
        target_settings["filament_max_volumetric_speed"] = ["18"]
        from printpilot.slicing import ResolvedFilamentProfile

        comparison = compare_filament_profiles(
            ResolvedFilamentProfile("maker.json", reference_settings),
            ResolvedFilamentProfile("official.json", target_settings),
        )

        self.assertFalse(comparison["safe_to_use_official"])
        self.assertTrue(
            any("最大体积流量" in item for item in comparison["critical_differences"])
        )


if __name__ == "__main__":
    unittest.main()
