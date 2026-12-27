"""Small stdio MCP server exposing a local CapabilityManager."""

from __future__ import annotations

import json
import sys
from typing import Any

from .manager import CapabilityManager


_TOOLS = [
    {
        "name": "capability_discover",
        "description": "Search capabilities available in the configured manager mode.",
        "inputSchema": {
            "type": "object",
            "properties": {"query": {"type": "string"}, "limit": {"type": "integer", "minimum": 1, "maximum": 100}},
            "additionalProperties": False,
        },
    },
    {
        "name": "capability_inspect",
        "description": "Inspect an installed capability and, in Auto Mode, registry metadata.",
        "inputSchema": {
            "type": "object",
            "properties": {"capability_id": {"type": "string"}},
            "required": ["capability_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "capability_install",
        "description": "Install a verified local archive or an active registry version in Auto Mode.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "capability_id": {"type": "string"},
                "archive_path": {"type": "string"},
                "version": {"type": "string"},
            },
            "required": ["capability_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "capability_run",
        "description": "Run an installed tool, or in Auto Mode install the latest active registry version first.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "capability_id": {"type": "string"},
                "tool_name": {"type": "string"},
                "tool_input": {"type": "object"},
            },
            "required": ["capability_id", "tool_name", "tool_input"],
            "additionalProperties": False,
        },
    },
    {
        "name": "capability_run_best",
        "description": "Discover the top matching capability and run its tool, installing on demand in Auto Mode.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "tool_name": {"type": "string"},
                "tool_input": {"type": "object"},
            },
            "required": ["query", "tool_name", "tool_input"],
            "additionalProperties": False,
        },
    },
]


class LocalMCPServer:
    def __init__(self, manager: CapabilityManager):
        self.manager = manager

    def handle(self, message: dict[str, Any]) -> dict[str, Any] | None:
        method = message.get("method")
        request_id = message.get("id")
        if not isinstance(method, str):
            return self._error(request_id, -32600, "Invalid Request")
        if method.startswith("notifications/"):
            return None
        if method == "initialize":
            params = message.get("params")
            if not isinstance(params, dict):
                params = {}
            return self._result(request_id, {
                "protocolVersion": params.get("protocolVersion", "2024-11-05"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "capability-system-local", "version": "0.1.0"},
            })
        if method == "ping":
            return self._result(request_id, {})
        if method == "tools/list":
            return self._result(request_id, {"tools": _TOOLS})
        if method != "tools/call":
            return self._error(request_id, -32601, "Method not found")
        params = message.get("params")
        if not isinstance(params, dict) or not isinstance(params.get("name"), str):
            return self._error(request_id, -32602, "Invalid params")
        arguments = params.get("arguments", {})
        if not isinstance(arguments, dict):
            return self._error(request_id, -32602, "Tool arguments must be an object")
        try:
            name = params["name"]
            if name == "capability_discover":
                result = self.manager.discover(arguments.get("query", ""), limit=arguments.get("limit", 25))
            elif name == "capability_inspect":
                result = self.manager.inspect(arguments["capability_id"])
            elif name == "capability_install":
                result = self.manager.install(
                    arguments["capability_id"],
                    archive_path=arguments.get("archive_path"),
                    version=arguments.get("version"),
                )
            elif name == "capability_run":
                result = self.manager.run(
                    arguments["capability_id"], arguments["tool_name"], arguments["tool_input"]
                )
            elif name == "capability_run_best":
                result = self.manager.run_best(
                    arguments["query"], arguments["tool_name"], arguments["tool_input"]
                )
            else:
                return self._error(request_id, -32602, "Unknown tool")
            encoded = json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            return self._result(request_id, {"content": [{"type": "text", "text": encoded}], "isError": False})
        except Exception as exc:
            return self._result(request_id, {
                "content": [{"type": "text", "text": str(exc)}],
                "isError": True,
            })

    @staticmethod
    def _result(request_id: Any, result: Any) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    @staticmethod
    def _error(request_id: Any, code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}

    def serve(self, stdin: Any = None, stdout: Any = None) -> None:
        source = stdin or sys.stdin
        target = stdout or sys.stdout
        for line in source:
            try:
                request = json.loads(line)
                response = self.handle(request) if isinstance(request, dict) else self._error(None, -32600, "Invalid Request")
            except (UnicodeError, json.JSONDecodeError, ValueError):
                response = self._error(None, -32700, "Parse error")
            if response is not None:
                target.write(json.dumps(response, ensure_ascii=True, separators=(",", ":")) + "\n")
                target.flush()

