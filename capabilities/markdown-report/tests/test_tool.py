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
            assert run(**{'filename': 'brief', 'title': 'Brief', 'sections': ['Summary']}) == {'path': 'outputs/brief.md'}
        finally:
            os.chdir(previous)
