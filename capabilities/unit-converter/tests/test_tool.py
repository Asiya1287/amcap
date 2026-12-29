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
            assert run(**{'value': 2, 'source': 'km', 'target': 'm'}) == {'value': 2000, 'unit': 'm'}
        finally:
            os.chdir(previous)
