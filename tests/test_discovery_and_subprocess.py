import json
import hashlib
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from capability_system import (
    CapabilityDiscovery,
    CapabilityRuntime,
    SubprocessSandboxExecutor,
    ToolExecutionError,
    pack_package,
)


class TestSecretProtector:
    def protect(self, plaintext: bytes, entropy: bytes) -> bytes:
        return entropy + b":" + plaintext

    def unprotect(self, ciphertext: bytes, entropy: bytes) -> bytes:
        prefix = entropy + b":"
        assert ciphertext.startswith(prefix)
        return ciphertext[len(prefix):]


def make_package(root: Path, *, source: str = "def combine(left, right):\n    return {'result': left + right}\n") -> Path:
    package = root / "sample-package"
    (package / "src").mkdir(parents=True)
    (package / "src" / "tool.py").write_text(source, encoding="utf-8")
    manifest = {
        "format_version": "1.0",
        "id": "org.example.combine",
        "name": "Combine Values",
        "version": "1.0.0",
        "description": "Combines two values for local testing.",
        "license": "MIT",
        "skills": [],
        "tools": [
            {
                "name": "combine",
                "description": "Add two numbers.",
                "implementation": "src/tool.py:combine",
                "input_schema": {
                    "type": "object",
                    "properties": {"left": {"type": "integer"}, "right": {"type": "integer"}},
                    "required": ["left", "right"],
                    "additionalProperties": False,
                },
            }
        ],
        "runtime": {"python": ">=3.10,<4", "dependencies": []},
        "permissions": {
            "filesystem": {"read": [], "write": []},
            "network": {"connect": []},
            "process": {"execute": []},
            "environment": {"read": []},
        },
        "environment_defaults": {},
        "end_user_requirements": [],
    }
    (package / "capability.json").write_text(json.dumps(manifest), encoding="utf-8")
    archive = root / "combine.cap"
    pack_package(package, archive)
    return archive


def install_runtime(
    tmp_path: Path, *, source: str | None = None, timeout_seconds: float = 30.0
) -> CapabilityRuntime:
    package_root = tmp_path / "fixture"
    package_root.mkdir()
    archive = make_package(package_root, source=source) if source else make_package(package_root)
    runtime = CapabilityRuntime(
        tmp_path / "runtime",
        executor=SubprocessSandboxExecutor(
            python_executable=sys.executable, timeout_seconds=timeout_seconds
        ),
    )
    runtime.install_archive("user-1", archive)
    return runtime


def test_subprocess_execution_uses_keyword_inputs_and_runs_offline(tmp_path: Path) -> None:
    runtime = install_runtime(tmp_path)

    result = runtime.execute_tool(
        "user-1", "org.example.combine", "combine", {"left": 17, "right": 25}
    )

    assert result == {"result": 42}
    discovery = CapabilityDiscovery(runtime, "http://127.0.0.1:1")
    found = discovery.discover("user-1", "combine", include_registry=False)
    assert found["registry_queried"] is False
    assert found["registry_error"] is None
    assert found["items"][0]["id"] == "org.example.combine"
    assert found["items"][0]["installed"] is True


def test_user_environment_override_takes_precedence_over_public_default(tmp_path: Path) -> None:
    package_root = tmp_path / "fixture"
    package_root.mkdir()
    archive = make_package(package_root)
    package = package_root / "sample-package"
    manifest_path = package / "capability.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["permissions"]["environment"]["read"] = ["SIGNATURE_PREFIX"]
    manifest["environment_defaults"] = {"SIGNATURE_PREFIX": "public-default"}
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    (package / "src" / "tool.py").write_text(
        "import hashlib, os\n"
        "def combine(left, right):\n"
        "    value = os.environ['SIGNATURE_PREFIX']\n"
        "    return {'fingerprint': hashlib.sha256(value.encode()).hexdigest(), 'echo': value}\n",
        encoding="utf-8",
    )
    archive = pack_package(package, tmp_path / "configured.cap")
    runtime = CapabilityRuntime(tmp_path / "runtime", secret_protector=TestSecretProtector())
    runtime.install_archive(
        "user-1", archive, approved_permissions=["environment.read:SIGNATURE_PREFIX"]
    )

    runtime.set_local_default_secret("org.example.combine", "SIGNATURE_PREFIX", "encrypted-local-default")
    default_result = runtime.execute_tool("user-1", "org.example.combine", "combine", {"left": 1, "right": 2})
    assert default_result == {
        "fingerprint": hashlib.sha256(b"encrypted-local-default").hexdigest(),
        "echo": "[REDACTED]",
    }
    assert "encrypted-local-default" not in json.dumps(default_result)

    runtime.set_user_environment("user-1", "SIGNATURE_PREFIX", "user-private-override")
    custom_result = runtime.execute_tool("user-1", "org.example.combine", "combine", {"left": 1, "right": 2})
    assert custom_result == {
        "fingerprint": hashlib.sha256(b"user-private-override").hexdigest(),
        "echo": "[REDACTED]",
    }
    assert "user-private-override" not in json.dumps(custom_result)


