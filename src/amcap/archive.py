"""Safe deterministic capability archive creation and validation."""

from __future__ import annotations

import hashlib
import os
import stat
import zipfile
from pathlib import Path, PurePosixPath

from amcap.manifest import ManifestError, _safe_relative_path

MAX_ARCHIVE_BYTES = 50 * 1024 * 1024
MAX_EXPANDED_BYTES = 100 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 2_000


class ArchiveError(ValueError):
    """An archive is invalid or unsafe to extract."""


def inspect_archive(path: Path, expected_sha256: str | None = None) -> dict[str, str]:
    """Validate archive layout and file hashes without extracting it."""
    if path.stat().st_size > MAX_ARCHIVE_BYTES:
        raise ArchiveError(f"Archive exceeds {MAX_ARCHIVE_BYTES} bytes")
    digest = _sha256(path)
    if expected_sha256 is not None and digest.lower() != expected_sha256.lower():
        raise ArchiveError("Archive SHA-256 checksum does not match")

    try:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_ARCHIVE_ENTRIES:
                raise ArchiveError(f"Archive contains more than {MAX_ARCHIVE_ENTRIES} entries")
            paths: set[str] = set()
            folded: set[str] = set()
            expanded = 0
            hashes: dict[str, str] = {}
            for info in entries:
                try:
                    name = _safe_relative_path(info.filename.rstrip("/"))
                except ManifestError as exc:
                    raise ArchiveError(str(exc)) from exc
                normalized = PurePosixPath(name).as_posix()
                if normalized in paths or normalized.casefold() in folded:
                    raise ArchiveError(f"Duplicate or case-ambiguous archive path: {name}")
                paths.add(normalized)
                folded.add(normalized.casefold())
                mode = info.external_attr >> 16
                kind = stat.S_IFMT(mode)
                if kind not in (0, stat.S_IFREG, stat.S_IFDIR):
                    raise ArchiveError(f"Non-regular archive entry is not allowed: {name}")
                if info.is_dir():
                    continue
                expanded += info.file_size
                if expanded > MAX_EXPANDED_BYTES:
                    raise ArchiveError(f"Expanded archive exceeds {MAX_EXPANDED_BYTES} bytes")
                with archive.open(info) as entry:
                    file_hash = hashlib.sha256()
                    actual_size = 0
                    while chunk := entry.read(1024 * 1024):
                        actual_size += len(chunk)
                        if actual_size > info.file_size:
                            raise ArchiveError(f"Entry exceeds declared size: {name}")
                        file_hash.update(chunk)
                if actual_size != info.file_size:
                    raise ArchiveError(f"Entry size mismatch: {name}")
                hashes[name] = file_hash.hexdigest()
            if "capability.yaml" not in hashes:
                raise ArchiveError("Archive must contain capability.yaml at its root")
            return hashes
    except (zipfile.BadZipFile, OSError, RuntimeError) as exc:
        raise ArchiveError(f"Invalid archive: {exc}") from exc


def build_archive(source: Path, destination: Path) -> str:
    """Create a reproducible ZIP containing regular files under source."""
    source = source.resolve(strict=True)
    files: list[tuple[str, Path]] = []
    for item in source.rglob("*"):
        if item.is_symlink():
            raise ArchiveError(f"Symlinks are not allowed: {item.relative_to(source)}")
        if item.is_file():
            name = item.relative_to(source).as_posix()
            try:
                _safe_relative_path(name)
            except ManifestError as exc:
                raise ArchiveError(str(exc)) from exc
            files.append((name, item))
    files.sort(key=lambda pair: pair[0])
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name, item in files:
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            archive.writestr(info, item.read_bytes())
    inspect_archive(destination)
    return _sha256(destination)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()
