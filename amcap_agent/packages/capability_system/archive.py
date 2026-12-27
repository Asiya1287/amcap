"""Safe ZIP packaging and extraction for ``.cap`` capability archives."""

from __future__ import annotations

import os
import shutil
import stat
import tempfile
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from .validator import validate_package


class PackageError(ValueError):
    """Raised when a package cannot be safely packed or extracted."""


@dataclass(frozen=True)
class ArchiveLimits:
    max_entries: int = 4096
    max_member_bytes: int = 64 * 1024 * 1024
    max_total_bytes: int = 256 * 1024 * 1024
    max_compression_ratio: int = 1000


def _safe_name(name: str, *, directory: bool) -> tuple[str, ...]:
    if not name or "\x00" in name or "\\" in name or name.startswith("/"):
        raise PackageError(f"unsafe archive path {name!r}")
    if len(name) >= 2 and name[1] == ":":
        raise PackageError(f"drive-prefixed archive path {name!r}")
    if directory and name.endswith("/"):
        name = name[:-1]
    if not name:
        raise PackageError("archive root entry is not allowed")
    parts = name.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise PackageError(f"non-canonical or traversing archive path {name!r}")
    if len(name) > 1024 or len(parts) > 128:
        raise PackageError(f"archive path is too long: {name!r}")
    for part in parts:
        if any(character in part for character in '<>:"|?*') or part.endswith((".", " ")):
            raise PackageError(f"platform-unsafe archive path {name!r}")
        device_name = part.split(".", 1)[0].casefold()
        if device_name in {"con", "prn", "aux", "nul"} or device_name in {f"com{i}" for i in range(1, 10)} or device_name in {f"lpt{i}" for i in range(1, 10)}:
            raise PackageError(f"reserved device name in archive path {name!r}")
    normalized = PurePosixPath(*parts)
    if normalized.is_absolute():
        raise PackageError(f"absolute archive path {name!r}")
    return tuple(parts)


def _check_source_tree(root: Path) -> list[Path]:
    try:
        root_stat = root.lstat()
    except OSError:
        root_stat = None
    if root_stat is None or stat.S_ISLNK(root_stat.st_mode) or bool(getattr(root_stat, "st_file_attributes", 0) & 0x400) or not stat.S_ISDIR(root_stat.st_mode):
        raise PackageError("package root must be a real directory, not a symlink")
    root = root.resolve()
    entries: list[Path] = []
    for current, directories, filenames in os.walk(root, topdown=True, followlinks=False):
        current_path = Path(current)
        for name in list(directories):
            path = current_path / name
            try:
                entry_stat = path.lstat()
            except OSError as exc:
                raise PackageError(f"cannot inspect package directory {path}: {exc}") from exc
            if stat.S_ISLNK(entry_stat.st_mode) or bool(getattr(entry_stat, "st_file_attributes", 0) & 0x400):
                raise PackageError(f"symlink directory is not allowed: {path.relative_to(root)}")
            if not stat.S_ISDIR(entry_stat.st_mode):
                raise PackageError(f"special directory entry is not allowed: {path.relative_to(root)}")
        for name in filenames:
            path = current_path / name
            try:
                entry_stat = path.lstat()
            except OSError as exc:
                raise PackageError(f"cannot inspect package file {path}: {exc}") from exc
            if stat.S_ISLNK(entry_stat.st_mode) or bool(getattr(entry_stat, "st_file_attributes", 0) & 0x400) or not stat.S_ISREG(entry_stat.st_mode):
                raise PackageError(f"symlink or special file is not allowed: {path.relative_to(root)}")
            entries.append(path)
    return sorted(entries, key=lambda path: path.relative_to(root).as_posix())


