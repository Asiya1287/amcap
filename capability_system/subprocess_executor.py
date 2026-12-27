"""Process-isolated local tool executor for MVP and development hosts."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .runtime import ExecutionPlan
from .structured import normalize_tool_output


@dataclass
class ToolExecutionError(RuntimeError):
    message: str
    return_code: int | None = None
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False

    def __str__(self) -> str:
        return self.message


class SubprocessSandboxExecutor:
    """Run a tool in a fresh Python process with a fully replaced environment.

    A per-capability venv at ``plan.environment_directory`` is preferred. If
    that environment has not been provisioned, ``python_executable`` (or the
    current interpreter) is used for local development. A stricter executor can
    replace this class through the ``SandboxExecutor`` protocol.
    """

    def __init__(self, *, timeout_seconds: float = 30.0, python_executable: str | os.PathLike[str] | None = None):
        if timeout_seconds <= 0 or timeout_seconds > 3600:
            raise ValueError("timeout_seconds must be greater than 0 and at most 3600")
        self.timeout_seconds = timeout_seconds
        self.python_executable = Path(python_executable).absolute() if python_executable else Path(sys.executable).absolute()
        self.worker_path = Path(__file__).with_name("_tool_worker.py").resolve()

    @staticmethod
    def _venv_python(environment_directory: Path) -> Path:
        if os.name == "nt":
            return environment_directory / "Scripts" / "python.exe"
        return environment_directory / "bin" / "python"

    def _interpreter(self, plan: ExecutionPlan) -> Path:
        installed = self._venv_python(plan.environment_directory)
        return installed if installed.is_file() else self.python_executable

    def execute(self, plan: ExecutionPlan, tool_input: Any) -> Any:
        try:
            structured_input = json.loads(
                json.dumps(tool_input, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
            )
            request = json.dumps(
                {
                    "package_root": str(plan.package_root),
                    "implementation": plan.implementation,
                    "input": structured_input,
                },
                ensure_ascii=True,
                allow_nan=False,
                separators=(",", ":"),
            )
        except (TypeError, ValueError, RecursionError) as exc:
            raise ToolExecutionError(f"tool input could not be encoded as JSON: {exc}") from exc

        command = [str(self._interpreter(plan)), "-I", str(self.worker_path)]
        try:
            completed = subprocess.run(
                command,
                input=request,
                text=True,
                encoding="utf-8",
                errors="replace",
                cwd=plan.working_directory,
                env=dict(plan.environment),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=self.timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise ToolExecutionError(
                f"capability tool exceeded {self.timeout_seconds:g} second timeout",
                stdout=self._decode_output(exc.stdout),
                stderr=self._decode_output(exc.stderr),
                timed_out=True,
            ) from exc
        except OSError as exc:
            raise ToolExecutionError(f"could not start capability interpreter: {exc}") from exc

        stdout = completed.stdout or ""
        stderr = completed.stderr or ""
        if completed.returncode != 0:
            raise ToolExecutionError(
                f"capability tool failed with exit code {completed.returncode}",
                return_code=completed.returncode,
                stdout=stdout[:8192],
                stderr=stderr[:8192],
            )
        try:
            if len(stdout.encode("utf-8")) > 16 * 1024 * 1024:
                raise ValueError("tool output exceeds 16 MiB")
            return normalize_tool_output(json.loads(stdout))
        except (ValueError, RecursionError) as exc:
            raise ToolExecutionError(
                f"capability tool returned invalid structured output: {exc}",
                return_code=completed.returncode,
                stdout=stdout[:8192],
                stderr=stderr[:8192],
            ) from exc

    @staticmethod
    def _decode_output(value: str | bytes | None) -> str:
        if value is None:
            return ""
        if isinstance(value, bytes):
            return value.decode("utf-8", errors="replace")[:8192]
        return value[:8192]
