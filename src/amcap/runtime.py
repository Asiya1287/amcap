"""Small per-OS-user local capability store and explicit trust registry."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from amcap.archive import ArchiveError, inspect_archive
from amcap.manifest import ManifestError, load_manifest


class RuntimeErrorAMCAP(ValueError):
    """A local runtime operation could not safely complete."""


def default_data_dir() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
    return base / "amcap"


class CapabilityManager:
    """Manual local interface. Capability code always runs as the OS user."""

    def __init__(self, data_dir: Path | None = None) -> None:
        self.data_dir = (data_dir or default_data_dir()).resolve()
        self.install_dir = self.data_dir / "capabilities"
        self.state_path = self.data_dir / "state.json"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        if not self.state_path.exists():
            self._save({"trusted_digests": [], "trusted_registries": [], "installations": {}})

    def _load(self) -> dict[str, Any]:
        try:
            value = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeErrorAMCAP(f"Cannot read local runtime state: {exc}") from exc
        if not isinstance(value, dict) or not isinstance(value.get("installations"), dict):
            raise RuntimeErrorAMCAP("Local runtime state is malformed")
        return value

    def _save(self, value: dict[str, Any]) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix="state-", dir=self.data_dir)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(value, stream, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.state_path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def approve(self, digest: str) -> None:
        state = self._load()
        trusted = set(state.get("trusted_digests", []))
        trusted.add(digest.lower())
        state["trusted_digests"] = sorted(trusted)
        self._save(state)

    def is_trusted(self, digest: str) -> bool:
        return digest.lower() in self._load().get("trusted_digests", [])

    def trust_platform(self, enabled: bool = True) -> None:
        """Enable or revoke auto-mode trust for the configured AMCAP platform."""
        state = self._load()
        state["trust_all_platform_capabilities"] = bool(enabled)
        self._save(state)

    def platform_is_trusted(self) -> bool:
        return self._load().get("trust_all_platform_capabilities", False) is True

    def install(self, archive_path: Path, expected_sha256: str | None = None) -> dict[str, Any]:
        try:
            files = inspect_archive(archive_path, expected_sha256)
        except (ArchiveError, OSError) as exc:
            raise RuntimeErrorAMCAP(str(exc)) from exc
        digest = _sha256(archive_path)
        if not self.is_trusted(digest):
            raise RuntimeErrorAMCAP(f"Release digest requires explicit trust approval: sha256:{digest}")

        target = self.install_dir / digest
        self.install_dir.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix="install-", dir=self.install_dir))
        try:
            with zipfile.ZipFile(archive_path) as archive:
                for info in archive.infolist():
                    destination = (staging / Path(*info.filename.rstrip("/").split("/"))).resolve()
                    if destination != staging and staging not in destination.parents:
                        raise RuntimeErrorAMCAP(f"Archive path escaped install directory: {info.filename}")
                    if info.is_dir():
                        destination.mkdir(parents=True, exist_ok=True)
                        continue
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(info) as source, destination.open("wb") as output:
                        shutil.copyfileobj(source, output)
            manifest = load_manifest(staging / "capability.yaml")
            if set(files) != {p.relative_to(staging).as_posix() for p in staging.rglob("*") if p.is_file()}:
                raise RuntimeErrorAMCAP("Extracted file list changed during install")
            if target.exists():
                shutil.rmtree(target)
            os.replace(staging, target)
        except (OSError, zipfile.BadZipFile, ManifestError) as exc:
            raise RuntimeErrorAMCAP(f"Install failed: {exc}") from exc
        finally:
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)
        state = self._load()
        state["installations"][manifest["id"]] = {"digest": digest, "version": manifest["version"]}
        self._save(state)
        return {"id": manifest["id"], "version": manifest["version"], "digest": digest}

    def list_installed(self) -> list[dict[str, str]]:
        return [
            {"id": name, "version": info["version"], "digest": info["digest"]}
            for name, info in sorted(self._load()["installations"].items())
        ]

    def installed_path(self, capability_id: str) -> Path:
        entry = self._load()["installations"].get(capability_id)
        if entry is None:
            raise RuntimeErrorAMCAP(f"Capability is not installed: {capability_id}")
        path = self.install_dir / entry["digest"]
        if not path.is_dir():
            raise RuntimeErrorAMCAP(f"Installed capability files are missing: {capability_id}")
        return path

    def uninstall(self, capability_id: str) -> None:
        state = self._load()
        entry = state["installations"].pop(capability_id, None)
        if entry is None:
            raise RuntimeErrorAMCAP(f"Capability is not installed: {capability_id}")
        self._save(state)
        shutil.rmtree(self.install_dir / entry["digest"], ignore_errors=True)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()
