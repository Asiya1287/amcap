"""Private JSON-over-stdio worker used by SubprocessSandboxExecutor."""

from __future__ import annotations

import importlib.util
import json
import sys
import traceback
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any


def main() -> int:
    protocol_stdout = sys.stdout
    try:
        request = json.load(sys.stdin)
        if not isinstance(request, dict):
            raise ValueError("worker request must be an object")
        package_root = Path(request["package_root"]).resolve(strict=True)
        implementation = request["implementation"]
        if not isinstance(implementation, str) or implementation.count(":") != 1:
            raise ValueError("implementation must be file.py:function")
        module_path, function_name = implementation.rsplit(":", 1)
        source_path = (package_root / Path(*module_path.split("/"))).resolve(strict=True)
        source_path.relative_to(package_root)
        if not source_path.is_file() or not function_name.isidentifier():
            raise ValueError("tool implementation is missing or invalid")
        python_packages = package_root / "python_packages"
        if python_packages.is_dir():
            sys.path.insert(0, str(python_packages))
        sys.path.insert(0, str(package_root))
        with redirect_stdout(sys.stderr):
            spec = importlib.util.spec_from_file_location("capability_tool_entry", source_path)
            if spec is None or spec.loader is None:
                raise ImportError("could not load capability tool module")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            function = getattr(module, function_name, None)
            if not callable(function):
                raise AttributeError(f"top-level tool function {function_name!r} is missing")
            tool_input: Any = request.get("input")
            if not isinstance(tool_input, dict) or any(not isinstance(key, str) for key in tool_input):
                raise ValueError("structured tool input must be a JSON object with string keys")
            result = function(**tool_input)
        encoded = json.dumps(result, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
        protocol_stdout.write(encoded)
        protocol_stdout.flush()
        return 0
    except BaseException:
        traceback.print_exc(file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
