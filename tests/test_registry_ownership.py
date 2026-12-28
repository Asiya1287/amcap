import json
import sys
from pathlib import Path

import pytest

from capability_system import Registry
from capability_system.registry import RegistryError
from capability_system import cap_cli


def _run_cli(monkeypatch, *args: str) -> int:
    monkeypatch.setattr(sys, "argv", ["amcap", *args])
    return cap_cli.main()


def test_only_original_publisher_can_publish_capability_updates_and_search_exposes_filters(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    monkeypatch.chdir(tmp_path)
    registry = Registry(tmp_path / "registry.sqlite3", tmp_path / "registry-storage")
    password = "long-test-password-123"
    owner = registry.register_publisher("original-owner", password, "Original Owner")
    other = registry.register_publisher("other-developer", password, "Other Developer")

    assert _run_cli(monkeypatch, "init", "Ownership Check", "--id", "org.example.ownership-check") == 0
    capsys.readouterr()
    package = tmp_path / "ownership-check"
    manifest_path = package / "capability.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["tags"] = ["ownership", "registry-test"]
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    first_archive = tmp_path / "ownership-v010.cap"
    assert _run_cli(monkeypatch, "build", str(package), "--output", str(first_archive)) == 0
    capsys.readouterr()
    first = registry.publish(owner["id"], manifest["id"], first_archive)
    assert first["version"] == "0.1.0"

    manifest["version"] = "0.1.1"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    second_archive = tmp_path / "ownership-v011.cap"
    assert _run_cli(monkeypatch, "build", str(package), "--output", str(second_archive)) == 0
    capsys.readouterr()

    updated = registry.publish(owner["id"], manifest["id"], second_archive)
    assert updated["version"] == "0.1.1"
    with pytest.raises(RegistryError) as raised:
        registry.publish(other["id"], manifest["id"], second_archive)
    assert raised.value.status == 403
    assert raised.value.code == "not_capability_owner"

    result = registry.search(query="registry-test")
    assert len(result["items"]) == 1
    assert result["items"][0]["capability_type"] == "tools"
    assert result["items"][0]["tags"] == ["ownership", "registry-test"]
