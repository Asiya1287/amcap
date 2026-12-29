import base64
import os
import runpy
import shutil
import subprocess
import sys
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "web/public/amcap_client.py"


def test_bundle_matches_runtime_sources():
    payload = runpy.run_path(str(SDK))["_RUNTIME_BUNDLE"]
    with ZipFile(BytesIO(base64.b85decode(payload))) as bundle:
        for source in (ROOT / "capability_system").glob("*.py"):
            assert bundle.read("capability_system/" + source.name) == source.read_text(encoding="utf-8").encode("utf-8"), (
                "Rebuild the SDK with python scripts/build_standalone_sdk.py"
            )


def run_copied_sdk(tmp_path: Path, program: str, *args: str) -> str:
    copied = tmp_path / "amcap_client.py"
    shutil.copyfile(SDK, copied)
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-c", program, str(copied), *args],
        cwd=tmp_path, capture_output=True, text=True, timeout=180,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_standalone_manual_without_repository(tmp_path):
    output = run_copied_sdk(tmp_path, """
import runpy, sys
client = runpy.run_path(sys.argv[1])["AMCAPClient"]
assert client("qa", mode="manual", data_dir="data").list_installed() == []
print("offline ready")
""")
    assert "offline ready" in output


@pytest.mark.skipif(not os.getenv("AMCAP_TEST_REGISTRY_URL"), reason="Set AMCAP_TEST_REGISTRY_URL for live integration")
def test_standalone_registry_and_execution(tmp_path):
    output = run_copied_sdk(tmp_path, """
import runpy, sys
Client = runpy.run_path(sys.argv[1])["AMCAPClient"]
auto = Client("qa", mode="auto", registry_url=sys.argv[2], data_dir="data")
assert any(x["id"] == "org.amcap.word-count" for x in auto.discover("word count")["items"])
result = auto.run("org.amcap.word-count", "run", {"text": "hello world"})
assert result["words"] == 2
manual = Client("qa", mode="manual", registry_url="http://127.0.0.1:1", data_dir="data")
assert manual.run("org.amcap.word-count", "run", {"text": "hello world"}) == result
assert manual.skills("org.amcap.word-count")
assert Client("other", mode="manual", data_dir="data").list_installed() == []
print("auto and manual passed")
""", os.environ["AMCAP_TEST_REGISTRY_URL"])
    assert "auto and manual passed" in output
