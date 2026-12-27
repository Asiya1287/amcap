"""Reference tools for the framework-independent capability package format."""

from .archive import ArchiveLimits, extract_package, pack_package
from .registry import Registry, RegistryError
from .runtime import (
    CapabilityRuntime,
    ExecutionPlan,
    PermissionEscalation,
    RuntimePolicyError,
    SandboxExecutor,
    SandboxUnavailable,
    SecretProtector,
    WindowsDPAPIProtector,
    permission_escalations,
    requested_permissions,
    scope_covers,
)
from .validator import ValidationIssue, validate_package

__all__ = [
    "ArchiveLimits",
    "Registry",
    "RegistryError",
    "CapabilityRuntime",
    "ExecutionPlan",
    "PermissionEscalation",
    "RuntimePolicyError",
    "SandboxExecutor",
    "SandboxUnavailable",
    "SecretProtector",
    "WindowsDPAPIProtector",
    "ValidationIssue",
    "extract_package",
    "pack_package",
    "validate_package",
    "permission_escalations",
    "requested_permissions",
    "scope_covers",
]