def pack_package(
    package_dir: str | os.PathLike[str],
    archive_path: str | os.PathLike[str],
    *,
    limits: ArchiveLimits = ArchiveLimits(),
) -> Path:
    """Validate and write a ZIP ``.cap`` archive without following symlinks.

    The destination must not already exist, and it must be outside the package
    directory so it cannot accidentally be included as a package member.
    """
    root_arg = Path(package_dir)
    try:
        root_stat = root_arg.lstat()
    except OSError:
        root_stat = None
    if root_stat is None or stat.S_ISLNK(root_stat.st_mode) or bool(getattr(root_stat, "st_file_attributes", 0) & 0x400) or not stat.S_ISDIR(root_stat.st_mode):
        raise PackageError("package root must be a real directory, not a symlink")
    root = root_arg.resolve()
    issues = validate_package(root)
    if issues:
        raise PackageError("package validation failed:\n" + "\n".join(str(issue) for issue in issues))
    files = _check_source_tree(root)
    if len(files) > limits.max_entries:
        raise PackageError(f"package has more than {limits.max_entries} files")
    total_bytes = 0
    exact_names: set[str] = set()
    folded_names: set[str] = set()
    folded_parts: dict[tuple[str, ...], tuple[str, ...]] = {}
    for path in files:
        relative = path.relative_to(root).as_posix()
        parts = _safe_name(relative, directory=False)
        name = "/".join(parts)
        if name in exact_names or name.casefold() in folded_names:
            raise PackageError(f"duplicate or case-colliding package path: {name!r}")
        for end in range(1, len(parts) + 1):
            prefix = parts[:end]
            folded_prefix = tuple(component.casefold() for component in prefix)
            original = folded_parts.setdefault(folded_prefix, prefix)
            if original != prefix:
                raise PackageError(f"case-colliding package directory path: {'/'.join(prefix)!r}")
        exact_names.add(name)
        folded_names.add(name.casefold())
        size = path.stat().st_size
        if size > limits.max_member_bytes:
            raise PackageError(f"package file exceeds size limit: {path.relative_to(root)}")
        total_bytes += size
    if total_bytes > limits.max_total_bytes:
        raise PackageError(f"package expands beyond {limits.max_total_bytes} bytes")

    destination_arg = Path(archive_path).absolute()
    destination_parent = destination_arg.parent.resolve()
    destination = destination_parent / destination_arg.name
    if destination.suffix.lower() != ".cap":
        raise PackageError("capability archives must use the .cap extension")
    try:
        destination.relative_to(root)
    except ValueError:
        pass
    else:
        raise PackageError("archive destination must be outside the package directory")
    if not destination_parent.is_dir():
        raise PackageError("archive destination parent directory does not exist")
    if destination.exists() or destination.is_symlink():
        raise PackageError("archive destination already exists")

    created = False
    try:
        with destination.open("xb") as raw:
            created = True
            with zipfile.ZipFile(raw, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
                for path in files:
                    relative = path.relative_to(root).as_posix()
                    info = zipfile.ZipInfo(relative)
                    info.create_system = 3
                    info.external_attr = (stat.S_IFREG | 0o644) << 16
                    info.compress_type = zipfile.ZIP_DEFLATED
                    with path.open("rb") as source, archive.open(info, "w") as output:
                        shutil.copyfileobj(source, output, length=1024 * 1024)
    except Exception:
        if created:
            try:
                destination.unlink()
            except OSError:
                pass
        raise
    return destination


def _validated_members(archive: zipfile.ZipFile, limits: ArchiveLimits) -> list[tuple[zipfile.ZipInfo, tuple[str, ...], bool]]:
    infos = archive.infolist()
    if len(infos) > limits.max_entries:
        raise PackageError(f"archive has more than {limits.max_entries} entries")
    records: list[tuple[zipfile.ZipInfo, tuple[str, ...], bool]] = []
    exact_names: set[str] = set()
    folded_names: set[str] = set()
    folded_parts: dict[tuple[str, ...], tuple[str, ...]] = {}
    file_names: set[tuple[str, ...]] = set()
    for info in infos:
        is_dir = info.is_dir()
        parts = _safe_name(info.filename, directory=is_dir)
        name = "/".join(parts)
        folded = name.casefold()
        if name in exact_names or folded in folded_names:
            raise PackageError(f"duplicate or case-colliding archive path {info.filename!r}")
        exact_names.add(name)
        folded_names.add(folded)
        for end in range(1, len(parts) + 1):
            prefix = parts[:end]
            folded_prefix = tuple(component.casefold() for component in prefix)
            original = folded_parts.setdefault(folded_prefix, prefix)
            if original != prefix:
                raise PackageError(f"case-colliding archive directory path {'/'.join(prefix)!r}")

        mode = (info.external_attr >> 16) & 0xFFFF
        file_type = stat.S_IFMT(mode)
        if file_type == stat.S_IFLNK:
            raise PackageError(f"symlink archive member is not allowed: {info.filename!r}")
        if file_type and file_type not in ({stat.S_IFDIR} if is_dir else {stat.S_IFREG}):
            raise PackageError(f"special archive member is not allowed: {info.filename!r}")
        if is_dir and file_type not in (0, stat.S_IFDIR):
            raise PackageError(f"directory entry has inconsistent type: {info.filename!r}")
        if not is_dir and file_type not in (0, stat.S_IFREG):
            raise PackageError(f"file entry has inconsistent type: {info.filename!r}")
        if info.flag_bits & 0x1:
            raise PackageError(f"encrypted archive member is not supported: {info.filename!r}")
        if info.file_size < 0 or info.file_size > limits.max_member_bytes:
            raise PackageError(f"archive member exceeds size limit: {info.filename!r}")
        if not is_dir and info.file_size:
            if info.compress_size == 0 or info.file_size / info.compress_size > limits.max_compression_ratio:
                raise PackageError(f"archive member exceeds compression ratio limit: {info.filename!r}")
        if not is_dir:
            file_names.add(parts)
        records.append((info, parts, is_dir))

    total = sum(info.file_size for info, _, is_dir in records if not is_dir)
    if total > limits.max_total_bytes:
        raise PackageError(f"archive expands beyond {limits.max_total_bytes} bytes")
    for _, parts, _ in records:
        for end in range(1, len(parts)):
            if parts[:end] in file_names:
                raise PackageError(f"archive file is also used as a parent directory: {'/'.join(parts[:end])!r}")
    return records


def extract_package(
    archive_path: str | os.PathLike[str],
    destination_dir: str | os.PathLike[str],
    *,
    limits: ArchiveLimits = ArchiveLimits(),
) -> Path:
    """Safely extract a ``.cap`` ZIP into a new directory.

    All member names and types are checked before writing. Symlinks, special
    files, encrypted entries, path traversal, duplicate names, and oversized
    archives are rejected. Existing destinations are never overwritten.
    """
    archive_file = Path(archive_path)
    try:
        archive_stat = archive_file.lstat()
    except OSError as exc:
        raise PackageError(f"cannot inspect archive path: {exc}") from exc
    if (
        stat.S_ISLNK(archive_stat.st_mode)
        or bool(getattr(archive_stat, "st_file_attributes", 0) & 0x400)
        or not stat.S_ISREG(archive_stat.st_mode)
    ):
        raise PackageError("archive path must be a regular file, not a symlink or reparse point")
    destination_arg = Path(destination_dir).absolute()
    if not destination_arg.name or destination_arg.name in {".", ".."}:
        raise PackageError("destination must name a new directory")
    parent = destination_arg.parent.resolve()
    if not parent.is_dir():
        raise PackageError("destination parent directory does not exist")
    destination = parent / destination_arg.name
    if destination.exists() or destination.is_symlink():
        raise PackageError("destination already exists")

    try:
        archive = zipfile.ZipFile(archive_file, mode="r")
    except (OSError, zipfile.BadZipFile) as exc:
        raise PackageError(f"cannot open capability ZIP archive: {exc}") from exc

    staging: Path | None = None
    try:
        with archive:
            records = _validated_members(archive, limits)
            staging = Path(tempfile.mkdtemp(prefix=".cap-extract-", dir=parent))
            for info, parts, is_dir in records:
                target = staging.joinpath(*parts)
                if is_dir:
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info, "r") as source, target.open("xb") as output:
                    shutil.copyfileobj(source, output, length=1024 * 1024)
            package_issues = validate_package(staging)
            if package_issues:
                raise PackageError("extracted package validation failed:\n" + "\n".join(str(issue) for issue in package_issues))
            if destination.exists() or destination.is_symlink():
                raise PackageError("destination appeared during extraction")
            os.rename(staging, destination)
            staging = None
    except PackageError:
        raise
    except (EOFError, OSError, RuntimeError, zipfile.BadZipFile, zlib.error, RecursionError) as exc:
        raise PackageError(f"archive extraction failed: {exc}") from exc
    finally:
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)
    return destination
