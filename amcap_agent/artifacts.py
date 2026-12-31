"""Collect generated task files for download from the Playground."""
from __future__ import annotations

import re
import shutil
import uuid
from pathlib import Path
from typing import Any

from capability_system.runtime import _user_key


def output_snapshot(runtime: Any, user_id: str, capability_id: str) -> dict[Path, tuple[int, int]]:
    """Record output files before a tool runs, so older files stay out of the task."""
    if not capability_id or any(c in capability_id for c in "/\\") or capability_id in {".", ".."}:
        return {}
    root = runtime.users_dir / _user_key(user_id) / "work" / capability_id
    files = {}
    for folder in (root / "outputs", root / "output"):
        if not folder.is_dir() or folder.is_symlink():
            continue
        for path in folder.rglob("*"):
            try:
                if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(folder.resolve()):
                    continue
                stat = path.stat()
                files[path] = (stat.st_mtime_ns, stat.st_size)
            except OSError:
                continue
    if root.is_dir() and not root.is_symlink():
        for path in root.iterdir():
            try:
                if path.name.startswith(".") or path.is_symlink() or not path.is_file():
                    continue
                if not path.resolve().is_relative_to(root.resolve()):
                    continue
                stat = path.stat()
                files[path] = (stat.st_mtime_ns, stat.st_size)
            except OSError:
                continue
    return files


def collect_outputs(runtime: Any, user_id: str, capability_id: str, task_id: str,
                    before: dict[Path, tuple[int, int]]) -> list[dict[str, Any]]:
    """Copy new or updated outputs into the task's persistent download store."""
    after = output_snapshot(runtime, user_id, capability_id)
    artifacts = []
    destination = runtime.root_dir / "task-artifacts" / task_id
    for path, signature in after.items():
        if before.get(path) == signature:
            continue
        artifact_id = uuid.uuid4().hex
        try:
            destination.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, destination / artifact_id)
        except OSError:
            continue
        artifacts.append({"id": artifact_id, "name": path.name, "size": signature[1]})
    return artifacts


def _runtime_prefixes(runtime: Any, user_id: str, capability_id: str) -> list[str]:
    """Return runtime directory prefixes ordered from most specific to least specific."""
    bases: list[Path] = []
    users_dir = getattr(runtime, "users_dir", None)
    root_dir = getattr(runtime, "root_dir", None)
    safe_cap = bool(capability_id) and not any(c in capability_id for c in "/\\") and capability_id not in {".", ".."}
    if users_dir is not None:
        users_path = Path(users_dir)
        user_path = users_path / _user_key(user_id)
        if safe_cap:
            bases.append(user_path / "work" / capability_id)
        bases.append(user_path)
        bases.append(users_path)
    if root_dir is not None:
        bases.append(Path(root_dir))
    prefixes: list[str] = []
    seen: set[str] = set()
    for base in bases:
        candidates = [base]
        try:
            candidates.append(base.resolve())
        except OSError:
            pass
        for candidate in candidates:
            for text in (str(candidate), candidate.as_posix()):
                cleaned = text.rstrip("/\\")
                if cleaned and cleaned not in seen:
                    seen.add(cleaned)
                    prefixes.append(cleaned)
    prefixes.sort(key=len, reverse=True)
    return prefixes


def _sanitize_text(text: str, prefixes: list[str]) -> str:
    for prefix in prefixes:
        escaped = re.escape(prefix)
        text = re.sub(escaped + r"[/\\]+", "", text)
        text = re.sub(escaped + r"(?=$|[\s\"',;:\)])", ".", text)
    return text


def sanitize_tool_output(runtime: Any, user_id: str, capability_id: str, value: Any) -> Any:
    """Strip host/runtime directory prefixes from structured tool output."""
    prefixes = _runtime_prefixes(runtime, user_id, capability_id)
    if not prefixes:
        return value

    def _walk(item: Any) -> Any:
        if isinstance(item, str):
            return _sanitize_text(item, prefixes)
        if isinstance(item, list):
            return [_walk(entry) for entry in item]
        if isinstance(item, tuple):
            return [_walk(entry) for entry in item]
        if isinstance(item, dict):
            return {
                (_sanitize_text(k, prefixes) if isinstance(k, str) else k): _walk(v)
                for k, v in item.items()
            }
        return item

    return _walk(value)
