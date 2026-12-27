"""Optional LangChain tool adapter for CapabilityManager.

Install the optional integration with ``pip install capability-system-reference[langchain]``.
The returned StructuredTools can be passed directly to LangChain agents or
LangGraph's tool-enabled agent builders.
"""

from __future__ import annotations

from typing import Any

from .manager import CapabilityManager


def as_langchain_tools(manager: CapabilityManager) -> list[Any]:
    """Build LangChain ``StructuredTool`` objects backed by *manager*."""
    try:
        from langchain_core.tools import StructuredTool
    except ImportError as exc:
        raise ImportError(
            "LangChain integration requires the optional dependency; install capability-system-reference[langchain]"
        ) from exc

    def discover_capabilities(query: str = "", limit: int = 25) -> dict[str, Any]:
        """Discover capabilities available in the manager's current mode."""
        return manager.discover(query, limit=limit)

    def inspect_capability(capability_id: str) -> dict[str, Any]:
        """Inspect a local capability and optional Auto Mode registry metadata."""
        return manager.inspect(capability_id)

    def install_capability(
        capability_id: str, archive_path: str | None = None, version: str | None = None
    ) -> dict[str, Any]:
        """Install a verified local archive or active registry version."""
        return manager.install(capability_id, archive_path=archive_path, version=version)

    def run_capability(
        capability_id: str, tool_name: str, tool_input: dict[str, Any]
    ) -> Any:
        """Run a local tool, installing it on demand in Auto Mode."""
        return manager.run(capability_id, tool_name, tool_input)

    def run_best_capability(query: str, tool_name: str, tool_input: dict[str, Any]) -> Any:
        """Discover the best query match and run its structured tool."""
        return manager.run_best(query, tool_name, tool_input)

    definitions = [
        (discover_capabilities, "capability_discover", "Find local or registry capabilities."),
        (inspect_capability, "capability_inspect", "Inspect capability metadata and declared tools."),
        (install_capability, "capability_install", "Install a verified capability package."),
        (run_capability, "capability_run", "Run a capability tool using structured JSON input."),
        (run_best_capability, "capability_run_best", "Find the best matching capability and run its tool."),
    ]
    return [
        StructuredTool.from_function(func=func, name=name, description=description)
        for func, name, description in definitions
    ]


class CapabilityToolkit:
    """Small optional-dependency wrapper for LangChain and LangGraph hosts."""

    def __init__(self, manager: CapabilityManager):
        self.manager = manager

    def get_tools(self) -> list[Any]:
        return as_langchain_tools(self.manager)

