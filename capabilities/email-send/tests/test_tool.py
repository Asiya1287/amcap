import runpy
import unittest
from pathlib import Path

run = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'src/tool.py'))['run']

class ToolTests(unittest.TestCase):
    def test_invalid_recipient(self):
        with self.assertRaises(ValueError):
            run("invalid", "Hello", "Body")
