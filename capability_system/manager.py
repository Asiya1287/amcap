"""Unified local capability discovery, installation, and execution API."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import venv
from pathlib import Path
from typing import Any, Callable, Literal
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from .archive import extract_package
from .discovery import CapabilityDiscovery
from .runtime import CapabilityRuntime, MissingSecretsError, RuntimePolicyError


class CapabilityManagerError(RuntimeError):
    """A manager operation could not complete under its current mode/policy."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "capability_error",
        details: dict[str, Any] | None = None,
        recovery: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.details = dict(details or {})
        self.recovery = recovery

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "error": str(self),
            "error_code": self.code,
            "details": dict(self.details),
        }
        if self.recovery:
            payload["recovery"] = self.recovery
        return payload


PermissionApprover = Callable[[dict[str, Any]], list[str] | tuple[str, ...]]


class CapabilityManager:
    """Bring discovery, verified installation, and local execution together.

    ``auto`` can use the configured registry to find and install packages.
    ``manual`` never contacts a registry and executes only already installed
    capabilities. Registry downloads are hash-checked before runtime install.
    Dependency installs use a separate per-install venv and a minimal launch
    environment that never includes capability secrets.
    """

    def __init__(
        self,
        runtime: CapabilityRuntime,
        user_id: str,
        *,
        mode: Literal["auto", "manual"] = "manual",
        registry_url: str | None = None,
        permission_approver: PermissionApprover | None = None,
        dependency_timeout_seconds: float = 900.0,
    ) -> None:
        if mode not in {"auto", "manual"}:
            raise ValueError("mode must be 'auto' or 'manual'")
        if not isinstance(user_id, str) or not user_id:
            raise ValueError("user_id must be a nonempty string")
        if dependency_timeout_seconds <= 0:
            raise ValueError("dependency_timeout_seconds must be positive")
        self.runtime = runtime
        self.user_id = user_id
        self.mode = mode
        self.registry_url = registry_url.rstrip("/") if registry_url else None
        self.discovery = CapabilityDiscovery(runtime, self.registry_url)
        self.permission_approver = permission_approver
        self.dependency_timeout_seconds = dependency_timeout_seconds

    def discover(self, query: str = "", *, limit: int = 25) -> dict[str, Any]:
        return self.discovery.discover(
            self.user_id,
            query,
            include_registry=self.mode == "auto",
            limit=limit,
        )

    def inspect(self, capability_id: str) -> dict[str, Any]:
        return self.discovery.inspect(
            self.user_id,
            capability_id,
            include_registry=self.mode == "auto",
        )

    def install(
        self,
        capability_id: str,
        *,
        archive_path: str | os.PathLike[str] | None = None,
        version: str | None = None,
        approved_permissions: list[str] | tuple[str, ...] | None = None,
        acknowledge_escalation: bool = False,
    ) -> dict[str, Any]:
        """Install a local archive or an active registry version in Auto Mode."""
        if archive_path is None and self.mode != "auto":
            raise CapabilityManagerError("Manual Mode installs only from an explicitly provided local archive")
        if archive_path is None and self.registry_url is None:
            raise CapabilityManagerError("Auto Mode requires a registry URL to install by capability ID")

        manifest: dict[str, Any] | None = None
        downloaded: Path | None = None
        try:
            if archive_path is None:
                downloaded, manifest = self._download_registry_archive(capability_id, version)
                archive_path = downloaded
            if self.permission_approver is not None and not manifest:
                manifest = self._read_manifest(Path(archive_path))
            if approved_permissions is None:
                approved_permissions = self.permission_approver(manifest) if manifest and self.permission_approver else ()
            result = self.runtime.install_archive(
                self.user_id,
                archive_path,
                approved_permissions=approved_permissions,
                acknowledge_escalation=acknowledge_escalation,
            )
            if self.mode == "auto":
                self._ensure_dependencies(capability_id)
            return result
        except RuntimePolicyError as exc:
            raise CapabilityManagerError(str(exc)) from exc
        finally:
            if downloaded is not None:
                try:
                    downloaded.unlink()
                except OSError:
                    pass

    def execute(self, capability_id: str, tool_name: str, tool_input: Any) -> Any:
        """Execute an installed tool. This method never contacts the registry."""
        try:
            if self.runtime.executor is None:
                raise CapabilityManagerError("no capability executor is configured", code="sandbox_unavailable")
            plan = self.runtime.prepare_execution(self.user_id, capability_id, tool_name)
        except MissingSecretsError as exc:
            info = exc.to_dict()
            raise CapabilityManagerError(
                str(exc),
                code="missing_secrets",
                details={
                    "capability_id": exc.capability_id,
                    "missing_keys": list(exc.missing_keys),
                    "missing_secrets": info["missing_secrets"],
                },
                recovery=info["instructions"],
            ) from exc
        except RuntimePolicyError as exc:
            raise CapabilityManagerError(str(exc), code="runtime_policy_error") from exc
        self._provision_plan(plan, allow_install=self.mode == "auto")
        try:
            return self.runtime.execute_tool(self.user_id, capability_id, tool_name, tool_input)
        except MissingSecretsError as exc:
            info = exc.to_dict()
            raise CapabilityManagerError(
                str(exc),
                code="missing_secrets",
                details={
                    "capability_id": exc.capability_id,
                    "missing_keys": list(exc.missing_keys),
                    "missing_secrets": info["missing_secrets"],
                },
                recovery=info["instructions"],
            ) from exc
        except RuntimePolicyError as exc:
            raise CapabilityManagerError(str(exc), code="runtime_policy_error") from exc

    def run(self, capability_id: str, tool_name: str, tool_input: Any) -> Any:
        """Run a tool, installing its latest active registry version in Auto Mode."""
        installed = any(item["id"] == capability_id for item in self.runtime.list_installed(self.user_id))
        if not installed:
            if self.mode == "manual":
                raise CapabilityManagerError(
                    f"{capability_id!r} is not installed; Manual Mode uses installed capabilities only"
                )
            self.install(capability_id)
        return self.execute(capability_id, tool_name, tool_input)

    def run_best(self, query: str, tool_name: str, tool_input: Any) -> Any:
        """Choose the highest-ranked candidate for *query* and run its tool."""
        candidates = self.discover(query, limit=1)["items"]
        if not candidates:
            raise CapabilityManagerError(f"no capability matched {query!r}")
        return self.run(candidates[0]["id"], tool_name, tool_input)

    def _download_registry_archive(
        self, capability_id: str, version: str | None
    ) -> tuple[Path, dict[str, Any]]:
        assert self.registry_url is not None
        if version is None:
            details = self.discovery.inspect(self.user_id, capability_id, include_registry=True)
            registry = details.get("registry")
            versions = registry.get("versions", []) if isinstance(registry, dict) else []
            active = [item for item in versions if isinstance(item, dict) and item.get("status") == "active"]
            if not active:
                raise CapabilityManagerError("registry has no active version for this capability")
            version_info = active[0]
            version = version_info.get("version")
        else:
            version_info = self._registry_json(
                f"{self.registry_url}/v1/capabilities/{quote(capability_id, safe='')}/versions/{quote(version, safe='')}"
            )
        if not isinstance(version_info, dict) or version_info.get("status") != "active":
            raise CapabilityManagerError("only active registry versions can be auto-installed")
        expected_hash = version_info.get("sha256")
        expected_size = version_info.get("size")
        if not isinstance(expected_hash, str) or len(expected_hash) != 64 or not isinstance(expected_size, int):
            raise CapabilityManagerError("registry returned invalid package integrity metadata")
        url = (
            f"{self.registry_url}/v1/capabilities/{quote(capability_id, safe='')}"
            f"/versions/{quote(version, safe='')}/download"
        )
        request = Request(url, headers={"Accept": "application/vnd.capability+zip"}, method="GET")
        try:
            with urlopen(request, timeout=30) as response:
                content = response.read(300 * 1024 * 1024 + 1)
                header_hash = response.headers.get("X-Content-SHA256", "")
        except (HTTPError, URLError, OSError) as exc:
            raise CapabilityManagerError(f"registry package download failed: {exc}") from exc
        if len(content) > 300 * 1024 * 1024 or len(content) != expected_size:
            raise CapabilityManagerError("registry package size did not match its metadata")
        digest = hashlib.sha256(content).hexdigest()
        if digest != expected_hash or (header_hash and header_hash != digest):
            raise CapabilityManagerError("registry package checksum verification failed")
        with tempfile.NamedTemporaryFile(prefix="manager-download-", suffix=".cap", dir=self.runtime.staging_dir, delete=False) as output:
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
            destination = Path(output.name)
        manifest = version_info.get("manifest")
        return destination, manifest if isinstance(manifest, dict) else {}

    def _registry_json(self, url: str) -> dict[str, Any]:
        request = Request(url, headers={"Accept": "application/json"}, method="GET")
        try:
            with urlopen(request, timeout=10) as response:
                payload = response.read(5 * 1024 * 1024 + 1)
            if len(payload) > 5 * 1024 * 1024:
                raise CapabilityManagerError("registry metadata response exceeds 5 MiB")
            value = json.loads(payload.decode("utf-8"))
        except CapabilityManagerError:
            raise
        except (HTTPError, URLError, OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise CapabilityManagerError(f"registry metadata request failed: {exc}") from exc
        if not isinstance(value, dict):
            raise CapabilityManagerError("registry returned invalid version metadata")
        return value

    def _ensure_dependencies(self, capability_id: str) -> None:
        installed = self.runtime.inspect_installed(self.user_id, capability_id)
        if not installed["manifest"]["runtime"]["dependencies"] or not installed["manifest"]["tools"]:
            return
        tool = installed["manifest"]["tools"][0]
        plan = self.runtime.prepare_execution(self.user_id, capability_id, tool["name"], validate_secrets=False)
        self._provision_plan(plan, allow_install=True)

    def _read_manifest(self, archive: Path) -> dict[str, Any]:
        with tempfile.TemporaryDirectory(prefix="manager-manifest-", dir=self.runtime.staging_dir) as directory:
            destination = Path(directory) / "package"
            try:
                extract_package(archive, destination, limits=self.runtime.archive_limits)
                manifest = json.loads((destination / "capability.json").read_text(encoding="utf-8"))
            except Exception as exc:
                raise CapabilityManagerError(f"capability archive could not be inspected: {exc}") from exc
        if not isinstance(manifest, dict):
            raise CapabilityManagerError("capability manifest is invalid")
        return manifest

    @staticmethod
    def _venv_python(path: Path) -> Path:
        return path / ("Scripts/python.exe" if os.name == "nt" else "bin/python")

    @staticmethod
    def _pip_environment() -> dict[str, str]:
        # These are process-launch/runtime values only. PIP_* configuration and
        # arbitrary host variables are deliberately excluded.
        allowed = ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "HOME", "TMPDIR", "APPDATA", "LOCALAPPDATA")
        return {name: os.environ[name] for name in allowed if name in os.environ}

    def _provision_plan(self, plan: Any, *, allow_install: bool) -> None:
        if not plan.dependencies:
            return
        python = self._venv_python(plan.environment_directory)
        marker = plan.environment_directory / ".capability-dependencies.json"
        expected = json.dumps({"python": plan.python_requirement, "dependencies": list(plan.dependencies)}, sort_keys=True)
        if python.is_file() and marker.is_file():
            try:
                if marker.read_text(encoding="utf-8") == expected:
                    return
            except OSError:
                pass
            raise CapabilityManagerError("installed dependency environment does not match this immutable version")
        if not allow_install:
            if python.is_file():
                return
            raise CapabilityManagerError(
                "Manual Mode cannot install pip packages; provision this capability environment before going offline"
            )
        if not python.is_file():
            if plan.environment_directory.exists() and any(plan.environment_directory.iterdir()):
                raise CapabilityManagerError("capability environment directory is not empty and has no valid Python interpreter")
            try:
                venv.EnvBuilder(with_pip=True, clear=False).create(plan.environment_directory)
            except Exception as exc:
                raise CapabilityManagerError(f"could not create the capability Python environment: {exc}") from exc
        python = self._venv_python(plan.environment_directory)
        command = [
            str(python), "-m", "pip", "--isolated", "install", "--disable-pip-version-check", "--no-input",
            "--only-binary=:all:", *plan.dependencies,
        ]
        import subprocess

        try:
            result = subprocess.run(
                command,
                cwd=plan.working_directory,
                env=self._pip_environment(),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.dependency_timeout_seconds,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise CapabilityManagerError(f"dependency installation failed: {exc}") from exc
        if result.returncode != 0:
            raise CapabilityManagerError(
                "dependency installation failed with exit code " + str(result.returncode)
                + "\n" + (result.stderr or result.stdout)[-8000:]
            )
        marker.write_text(expected, encoding="utf-8")

