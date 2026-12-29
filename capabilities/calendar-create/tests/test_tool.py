import runpy
import unittest
from pathlib import Path

run = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'src/tool.py'))['run']

class ToolTests(unittest.TestCase):
    def test_dates(self):
        with self.assertRaises(ValueError):
            run("Meeting", "2025-01-02T00:00:00Z", "2025-01-01T00:00:00Z")
