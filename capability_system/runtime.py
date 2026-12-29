"""Per-user capability installs, permission policy, and secret-safe execution plans."""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any, Iterable, Mapping, Protocol

from .archive import ArchiveLimits, PackageError, extract_package
from .structured import normalize_tool_output, validate_tool_input


_CAPABILITY_ID_RE = re.compile(r"^[a-z0-9]+(?:[.-][a-z0-9]+)*$")
_VERSION_RE = re.compile(
    r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$"
)
_ENV_RE = re.compile(r"^[A-Z_][A-Z0-9_]*$")
_ENV_DENY_EXACT = {
    "PATH",
    "HOME",
    "USERPROFILE",
    "HOMEDRIVE",
    "HOMEPATH",
    "SYSTEMROOT",
    "WINDIR",
    "TEMP",
    "TMP",
    "COMSPEC",
}


class RuntimePolicyError(Exception):
    """A per-user runtime policy or installation error."""


class MissingSecretsError(RuntimePolicyError):
    """Raised when one or more required secrets/environment variables are missing."""

    def __init__(
        self,
        capability_id: str,
        missing: list[dict[str, Any]],
        *,
        user_id: str | None = None,
    ) -> None:
        self.capability_id = capability_id
        self.missing = tuple(dict(item) for item in missing)
        self.missing_keys = tuple(item["key_name"] for item in missing)
        self.user_id = user_id
        keys_text = ", ".join(self.missing_keys)
        super().__init__(
            f"Missing required secret(s) for {capability_id}: {keys_text}. "
            "Configure them in User secrets and retry."
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "error_code": "missing_secrets",
            "capability_id": self.capability_id,
            "missing_keys": list(self.missing_keys),
            "missing_secrets": [dict(item) for item in self.missing],
            "message": str(self),
            "instructions": (
                f"Open User secrets in Agent Playground (or POST /v1/secrets) and configure: "
                f"{', '.join(self.missing_keys)}."
            ),
        }


class PermissionEscalation(RuntimePolicyError):
    """Raised when an upgrade asks for scopes beyond the installed version."""

    def __init__(self, capability_id: str, old_version: str, new_version: str, permissions: list[str]):
        super().__init__(
            f"upgrade from {old_version} to {new_version} requests new permissions for {capability_id}: "
            + ", ".join(permissions)
        )
        self.capability_id = capability_id
        self.old_version = old_version
        self.new_version = new_version
        self.permissions = tuple(permissions)


class SandboxUnavailable(RuntimePolicyError):
    """Raised when execution is requested without an enforcing sandbox backend."""


class SecretProtector(Protocol):
    """Host-provided authenticated encryption for secrets stored at rest."""

    def protect(self, plaintext: bytes, entropy: bytes) -> bytes: ...

    def unprotect(self, ciphertext: bytes, entropy: bytes) -> bytes: ...


class SandboxExecutor(Protocol):
    """Pluggable host backend that runs a tool from an execution plan.

    A production executor should enforce filesystem, network, and process
    scopes at the OS boundary. All executors must use ``plan.environment`` as
    their full environment input, not merge it with the host process environment.
    """

    def execute(self, plan: "ExecutionPlan", tool_input: Any) -> Any: ...


@dataclass(frozen=True)
class ExecutionPlan:
    user_key: str
    capability_id: str
    version: str
    tool_name: str
    implementation: str
    package_root: Path
    working_directory: Path
    environment_directory: Path
    input_schema: Any
    python_requirement: str
    dependencies: tuple[str, ...]
    environment: Mapping[str, str] = field(repr=False)
    effective_permissions: tuple[str, ...]
    private_environment: Mapping[str, str] = field(default_factory=dict, repr=False)


