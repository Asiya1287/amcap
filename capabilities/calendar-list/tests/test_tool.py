import runpy
import unittest
from pathlib import Path

run = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'src/tool.py'))['run']

class ToolTests(unittest.TestCase):
    def test_list(self):
        from unittest.mock import patch
        with patch.dict(run.__globals__, {"_request": lambda path: {"items":[{"id":"one"}]}}):
            self.assertEqual(run("2025-01-01T00:00:00Z", "2025-01-02T00:00:00Z")["events"][0]["id"], "one")
