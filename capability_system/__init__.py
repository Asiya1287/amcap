"""Reference tools for the framework-independent capability package format."""

from .archive import ArchiveLimits, extract_package, pack_package
from .discovery import CapabilityDiscovery, DiscoveryError
from .registry import Registry, RegistryError
from .runtime import (
    CapabilityRuntime,
    ExecutionPlan,
    MissingSecretsError,
    PermissionEscalation,
    RuntimePolicyError,
    SandboxExecutor,
    SandboxUnavailable,
    SecretProtector,
    WindowsDPAPIProtector,
    permission_escalations,
    requested_permissions,
    scope_covers,
    secret_requirements,
)
from .validator import ValidationIssue, validate_package
from .structured import StructuredValueError, normalize_tool_output, validate_tool_input
from .subprocess_executor import SubprocessSandboxExecutor, ToolExecutionError
from .manager import CapabilityManager, CapabilityManagerError
from .mcp_server import LocalMCPServer
from .langchain import CapabilityToolkit, as_langchain_tools

__all__ = [
    "ArchiveLimits",
    "Registry",
    "RegistryError",
    "CapabilityRuntime",
    "CapabilityDiscovery",
    "DiscoveryError",
    "ExecutionPlan",
    "MissingSecretsError",
    "PermissionEscalation",
    "RuntimePolicyError",
    "SandboxExecutor",
    "SandboxUnavailable",
    "SubprocessSandboxExecutor",
    "ToolExecutionError",
    "CapabilityManager",
    "CapabilityManagerError",
    "LocalMCPServer",
    "CapabilityToolkit",
    "as_langchain_tools",
    "SecretProtector",
    "WindowsDPAPIProtector",
    "StructuredValueError",
    "normalize_tool_output",
    "validate_tool_input",
    "ValidationIssue",
    "extract_package",
    "pack_package",
    "validate_package",
    "permission_escalations",
    "requested_permissions",
    "scope_covers",
    "secret_requirements",
]