class WindowsDPAPIProtector:
    """Authenticated, current-Windows-user encryption using DPAPI."""

    class _DataBlob(ctypes.Structure):
        _fields_ = [("cbData", ctypes.c_ulong), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]

    def __init__(self) -> None:
        if os.name != "nt":
            raise RuntimePolicyError("Windows DPAPI secret protection is only available on Windows")
        from ctypes import wintypes

        self._wintypes = wintypes
        self._crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        blob_pointer = ctypes.POINTER(self._DataBlob)
        self._crypt32.CryptProtectData.argtypes = [
            blob_pointer,
            wintypes.LPCWSTR,
            blob_pointer,
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.DWORD,
            blob_pointer,
        ]
        self._crypt32.CryptProtectData.restype = wintypes.BOOL
        self._crypt32.CryptUnprotectData.argtypes = [
            blob_pointer,
            ctypes.POINTER(wintypes.LPWSTR),
            blob_pointer,
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.DWORD,
            blob_pointer,
        ]
        self._crypt32.CryptUnprotectData.restype = wintypes.BOOL
        self._kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        self._kernel32.LocalFree.restype = ctypes.c_void_p

    @classmethod
    def _blob(cls, data: bytes) -> tuple["WindowsDPAPIProtector._DataBlob", Any]:
        buffer = ctypes.create_string_buffer(data, max(len(data), 1))
        blob = cls._DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
        return blob, buffer

    def protect(self, plaintext: bytes, entropy: bytes) -> bytes:
        input_blob, input_buffer = self._blob(plaintext)
        entropy_blob, entropy_buffer = self._blob(entropy)
        output_blob = self._DataBlob()
        success = self._crypt32.CryptProtectData(
            ctypes.byref(input_blob),
            None,
            ctypes.byref(entropy_blob),
            None,
            None,
            0x1,
            ctypes.byref(output_blob),
        )
        _ = input_buffer, entropy_buffer
        if not success:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            return ctypes.string_at(output_blob.pbData, output_blob.cbData)
        finally:
            self._kernel32.LocalFree(ctypes.cast(output_blob.pbData, ctypes.c_void_p))

    def unprotect(self, ciphertext: bytes, entropy: bytes) -> bytes:
        input_blob, input_buffer = self._blob(ciphertext)
        entropy_blob, entropy_buffer = self._blob(entropy)
        output_blob = self._DataBlob()
        success = self._crypt32.CryptUnprotectData(
            ctypes.byref(input_blob),
            None,
            ctypes.byref(entropy_blob),
            None,
            None,
            0x1,
            ctypes.byref(output_blob),
        )
        _ = input_buffer, entropy_buffer
        if not success:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            return ctypes.string_at(output_blob.pbData, output_blob.cbData)
        finally:
            self._kernel32.LocalFree(ctypes.cast(output_blob.pbData, ctypes.c_void_p))


def _now() -> int:
    return int(time.time())


def _user_key(user_id: str) -> str:
    if not isinstance(user_id, str) or not user_id or len(user_id) > 256:
        raise RuntimePolicyError("user id must be a nonempty string of at most 256 characters")
    try:
        encoded = user_id.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise RuntimePolicyError("user id contains invalid Unicode") from exc
    return hashlib.sha256(encoded).hexdigest()


_LOCAL_DEFAULT_KEY = hashlib.sha256(b"capability-system/local-default-secrets/v1").hexdigest()