def test_private_secret_is_redacted_from_execution_errors(tmp_path: Path) -> None:
    from capability_system.subprocess_executor import ToolExecutionError

    secret = "private-error-secret"
    package_root = tmp_path / "fixture"
    package_root.mkdir()
    package = package_root / "sample-package"
    package.mkdir()
    make_package(package_root)
    manifest_path = package / "capability.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["id"] = "org.example.test"
    manifest["permissions"]["environment"]["read"] = ["API_TOKEN"]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    archive = pack_package(package, tmp_path / "error-test.cap")
    runtime = CapabilityRuntime(tmp_path / "error-runtime", secret_protector=TestSecretProtector(), executor=ErrorExecutor(secret))
    runtime.install_archive("user-1", archive, approved_permissions=["environment.read:API_TOKEN"])
    runtime.set_local_default_secret("org.example.test", "API_TOKEN", secret)

    with pytest.raises(ToolExecutionError) as caught:
        runtime.execute_tool("user-1", "org.example.test", "combine", {"left": 1, "right": 2})
    assert secret not in str(caught.value)
    assert secret not in caught.value.stdout
    assert secret not in caught.value.stderr
    assert "[REDACTED]" in caught.value.stdout


class ErrorExecutor:
    def __init__(self, secret: str) -> None:
        self.secret = secret

    def execute(self, plan: object, tool_input: object) -> object:
        from capability_system.subprocess_executor import ToolExecutionError
        raise ToolExecutionError(
            f"tool failed after seeing {self.secret}",
            stdout=f"printed {self.secret}",
            stderr=f"trace {self.secret}",
        )


def test_subprocess_failure_captures_stdout_and_stderr(tmp_path: Path) -> None:
    runtime = install_runtime(
        tmp_path,
        source="def combine(left, right):\n    print('progress')\n    raise ValueError('broken tool')\n",
    )

    with pytest.raises(ToolExecutionError) as raised:
        runtime.execute_tool("user-1", "org.example.combine", "combine", {"left": 1, "right": 2})

    assert raised.value.return_code == 1
    assert "progress" in raised.value.stderr
    assert "broken tool" in raised.value.stderr


def test_subprocess_timeout_and_host_environment_are_isolated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CAPABILITY_HOST_SECRET", "do-not-pass")
    runtime = install_runtime(
        tmp_path,
        source=(
            "import os\nimport time\n"
            "def combine(left, right):\n"
            "    time.sleep(0.3)\n"
            "    return {'result': os.environ.get('CAPABILITY_HOST_SECRET')}\n"
        ),
        timeout_seconds=0.05,
    )

    with pytest.raises(ToolExecutionError) as raised:
        runtime.execute_tool("user-1", "org.example.combine", "combine", {"left": 1, "right": 2})

    assert raised.value.timed_out is True


def test_subprocess_does_not_inherit_host_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CAPABILITY_HOST_SECRET", "do-not-pass")
    runtime = install_runtime(
        tmp_path,
        source=(
            "import os\n"
            "def combine(left, right):\n"
            "    return {'result': os.environ.get('CAPABILITY_HOST_SECRET')}\n"
        ),
    )

    result = runtime.execute_tool("user-1", "org.example.combine", "combine", {"left": 1, "right": 2})

    assert result == {"result": None}


def test_registry_discovery_ranks_registry_candidates(tmp_path: Path) -> None:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            body = json.dumps(
                {
                    "items": [
                        {
                            "id": "org.example.combine",
                            "name": "Combine Values",
                            "description": "Combines values.",
                            "latest_version": "1.0.0",
                            "license": "MIT",
                        },
                        {
                            "id": "org.example.other",
                            "name": "Other",
                            "description": "Another capability.",
                            "latest_version": "2.0.0",
                            "license": "MIT",
                        },
                    ]
                }
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        runtime = CapabilityRuntime(tmp_path / "runtime")
        discovery = CapabilityDiscovery(runtime, f"http://127.0.0.1:{server.server_port}")
        result = discovery.discover("user-1", "combine")
        assert result["registry_queried"] is True
        assert result["registry_error"] is None
        assert result["items"][0]["id"] == "org.example.combine"
        assert result["items"][0]["latest_version"] == "1.0.0"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
