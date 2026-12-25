from pathlib import Path

import pytest

from amcap.archive import build_archive
from amcap.runtime import CapabilityManager, RuntimeErrorAMCAP


def make_project(tmp_path: Path) -> Path:
    project = tmp_path / "project"
    (project / "tools").mkdir(parents=True)
    (project / "capability.yaml").write_text(
        "schema_version: 1\nid: test.local\nversion: 1.0.0\ndescription: Test\n"
        "skills: []\ntools:\n  - name: greet\n    path: tools/greet.py\n"
        "    entrypoint: greet:run\n    input_schema: {type: object}\n"
        "    output_schema: {type: object}\n",
        encoding="utf-8",
    )
    (project / "tools/greet.py").write_text("def run(args): return {'ok': True}\n", encoding="utf-8")
    return project


def test_install_requires_trust_and_supports_offline_lifecycle(tmp_path: Path) -> None:
    project = make_project(tmp_path)
    archive = tmp_path / "capability.zip"
    digest = build_archive(project, archive)
    manager = CapabilityManager(tmp_path / "state")
    with pytest.raises(RuntimeErrorAMCAP, match="requires explicit trust"):
        manager.install(archive)
    manager.approve(digest)
    installed = manager.install(archive, digest)
    assert installed["id"] == "test.local"
    assert manager.list_installed()[0]["version"] == "1.0.0"
    assert (manager.installed_path("test.local") / "capability.yaml").is_file()
    manager.uninstall("test.local")
    assert manager.list_installed() == []


def test_install_rejects_changed_archive_digest(tmp_path: Path) -> None:
    project = make_project(tmp_path)
    archive = tmp_path / "capability.zip"
    build_archive(project, archive)
    manager = CapabilityManager(tmp_path / "state")
    with pytest.raises(RuntimeErrorAMCAP, match="checksum"):
        manager.install(archive, "0" * 64)


def test_platform_wide_trust_is_explicit_and_revocable(tmp_path: Path) -> None:
    manager = CapabilityManager(tmp_path / "state")
    assert not manager.platform_is_trusted()
    manager.trust_platform(True)
    assert manager.platform_is_trusted()
    manager.trust_platform(False)
    assert not manager.platform_is_trusted()
