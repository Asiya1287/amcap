import hashlib
import stat
import zipfile
from pathlib import Path

import pytest

from amcap.archive import ArchiveError, build_archive, inspect_archive


def make_zip(path: Path, entries: list[tuple[str, bytes]]) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in entries:
            archive.writestr(name, data)
    return path


def test_build_is_deterministic_and_verifies(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "capability.yaml").write_text("schema_version: 1\n", encoding="utf-8")
    (source / "tool.py").write_text("pass\n", encoding="utf-8")
    first, second = tmp_path / "first.zip", tmp_path / "second.zip"
    digest = build_archive(source, first)
    assert build_archive(source, second) == digest
    assert first.read_bytes() == second.read_bytes()
    assert set(inspect_archive(first, digest)) == {"capability.yaml", "tool.py"}


def test_rejects_traversal_and_absolute_paths(tmp_path: Path) -> None:
    for name in ("../escape", "/absolute", "C:/escape", "folder\\..\\escape"):
        archive = make_zip(tmp_path / "bad.zip", [("capability.yaml", b"x"), (name, b"bad")])
        with pytest.raises(ArchiveError):
            inspect_archive(archive)


def test_rejects_duplicate_and_case_ambiguous_paths(tmp_path: Path) -> None:
    for entries in (
        [("capability.yaml", b"x"), ("tool.py", b"a"), ("tool.py", b"b")],
        [("capability.yaml", b"x"), ("Tool.py", b"a"), ("tool.py", b"b")],
    ):
        with pytest.raises(ArchiveError, match="Duplicate or case-ambiguous"):
            inspect_archive(make_zip(tmp_path / "bad.zip", entries))


def test_rejects_symlinks(tmp_path: Path) -> None:
    archive = tmp_path / "link.zip"
    with zipfile.ZipFile(archive, "w") as output:
        output.writestr("capability.yaml", "x")
        info = zipfile.ZipInfo("link")
        info.create_system = 3
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        output.writestr(info, "target")
    with pytest.raises(ArchiveError, match="Non-regular"):
        inspect_archive(archive)


def test_rejects_checksum_mismatch(tmp_path: Path) -> None:
    archive = make_zip(tmp_path / "good.zip", [("capability.yaml", b"x")])
    wrong = hashlib.sha256(b"different").hexdigest()
    with pytest.raises(ArchiveError, match="checksum"):
        inspect_archive(archive, wrong)

