"""Collect generated task files for download from the Playground."""
from __future__ import annotations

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
