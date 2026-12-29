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
            assert run(**{'prices': [10, 20], 'tax_rate': 0.1}) == {'subtotal': '30.00', 'tax': '3.00', 'total': '33.00'}
        finally:
            os.chdir(previous)