def secret_requirements(manifest: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Return normalized secret metadata keyed by environment variable name."""
    specs: dict[str, dict[str, Any]] = {}
    for entry in manifest.get("secrets") or ():
        if isinstance(entry, dict) and isinstance(entry.get("key_name"), str):
            key_name = entry["key_name"]
            scope = entry.get("scope") if entry.get("scope") in {"user", "system"} else "user"
            allow_default = bool(entry.get("allow_default", False)) if scope == "system" else False
            specs[key_name] = {
                "key_name": key_name,
                "required": bool(entry.get("required", False)),
                "scope": scope,
                "allow_default": allow_default,
                "description": str(entry.get("description") or ""),
            }
    for entry in manifest.get("end_user_requirements") or ():
        if not isinstance(entry, dict):
            continue
        env_name = entry.get("key_name") or entry.get("env")
        if not isinstance(env_name, str) or not env_name or env_name in specs:
            continue
        is_credential = entry.get("kind") == "credential"
        scope = entry.get("scope") if entry.get("scope") in {"user", "system"} else ("user" if is_credential else "system")
        allow_default = False if scope == "user" else bool(entry.get("allow_default", True))
        specs[env_name] = {
            "key_name": env_name,
            "required": bool(entry.get("required", False)),
            "scope": scope,
            "allow_default": allow_default,
            "description": str(entry.get("description") or ""),
        }
    defaults = manifest.get("environment_defaults") or {}
    if isinstance(defaults, Mapping):
        for key_name in defaults:
            if isinstance(key_name, str) and key_name not in specs:
                specs[key_name] = {
                    "key_name": key_name,
                    "required": False,
                    "scope": "system",
                    "allow_default": True,
                    "description": "",
                }
    return specs


def _reserved_environment_name(name: str) -> bool:
    return name in _ENV_DENY_EXACT or name.startswith(("PYTHON", "LD_", "DYLD_"))


def _scope(kind: str, value: str) -> str:
    return f"{kind}:{value}"


def requested_permissions(manifest: dict[str, Any]) -> list[str]:
    permissions = manifest.get("permissions", {})
    result: list[str] = []
    filesystem = permissions.get("filesystem", {})
    for access in ("read", "write"):
        for path in filesystem.get(access, []):
            result.append(_scope(f"filesystem.{access}", path))
    for value in permissions.get("network", {}).get("connect", []):
        result.append(_scope("network.connect", value))
    for value in permissions.get("process", {}).get("execute", []):
        result.append(_scope("process.execute", value))
    for value in permissions.get("environment", {}).get("read", []):
        result.append(_scope("environment.read", value))
    return sorted(set(result))


def _split_scope(value: str) -> tuple[str, str]:
    if not isinstance(value, str) or ":" not in value:
        raise RuntimePolicyError(f"invalid permission scope {value!r}")
    kind, target = value.split(":", 1)
    if kind not in {
        "filesystem.read",
        "filesystem.write",
        "network.connect",
        "process.execute",
        "environment.read",
    } or not target:
        raise RuntimePolicyError(f"invalid permission scope {value!r}")
    if kind in {"filesystem.read", "filesystem.write"} and not _safe_permission_path(target):
        raise RuntimePolicyError(f"invalid filesystem permission scope {value!r}")
    if kind == "network.connect" and not re.fullmatch(
        r"(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*",
        target,
    ):
        raise RuntimePolicyError(f"invalid network permission scope {value!r}")
    if kind == "process.execute" and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]*", target):
        raise RuntimePolicyError(f"invalid process permission scope {value!r}")
    if kind == "environment.read" and (not _ENV_RE.fullmatch(target) or _reserved_environment_name(target)):
        raise RuntimePolicyError(f"invalid or reserved environment permission scope {value!r}")
    return kind, target


def _safe_permission_path(value: str) -> bool:
    if not value or len(value) > 1024 or "\x00" in value or "\\" in value or ":" in value or value.startswith("/"):
        return False
    path = value[:-3] if value.endswith("/**") else value
    if "*" in path or "?" in path:
        return False
    parts = path.split("/")
    if len(parts) > 128 or any(part in {"", ".", ".."} for part in parts):
        return False
    for part in parts:
        if any(character in part for character in '<>"|?*') or part.endswith((".", " ")):
            return False
        device = part.split(".", 1)[0].casefold()
        if device in {"con", "prn", "aux", "nul"} or re.fullmatch(r"(?:com|lpt)[1-9]", device):
            return False
    return True


def _path_covers(grant: str, request: str) -> bool:
    grant_recursive = grant.endswith("/**")
    request_recursive = request.endswith("/**")
    grant_base = grant[:-3] if grant_recursive else grant
    request_base = request[:-3] if request_recursive else request
    grant_parts = tuple(grant_base.split("/"))
    request_parts = tuple(request_base.split("/"))
    if grant_recursive:
        return len(request_parts) >= len(grant_parts) and request_parts[: len(grant_parts)] == grant_parts
    return not request_recursive and grant_parts == request_parts


def scope_covers(grant: str, request: str) -> bool:
    """Return whether a granted scope covers a requested operation scope."""
    grant_kind, grant_target = _split_scope(grant)
    request_kind, request_target = _split_scope(request)
    if grant_kind != request_kind:
        return False
    if grant_kind in {"filesystem.read", "filesystem.write"}:
        return _path_covers(grant_target, request_target)
    return grant_target == request_target


def permission_escalations(old: list[str], new: list[str]) -> list[str]:
    return sorted(scope for scope in new if not any(scope_covers(previous, scope) for previous in old))


def _effective_permissions(requested: list[str], granted: list[str]) -> tuple[str, ...]:
    effective: set[str] = set()
    for request in requested:
        for grant in granted:
            if scope_covers(grant, request):
                effective.add(request)
            elif scope_covers(request, grant):
                effective.add(grant)
    return tuple(sorted(effective))


def _default_to_environment_string(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        raise RuntimePolicyError("environment defaults must be JSON scalar values")
    if isinstance(value, float):
        return json.dumps(value, allow_nan=False, separators=(",", ":"))
    return str(value)


def _redact_private_values(value: Any, private_values: Iterable[str]) -> Any:
    replacements = sorted({item for item in private_values if item}, key=len, reverse=True)
    if isinstance(value, str):
        for secret in replacements:
            value = value.replace(secret, "[REDACTED]")
        return value
    if isinstance(value, list):
        return [_redact_private_values(item, replacements) for item in value]
    if isinstance(value, dict):
        safe = {}
        for key, item in value.items():
            safe_key = _redact_private_values(key, replacements) if isinstance(key, str) else key
            safe[safe_key] = _redact_private_values(item, replacements)
        return safe
    return value


class CapabilityRuntime:
    """Per-user package installation and runtime policy manager.

    A capability's package files and working directory are private to a stable
    host user ID. User secrets are encrypted at rest and indexed by user,
    capability, and environment name. Runtime execution defaults to the local
    MVP subprocess executor; production hosts can inject a stricter executor.
    """

    def __init__(
        self,
        root_dir: str | os.PathLike[str],
        *,
        secret_protector: SecretProtector | None = None,
        executor: SandboxExecutor | None = None,
        archive_limits: ArchiveLimits = ArchiveLimits(),
    ):
        root = Path(root_dir).absolute()
        root.mkdir(parents=True, exist_ok=True)
        root_stat = root.lstat()
        if stat.S_ISLNK(root_stat.st_mode) or bool(getattr(root_stat, "st_file_attributes", 0) & 0x400):
            raise RuntimePolicyError("runtime root cannot be a symlink or reparse point")
        self.root_dir = root.resolve()
        if os.name != "nt":
            os.chmod(self.root_dir, 0o700)
        self.users_dir = self.root_dir / "users"
        self.staging_dir = self.root_dir / "staging"
        self._ensure_directory(self.users_dir)
        self._ensure_directory(self.staging_dir)
        self.database_path = self.root_dir / "runtime.sqlite3"
        if secret_protector is None and os.name == "nt":
            secret_protector = WindowsDPAPIProtector()
        self.secret_protector = secret_protector
        if executor is None:
            # Import here to avoid a module cycle while keeping the protocol
            # injectable for stronger host-provided sandboxes.
            from .subprocess_executor import SubprocessSandboxExecutor

            executor = SubprocessSandboxExecutor()
        self.executor = executor
        self.archive_limits = archive_limits
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=30, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 30000")
        return connection

    def _initialize(self) -> None:
        connection = self._connect()
        try:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS installations (
                    user_key TEXT NOT NULL,
                    capability_id TEXT NOT NULL,
                    current_version TEXT NOT NULL,
                    manifest_json TEXT NOT NULL,
                    requested_json TEXT NOT NULL,
                    granted_json TEXT NOT NULL,
                    installed_at INTEGER NOT NULL,
                    PRIMARY KEY(user_key, capability_id)
                );
                CREATE TABLE IF NOT EXISTS user_secrets (
                    user_key TEXT NOT NULL,
                    capability_id TEXT NOT NULL,
                    env_name TEXT NOT NULL,
                    ciphertext BLOB NOT NULL,
                    updated_at INTEGER NOT NULL,
                    PRIMARY KEY(user_key, capability_id, env_name)
                );
                """
            )
        finally:
            connection.close()
        if os.name != "nt" and self.database_path.exists():
            os.chmod(self.database_path, 0o600)

    def _user_root(self, key: str) -> Path:
        path = self.users_dir / key
        self._ensure_directory(path)
        return path

    def _ensure_directory(self, path: Path) -> None:
        try:
            path.relative_to(self.root_dir)
        except ValueError as exc:
            raise RuntimePolicyError("runtime path escaped its root") from exc
        current = self.root_dir
        relative = path.relative_to(self.root_dir)
        for part in relative.parts:
            current = current / part
            try:
                entry_stat = current.lstat()
            except FileNotFoundError:
                try:
                    current.mkdir()
                except FileExistsError:
                    pass
                entry_stat = current.lstat()
            if not stat.S_ISDIR(entry_stat.st_mode) or stat.S_ISLNK(entry_stat.st_mode) or bool(getattr(entry_stat, "st_file_attributes", 0) & 0x400):
                raise RuntimePolicyError(f"runtime path contains a symlink or non-directory: {current}")
            if os.name != "nt":
                os.chmod(current, 0o700)

    def _assert_directory(self, path: Path) -> None:
        try:
            relative = path.relative_to(self.root_dir)
        except ValueError as exc:
            raise RuntimePolicyError("runtime path escaped its root") from exc
        current = self.root_dir
        for part in relative.parts:
            current = current / part
            try:
                entry_stat = current.lstat()
            except OSError as exc:
                raise RuntimePolicyError(f"runtime directory is missing: {current}") from exc
            if not stat.S_ISDIR(entry_stat.st_mode) or stat.S_ISLNK(entry_stat.st_mode) or bool(getattr(entry_stat, "st_file_attributes", 0) & 0x400):
                raise RuntimePolicyError(f"runtime path contains a symlink or non-directory: {current}")

    def _installation_path(self, key: str, capability_id: str, version: str) -> Path:
        if not _CAPABILITY_ID_RE.fullmatch(capability_id) or not _VERSION_RE.fullmatch(version):
            raise RuntimePolicyError("capability ID or version is invalid")
        return self._user_root(key) / "capabilities" / capability_id / "versions" / version

    def _get_state(self, key: str, capability_id: str) -> sqlite3.Row | None:
        connection = self._connect()
        try:
            return connection.execute(
                "SELECT current_version, manifest_json, requested_json, granted_json, installed_at FROM installations WHERE user_key = ? AND capability_id = ?",
                (key, capability_id),
            ).fetchone()
        finally:
            connection.close()

    def list_installed(self, user_id: str) -> list[dict[str, Any]]:
        """List a user's installed capabilities without reading any secrets."""
        key = _user_key(user_id)
        connection = self._connect()
        try:
            rows = connection.execute(
                "SELECT capability_id, current_version, manifest_json, requested_json, granted_json, installed_at FROM installations WHERE user_key = ? ORDER BY capability_id",
                (key,),
            ).fetchall()
        finally:
            connection.close()
        results: list[dict[str, Any]] = []
        for row in rows:
            manifest = json.loads(row["manifest_json"])
            results.append(
                {
                    "id": row["capability_id"],
                    "version": row["current_version"],
                    "name": manifest["name"],
                    "description": manifest["description"],
                    "license": manifest["license"],
                    "requested_permissions": json.loads(row["requested_json"]),
                    "granted_permissions": json.loads(row["granted_json"]),
                    "installed_at": int(row["installed_at"]),
                    "manifest": manifest,
                }
            )
        return results

    def inspect_installed(self, user_id: str, capability_id: str) -> dict[str, Any]:
        for item in self.list_installed(user_id):
            if item["id"] == capability_id:
                return item
        raise RuntimePolicyError("capability is not installed for this user")

    def uninstall(self, user_id: str, capability_id: str) -> dict[str, Any]:
        """Remove one user's installed capability, secrets, work, and venv."""
        key = _user_key(user_id)
        state = self._get_state(key, capability_id)
        if state is None:
            raise RuntimePolicyError("capability is not installed for this user")
        user_root = self._user_root(key)
        paths = [
            user_root / "capabilities" / capability_id,
            user_root / "work" / capability_id,
            user_root / "environments" / capability_id,
        ]
        for path in paths:
            try:
                path.relative_to(user_root)
            except ValueError as exc:
                raise RuntimePolicyError("uninstall path escaped the user's runtime directory") from exc
            if path.exists():
                entry_stat = path.lstat()
                if stat.S_ISLNK(entry_stat.st_mode) or bool(getattr(entry_stat, "st_file_attributes", 0) & 0x400):
                    raise RuntimePolicyError("uninstall path cannot be a symlink or reparse point")
                shutil.rmtree(path)
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "DELETE FROM installations WHERE user_key = ? AND capability_id = ?",
                (key, capability_id),
            )
            connection.execute(
                "DELETE FROM user_secrets WHERE user_key = ? AND capability_id = ?",
                (key, capability_id),
            )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()
        return {"capability_id": capability_id, "uninstalled": True}

    def install_archive(
        self,
        user_id: str,
        archive_path: str | os.PathLike[str],
        *,
        approved_permissions: list[str] | tuple[str, ...] = (),
        acknowledge_escalation: bool = False,
    ) -> dict[str, Any]:
        key = _user_key(user_id)
        if not isinstance(acknowledge_escalation, bool):
            raise RuntimePolicyError("acknowledge_escalation must be a boolean")
        if not isinstance(approved_permissions, (list, tuple)):
            raise RuntimePolicyError("approved_permissions must be a list of permission scopes")
        with tempfile.TemporaryDirectory(prefix="install-", dir=self.staging_dir) as temporary_directory:
            staged_package = Path(temporary_directory) / "package"
            try:
                extract_package(archive_path, staged_package, limits=self.archive_limits)
                manifest = json.loads((staged_package / "capability.json").read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError, PackageError, RecursionError) as exc:
                raise RuntimePolicyError(f"capability package could not be verified: {exc}") from exc
            capability_id = manifest["id"]
            version = manifest["version"]
            requested = requested_permissions(manifest)
            if any(_split_scope(value)[1] and _split_scope(value)[0] == "environment.read" and _reserved_environment_name(_split_scope(value)[1]) for value in requested):
                raise RuntimePolicyError("package requests a reserved runtime environment variable")

            previous = self._get_state(key, capability_id)
            old_requested = json.loads(previous["requested_json"]) if previous else []
            old_granted = json.loads(previous["granted_json"]) if previous else []
            escalations = permission_escalations(old_requested, requested)
            if previous and previous["current_version"] == version:
                raise RuntimePolicyError(f"version {version} is already installed for this user")
            if previous and escalations and not acknowledge_escalation:
                raise PermissionEscalation(capability_id, previous["current_version"], version, escalations)

            approvals = list(approved_permissions)
            if any(not isinstance(grant, str) for grant in approvals):
                raise RuntimePolicyError("approved permission scopes must be strings")
            if len(set(approvals)) != len(approvals):
                raise RuntimePolicyError("approved permission scopes must not contain duplicates")
            for grant in approvals:
                _split_scope(grant)
                if not any(scope_covers(request, grant) for request in requested):
                    raise RuntimePolicyError(f"approved scope is broader than the package request: {grant}")
            granted = sorted(set(old_granted).union(approvals))

            final_path = self._installation_path(key, capability_id, version)
            if final_path.exists() or final_path.is_symlink():
                raise RuntimePolicyError(f"immutable install path already exists: {capability_id}@{version}")
            self._ensure_directory(final_path.parent)
            os.rename(staged_package, final_path)

        installed_at = _now()
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            latest = connection.execute(
                "SELECT current_version, requested_json, granted_json FROM installations WHERE user_key = ? AND capability_id = ?",
                (key, capability_id),
            ).fetchone()
            if (previous is None and latest is not None) or (
                previous is not None
                and (
                    latest is None
                    or latest["current_version"] != previous["current_version"]
                    or latest["requested_json"] != previous["requested_json"]
                    or latest["granted_json"] != previous["granted_json"]
                )
            ):
                raise RuntimePolicyError("installation changed while the upgrade was being prepared; retry")
            connection.execute(
                "INSERT INTO installations(user_key, capability_id, current_version, manifest_json, requested_json, granted_json, installed_at) VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(user_key, capability_id) DO UPDATE SET current_version = excluded.current_version, manifest_json = excluded.manifest_json, requested_json = excluded.requested_json, granted_json = excluded.granted_json, installed_at = excluded.installed_at",
                (key, capability_id, version, json.dumps(manifest, ensure_ascii=True, sort_keys=True), json.dumps(requested), json.dumps(granted), installed_at),
            )
            effective = _effective_permissions(requested, granted)
            allowed_env = {
                _split_scope(permission)[1]
                for permission in effective
                if _split_scope(permission)[0] == "environment.read"
            }
            self._remove_unavailable_secrets(connection, key, capability_id, allowed_env)
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()
        return {
            "capability_id": capability_id,
            "version": version,
            "installed_at": installed_at,
            "permission_escalations": escalations,
            "granted_permissions": granted,
            "effective_permissions": list(_effective_permissions(requested, granted)),
            "ungranted_permissions": [item for item in requested if not any(scope_covers(grant, item) for grant in granted)],
            "installation_path": str(final_path),
        }

    def set_permission_grants(self, user_id: str, capability_id: str, permissions: list[str] | tuple[str, ...]) -> dict[str, Any]:
        key = _user_key(user_id)
        grants = list(permissions)
        if any(not isinstance(grant, str) for grant in grants):
            raise RuntimePolicyError("permission scopes must be strings")
        if len(set(grants)) != len(grants):
            raise RuntimePolicyError("permission scopes must not contain duplicates")
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            state = connection.execute(
                "SELECT requested_json FROM installations WHERE user_key = ? AND capability_id = ?",
                (key, capability_id),
            ).fetchone()
            if state is None:
                raise RuntimePolicyError("capability is not installed for this user")
            requested = json.loads(state["requested_json"])
            for grant in grants:
                _split_scope(grant)
                if not any(scope_covers(request, grant) for request in requested):
                    raise RuntimePolicyError(f"approved scope is broader than the package request: {grant}")
            connection.execute(
                "UPDATE installations SET granted_json = ? WHERE user_key = ? AND capability_id = ?",
                (json.dumps(sorted(grants)), key, capability_id),
            )
            effective = _effective_permissions(requested, grants)
            allowed_env = {
                _split_scope(permission)[1]
                for permission in effective
                if _split_scope(permission)[0] == "environment.read"
            }
            self._remove_unavailable_secrets(connection, key, capability_id, allowed_env)
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()
        return {
            "capability_id": capability_id,
            "granted_permissions": sorted(grants),
            "effective_permissions": list(_effective_permissions(requested, grants)),
        }

    def can_access(self, user_id: str, capability_id: str, operation_scope: str) -> bool:
        key = _user_key(user_id)
        operation_kind, operation_target = _split_scope(operation_scope)
        if operation_kind in {"filesystem.read", "filesystem.write"} and operation_target.endswith("/**"):
            return False
        state = self._get_state(key, capability_id)
        if state is None:
            return False
        return self._state_allows(state, operation_scope)

    @staticmethod
    def _state_allows(state: sqlite3.Row, operation_scope: str) -> bool:
        requested = json.loads(state["requested_json"])
        granted = json.loads(state["granted_json"])
        return any(scope_covers(request, operation_scope) for request in requested) and any(
            scope_covers(permission, operation_scope) for permission in granted
        )

    def set_secret(self, user_id: str, capability_id: str, env_name: str, value: str) -> None:
        self._store_secret(user_id, capability_id, env_name, value, require_grant=True)

    def _store_secret(
        self,
        user_id: str,
        capability_id: str,
        env_name: str,
        value: str,
        *,
        require_grant: bool,
        user_key: str | None = None,
    ) -> None:
        if self.secret_protector is None:
            raise RuntimePolicyError("a host secret protector is required to store user secrets")
        if not isinstance(env_name, str) or not _ENV_RE.fullmatch(env_name) or _reserved_environment_name(env_name):
            raise RuntimePolicyError("environment name is invalid or reserved by the runtime")
        if not isinstance(value, str) or not value or len(value) > 32767 or "\x00" in value:
            raise RuntimePolicyError("secret must be a nonempty string of at most 32767 characters without NUL")
        try:
            plaintext = value.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise RuntimePolicyError("secret contains invalid Unicode") from exc
        key = user_key or _user_key(user_id)
        secret_scope = _scope("environment.read", env_name)
        entropy = self._secret_entropy(key, capability_id, env_name)
        try:
            ciphertext = self.secret_protector.protect(plaintext, entropy)
        except Exception as exc:
            raise RuntimePolicyError("host secret protector failed to encrypt the secret") from exc
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            if require_grant:
                state = connection.execute(
                    "SELECT requested_json, granted_json FROM installations WHERE user_key = ? AND capability_id = ?",
                    (key, capability_id),
                ).fetchone()
                if state is None or not self._state_allows(state, secret_scope):
                    raise RuntimePolicyError("user must grant this capability access to the environment variable before storing a secret")
            connection.execute(
                "INSERT INTO user_secrets(user_key, capability_id, env_name, ciphertext, updated_at) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(user_key, capability_id, env_name) DO UPDATE SET ciphertext = excluded.ciphertext, updated_at = excluded.updated_at",
                (key, capability_id, env_name, ciphertext, _now()),
            )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def set_user_environment(self, user_id: str, env_name: str, value: str) -> None:
        """Store an encrypted per-user value, exposed only to explicitly granted capabilities."""
        self._store_secret(user_id, "*", env_name, value, require_grant=False)

    def set_local_default_secret(self, capability_id: str, env_name: str, value: str) -> None:
        """Store an encrypted host-local fallback for one capability and environment key."""
        self._store_secret("", capability_id, env_name, value, require_grant=False, user_key=_LOCAL_DEFAULT_KEY)

    def list_local_default_secrets(self, capability_id: str) -> list[str]:
        key = _LOCAL_DEFAULT_KEY
        connection = self._connect()
        try:
            rows = connection.execute(
                "SELECT env_name FROM user_secrets WHERE user_key = ? AND capability_id = ? ORDER BY env_name",
                (key, capability_id),
            ).fetchall()
        finally:
            connection.close()
        return [row["env_name"] for row in rows]

    def delete_local_default_secret(self, capability_id: str, env_name: str) -> None:
        key = _LOCAL_DEFAULT_KEY
        connection = self._connect()
        try:
            connection.execute(
                "DELETE FROM user_secrets WHERE user_key = ? AND capability_id = ? AND env_name = ?",
                (key, capability_id, env_name),
            )
        finally:
            connection.close()

    def list_user_environment(self, user_id: str) -> list[str]:
        key = _user_key(user_id)
        connection = self._connect()
        try:
            rows = connection.execute(
                "SELECT env_name FROM user_secrets WHERE user_key = ? AND capability_id = '*' ORDER BY env_name",
                (key,),
            ).fetchall()
        finally:
            connection.close()
        return [row["env_name"] for row in rows]

    def delete_user_environment(self, user_id: str, env_name: str) -> None:
        key = _user_key(user_id)
        connection = self._connect()
        try:
            connection.execute(
                "DELETE FROM user_secrets WHERE user_key = ? AND capability_id = '*' AND env_name = ?",
                (key, env_name),
            )
        finally:
            connection.close()

    def delete_secret(self, user_id: str, capability_id: str, env_name: str) -> None:
        key = _user_key(user_id)
        connection = self._connect()
        try:
            connection.execute(
                "DELETE FROM user_secrets WHERE user_key = ? AND capability_id = ? AND env_name = ?",
                (key, capability_id, env_name),
            )
        finally:
            connection.close()

    @staticmethod
    def _remove_unavailable_secrets(
        connection: sqlite3.Connection,
        user_key: str,
        capability_id: str,
        allowed_names: set[str],
    ) -> None:
        rows = connection.execute(
            "SELECT env_name FROM user_secrets WHERE user_key = ? AND capability_id = ?",
            (user_key, capability_id),
        ).fetchall()
        for row in rows:
            if row["env_name"] not in allowed_names:
                connection.execute(
                    "DELETE FROM user_secrets WHERE user_key = ? AND capability_id = ? AND env_name = ?",
                    (user_key, capability_id, row["env_name"]),
                )

    @staticmethod
    def _secret_entropy(user_key: str, capability_id: str, env_name: str) -> bytes:
        return json.dumps(["capability-secret-v1", user_key, capability_id, env_name], separators=(",", ":")).encode("ascii")

    def _read_secrets(self, user_key: str, capability_id: str, allowed_names: set[str]) -> dict[str, str]:
        if not allowed_names:
            return {}
        connection = self._connect()
        try:
            rows = connection.execute(
                "SELECT capability_id, env_name, ciphertext FROM user_secrets WHERE user_key = ? AND capability_id IN (?, '*')",
                (user_key, capability_id),
            ).fetchall()
        finally:
            connection.close()
        rows = [row for row in rows if row["env_name"] in allowed_names]
        if not rows:
            return {}
        if self.secret_protector is None:
            raise RuntimePolicyError("a host secret protector is required to read user secrets")
        result: dict[str, str] = {}
        for row in rows:
            name = row["env_name"]
            stored_for = row["capability_id"]
            try:
                value = self.secret_protector.unprotect(
                    bytes(row["ciphertext"]), self._secret_entropy(user_key, stored_for, name)
                ).decode("utf-8")
            except Exception as exc:
                raise RuntimePolicyError(f"stored secret for {name} could not be decrypted") from exc
            if "\x00" in value:
                raise RuntimePolicyError(f"stored secret for {name} is invalid")
            if stored_for != "*" or name not in result:
                result[name] = value
        return result

    def prepare_execution(
        self,
        user_id: str,
        capability_id: str,
        tool_name: str,
        *,
        validate_secrets: bool = True,
    ) -> ExecutionPlan:
        key = _user_key(user_id)
        state = self._get_state(key, capability_id)
        if state is None:
            raise RuntimePolicyError("capability is not installed for this user")
        version = state["current_version"]
        package_root = self._installation_path(key, capability_id, version)
        try:
            self._assert_directory(package_root)
        except RuntimePolicyError as exc:
            raise RuntimePolicyError("installed capability package is missing or unsafe") from exc
        if not package_root.is_dir():
            raise RuntimePolicyError("installed capability package is missing or unsafe")
        manifest = json.loads(state["manifest_json"])
        tool = next((item for item in manifest["tools"] if item["name"] == tool_name), None)
        if tool is None:
            raise RuntimePolicyError(f"tool {tool_name!r} is not declared by the installed capability")
        implementation = tool["implementation"]
        module_path = implementation.rsplit(":", 1)[0]
        if not self._safe_installed_source(package_root, module_path):
            raise RuntimePolicyError("tool implementation file is missing or unsafe")

        requested = json.loads(state["requested_json"])
        granted = json.loads(state["granted_json"])
        effective = _effective_permissions(requested, granted)
        allowed_env = {
            _split_scope(permission)[1]
            for permission in effective
            if _split_scope(permission)[0] == "environment.read"
        }
        defaults = manifest.get("environment_defaults", {})
        user_secrets = self._read_secrets(key, capability_id, allowed_env)
        local_default_secrets = self._read_secrets(_LOCAL_DEFAULT_KEY, capability_id, allowed_env)
        secret_specs = secret_requirements(manifest)
        resolved_private: dict[str, str] = {}
        missing_secrets: list[dict[str, Any]] = []
        environment: dict[str, str] = {}
        if os.name == "nt":
            # Windows networking needs the OS directory in the child environment.
            # Obtain it from Windows without copying the host environment.
            buffer = ctypes.create_unicode_buffer(32768)
            length = ctypes.windll.kernel32.GetWindowsDirectoryW(buffer, len(buffer))
            if not length or length >= len(buffer):
                raise RuntimePolicyError("could not resolve the Windows system directory")
            environment["SystemRoot"] = buffer.value
        for name in sorted(allowed_env):
            if _reserved_environment_name(name):
                raise RuntimePolicyError(f"reserved environment variable {name} cannot enter capability execution")
            spec = secret_specs.get(
                name,
                {"key_name": name, "required": False, "scope": "user", "allow_default": False, "description": ""},
            )
            if name in user_secrets:
                environment[name] = user_secrets[name]
                resolved_private[name] = user_secrets[name]
            elif spec.get("scope") == "system" and spec.get("allow_default") is True:
                if name in local_default_secrets:
                    environment[name] = local_default_secrets[name]
                    resolved_private[name] = local_default_secrets[name]
                elif name in defaults:
                    default_value = _default_to_environment_string(defaults[name])
                    if default_value is not None:
                        if "\x00" in default_value:
                            raise RuntimePolicyError(f"default environment value for {name} contains NUL")
                        environment[name] = default_value
            if validate_secrets and spec.get("required") and name not in environment:
                missing_secrets.append(dict(spec))

        if validate_secrets:
            for spec in secret_specs.values():
                key_name = spec["key_name"]
                if spec.get("required") and key_name not in environment and not any(
                    item["key_name"] == key_name for item in missing_secrets
                ):
                    missing_secrets.append(dict(spec))
            if missing_secrets:
                raise MissingSecretsError(capability_id, missing_secrets, user_id=user_id)

        workdir = self._user_root(key) / "work" / capability_id
        self._ensure_directory(workdir)
        environment_directory = self._user_root(key) / "environments" / capability_id / version
        self._ensure_directory(environment_directory)
        return ExecutionPlan(
            user_key=key,
            capability_id=capability_id,
            version=version,
            tool_name=tool_name,
            implementation=implementation,
            package_root=package_root,
            working_directory=workdir,
            environment_directory=environment_directory,
            input_schema=tool["input_schema"],
            python_requirement=manifest["runtime"]["python"],
            dependencies=tuple(manifest["runtime"]["dependencies"]),
            environment=MappingProxyType(environment),
            effective_permissions=effective,
            private_environment=MappingProxyType(resolved_private),
        )

    def execute_tool(self, user_id: str, capability_id: str, tool_name: str, tool_input: Any) -> Any:
        if self.executor is None:
            raise SandboxUnavailable("no sandbox executor is configured")
        plan = self.prepare_execution(user_id, capability_id, tool_name)
        structured_input = validate_tool_input(plan.input_schema, tool_input)
        try:
            result = self.executor.execute(plan, structured_input)
        except Exception as exc:
            # A tool may print an environment value and then fail. Redact
            # captured diagnostics before they can reach API, CLI, or MCP callers.
            private_values = plan.private_environment.values()
            for attribute in ("message", "stdout", "stderr"):
                value = getattr(exc, attribute, None)
                if isinstance(value, str):
                    try:
                        setattr(exc, attribute, _redact_private_values(value, private_values))
                    except (AttributeError, TypeError):
                        pass
            try:
                exc.args = (_redact_private_values(str(exc), private_values),)
            except (AttributeError, TypeError):
                pass
            raise
        return _redact_private_values(normalize_tool_output(result), plan.private_environment.values())

    @staticmethod
    def _safe_installed_source(package_root: Path, relative_path: str) -> bool:
        if not relative_path.endswith(".py") or not _safe_permission_path(relative_path):
            return False
        current = package_root
        for part in relative_path.split("/"):
            current = current / part
            try:
                entry_stat = current.lstat()
            except OSError:
                return False
            if stat.S_ISLNK(entry_stat.st_mode) or bool(getattr(entry_stat, "st_file_attributes", 0) & 0x400):
                return False
        return stat.S_ISREG(entry_stat.st_mode)
