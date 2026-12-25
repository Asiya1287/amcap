from pathlib import Path

import pytest

from amcap.manifest import ManifestError, load_manifest


def write_capability(tmp_path: Path, path: str = "tool.py") -> Path:
    (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / path).write_text("def run(): return {'ok': True}\n", encoding="utf-8")
    manifest = tmp_path / "capability.yaml"
    manifest.write_text(
        "schema_version: 1\nid: demo.example\nversion: 1.0.0\n"
        "description: Example\nskills: []\ntools:\n"
        "  - name: run\n    path: tool.py\n    entrypoint: tool:run\n"
        "    input_schema: {type: object}\n    output_schema: {type: object}\n",
        encoding="utf-8",
    )
    return manifest


def test_load_valid_manifest(tmp_path: Path) -> None:
    manifest = load_manifest(write_capability(tmp_path))
    assert manifest["id"] == "demo.example"


@pytest.mark.parametrize("path", ["../secret.py", "/tmp/tool.py", "C:/tool.py", "dir\\tool.py"])
def test_rejects_unsafe_declared_path(tmp_path: Path, path: str) -> None:
    manifest = write_capability(tmp_path)
    text = manifest.read_text(encoding="utf-8").replace("path: tool.py", f"path: '{path}'")
    manifest.write_text(text, encoding="utf-8")
    with pytest.raises(ManifestError, match="Unsafe package path"):
        load_manifest(manifest)


def test_rejects_duplicate_yaml_keys(tmp_path: Path) -> None:
    manifest = tmp_path / "capability.yaml"
    manifest.write_text("schema_version: 1\nschema_version: 1\n", encoding="utf-8")
    with pytest.raises(ManifestError, match="duplicate key"):
        load_manifest(manifest)


def test_rejects_missing_declared_file(tmp_path: Path) -> None:
    manifest = write_capability(tmp_path)
    (tmp_path / "tool.py").unlink()
    with pytest.raises(ManifestError, match="does not exist"):
        load_manifest(manifest)
