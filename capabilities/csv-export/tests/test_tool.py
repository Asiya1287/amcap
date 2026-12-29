import os
import runpy
import tempfile
from pathlib import Path

def test_run():
    source = Path(__file__).resolve().parents[1] / 'src/tool.py'
    run = runpy.run_path(str(source))['run']
    previous = Path.cwd()
    with tempfile.TemporaryDirectory() as directory:
        try:
            os.chdir(directory)
            assert run(**{'filename': 'table', 'rows': [['a', 'b']]}) == {'path': 'outputs/table.csv', 'rows': 1}
        finally:
            os.chdir(previous)
