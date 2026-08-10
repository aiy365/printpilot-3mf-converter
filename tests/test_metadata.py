import json
from pathlib import Path
import tomllib
import unittest

import printpilot


ROOT = Path(__file__).resolve().parents[1]


class MetadataTests(unittest.TestCase):
    def test_versions_and_license_are_consistent(self) -> None:
        pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        plugin = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))

        project = pyproject["project"]
        self.assertEqual(project["version"], "0.1.0")
        self.assertEqual(plugin["version"], project["version"])
        self.assertEqual(printpilot.__version__, project["version"])
        self.assertEqual(project["license"], "MIT")
        self.assertEqual(plugin["license"], "MIT")
        self.assertEqual(
            plugin["$schema"],
            "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json",
        )


if __name__ == "__main__":
    unittest.main()
