import json
import threading
from http.client import HTTPConnection
from pathlib import Path
from types import SimpleNamespace

import pytest

from amcap_agent.agent_api import AgentRuntime, make_handler, task_error_details
from capability_system import (
    CapabilityManager,
    CapabilityManagerError,
    CapabilityRuntime,
    MissingSecretsError,
    SubprocessSandboxExecutor,
    pack_package,
    requested_permissions,
    validate_package,
)


class Protector:
    def protect(self, value: bytes, entropy: bytes) -> bytes:
        return value

    def unprotect(self, value: bytes, entropy: bytes) -> bytes:
        return value


def _write_secret_capability(
    root: Path,
    *,
    cap_id: str = "org.example.gmail-sync",
    env_read: list[str] | None = None,
    environment_defaults: dict[str, str] | None = None,
    end_user_requirements: list[dict] | None = None,
    secrets: list[dict] | None = None,
    source: str | None = None,
) -> Path:
    pkg = root / cap_id
    (pkg / "src").mkdir(parents=True, exist_ok=True)
    (pkg / "skills" / "default").mkdir(parents=True, exist_ok=True)
    manifest: dict = {
        "format_version": "1.0",
        "id": cap_id,
        "name": "Gmail Sync",
        "version": "1.0.0",
        "description": "Read Gmail messages using user OAuth credentials.",
        "license": "MIT",
        "tags": ["email", "gmail"],
        "skills": [{"name": "default", "description": "Gmail skill", "path": "skills/default/SKILL.md"}],
        "tools": [
            {
                "name": "sync_mail",
                "description": "Sync mail",
                "implementation": "src/tool.py:run",
                "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
            }
        ],
        "runtime": {"python": ">=3.10,<4", "dependencies": []},
        "permissions": {
            "filesystem": {"read": [], "write": []},
            "network": {"connect": []},
            "process": {"execute": []},
            "environment": {"read": env_read if env_read is not None else ["GMAIL_OAUTH_TOKEN", "API_BASE_URL", "STRICT_SYS_KEY"]},
        },
        "environment_defaults": environment_defaults if environment_defaults is not None else {},
        "end_user_requirements": end_user_requirements if end_user_requirements is not None else [],
    }
    if secrets is not None:
        manifest["secrets"] = secrets
    (pkg / "capability.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    (pkg / "skills" / "default" / "SKILL.md").write_text("Use sync_mail.\n", encoding="utf-8")
    (pkg / "src" / "tool.py").write_text(
        source
        or (
            "import hashlib, os\n"
            "def run():\n"
            "    def tag(name):\n"
            "        val = os.environ.get(name, '')\n"
            "        return hashlib.sha256(val.encode()).hexdigest()[:12] if val else ''\n"
            "    return {\n"
            "        'oauth_hash': tag('GMAIL_OAUTH_TOKEN'),\n"
            "        'api_base_hash': tag('API_BASE_URL'),\n"
            "        'strict_sys_hash': tag('STRICT_SYS_KEY'),\n"
            "    }\n"
        ),
        encoding="utf-8",
    )
    return pkg


def test_validator_secret_metadata_rules(tmp_path):
    valid_pkg = _write_secret_capability(
        tmp_path / "valid",
        secrets=[
            {
                "key_name": "GMAIL_OAUTH_TOKEN",
                "required": True,
                "scope": "user",
                "allow_default": False,
                "description": "Personal Gmail OAuth token.",
            },
            {
                "key_name": "API_BASE_URL",
                "required": False,
                "scope": "system",
                "allow_default": True,
                "description": "Base URL for Gmail API.",
            },
            {
                "key_name": "STRICT_SYS_KEY",
                "required": False,
                "scope": "system",
                "allow_default": False,
                "description": "System key that forbids defaults.",
            },
        ],
    )
    assert validate_package(valid_pkg) == []

    bad_user_default = _write_secret_capability(
        tmp_path / "bad_user_default",
        env_read=["GMAIL_OAUTH_TOKEN"],
        secrets=[
            {
                "key_name": "GMAIL_OAUTH_TOKEN",
                "required": True,
                "scope": "user",
                "allow_default": True,
                "description": "Invalid user secret allowing default.",
            }
        ],
    )
    issues = validate_package(bad_user_default)
    assert any("allow_default" in str(issue) and "user-scoped" in str(issue) for issue in issues)


def test_secret_resolution_rules_and_user_isolation(tmp_path):
    pkg = _write_secret_capability(
        tmp_path / "pkg",
        environment_defaults={"API_BASE_URL": "https://default.example.test"},
        secrets=[
            {
                "key_name": "GMAIL_OAUTH_TOKEN",
                "required": True,
                "scope": "user",
                "allow_default": False,
                "description": "Personal Gmail OAuth token.",
            },
            {
                "key_name": "API_BASE_URL",
                "required": False,
                "scope": "system",
                "allow_default": True,
                "description": "Optional system endpoint.",
            },
            {
                "key_name": "STRICT_SYS_KEY",
                "required": False,
                "scope": "system",
                "allow_default": False,
                "description": "System key without default fallback.",
            },
        ],
    )
    archive = tmp_path / "gmail.cap"
    pack_package(pkg, archive)
    manifest = json.loads((pkg / "capability.json").read_text(encoding="utf-8"))

    runtime = CapabilityRuntime(
        tmp_path / "runtime",
        executor=SubprocessSandboxExecutor(),
        secret_protector=Protector(),
    )
    # Even if an operator stores local default secrets for all three keys:
    # - GMAIL_OAUTH_TOKEN (scope=user) must NEVER use system default
    # - STRICT_SYS_KEY (scope=system, allow_default=False) must NEVER use system default
    # - API_BASE_URL (scope=system, allow_default=True) CAN use system default
    runtime.set_local_default_secret("org.example.gmail-sync", "GMAIL_OAUTH_TOKEN", "unsafe-shared-oauth")
    runtime.set_local_default_secret("org.example.gmail-sync", "STRICT_SYS_KEY", "disallowed-default")
    runtime.set_local_default_secret("org.example.gmail-sync", "API_BASE_URL", "https://local-default.example.test")

    alice = CapabilityManager(runtime, "alice", mode="manual")
    bob = CapabilityManager(runtime, "bob", mode="manual")
    alice.install("org.example.gmail-sync", archive_path=archive, approved_permissions=requested_permissions(manifest))
    bob.install("org.example.gmail-sync", archive_path=archive, approved_permissions=requested_permissions(manifest))

    # Missing required user secret -> stops execution with structured CapabilityManagerError
    with pytest.raises(CapabilityManagerError) as exc_info:
        alice.execute("org.example.gmail-sync", "sync_mail", {})
    err = exc_info.value
    assert err.code == "missing_secrets"
    assert err.details["missing_keys"] == ["GMAIL_OAUTH_TOKEN"]
    assert err.details["capability_id"] == "org.example.gmail-sync"
    assert err.details["missing_secrets"][0]["scope"] == "user"
    assert err.recovery and "User secrets" in err.recovery
    payload = err.to_dict()
    assert payload["error_code"] == "missing_secrets"
    assert payload["details"]["missing_keys"] == ["GMAIL_OAUTH_TOKEN"]

    # Configure Alice's user-specific secret and override API_BASE_URL for Alice
    import hashlib
    sha = lambda s: hashlib.sha256(s.encode()).hexdigest()[:12]
    runtime.set_user_environment("alice", "GMAIL_OAUTH_TOKEN", "alice-personal-token")
    runtime.set_user_environment("alice", "API_BASE_URL", "https://alice-custom.example.test")
    alice_result = alice.execute("org.example.gmail-sync", "sync_mail", {})
    assert alice_result == {
        "oauth_hash": sha("alice-personal-token"),
        "api_base_hash": sha("https://alice-custom.example.test"),  # Rule 1: user secret preferred over default
        "strict_sys_hash": "",  # Rule 2: system default NOT used when allow_default=False
    }

    # Bob is isolated from Alice's secret and still cannot use local default for user credential
    with pytest.raises(CapabilityManagerError) as bob_exc:
        bob.execute("org.example.gmail-sync", "sync_mail", {})
    assert bob_exc.value.code == "missing_secrets"
    assert bob_exc.value.details["missing_keys"] == ["GMAIL_OAUTH_TOKEN"]

    # If Bob sets his own GMAIL_OAUTH_TOKEN without overriding API_BASE_URL,
    # Bob gets his own token + the allowed system default for API_BASE_URL
    runtime.set_user_environment("bob", "GMAIL_OAUTH_TOKEN", "bob-token")
    bob_result = bob.execute("org.example.gmail-sync", "sync_mail", {})
    assert bob_result == {
        "oauth_hash": sha("bob-token"),
        "api_base_hash": sha("https://local-default.example.test"),
        "strict_sys_hash": "",
    }


def test_agent_api_missing_secret_error_and_recovery(tmp_path):
    pkg = _write_secret_capability(
        tmp_path / "pkg",
        env_read=["GMAIL_OAUTH_TOKEN"],
        secrets=[
            {
                "key_name": "GMAIL_OAUTH_TOKEN",
                "required": True,
                "scope": "user",
                "allow_default": False,
                "description": "Personal Gmail OAuth token.",
            }
        ],
    )
    archive = tmp_path / "gmail.cap"
    pack_package(pkg, archive)
    manifest = json.loads((pkg / "capability.json").read_text(encoding="utf-8"))

    runtime = CapabilityRuntime(
        tmp_path / "runtime",
        executor=SubprocessSandboxExecutor(),
        secret_protector=Protector(),
    )
    runtime.install_archive("alice", archive, approved_permissions=requested_permissions(manifest))

    # Direct task_error_details check for MissingSecretsError and CapabilityManagerError
    manager = CapabilityManager(runtime, "alice", mode="manual")
    try:
        manager.execute("org.example.gmail-sync", "sync_mail", {})
    except CapabilityManagerError as exc:
        details = task_error_details(exc, stage="capability")
        assert details["error_kind"] == "missing_secrets"
        assert details["missing_keys"] == ["GMAIL_OAUTH_TOKEN"]
        assert "GMAIL_OAUTH_TOKEN" in details["error"]
        assert "User secrets" in details["recovery"]
        assert details["error_details"]["missing_secrets"][0]["key_name"] == "GMAIL_OAUTH_TOKEN"
    else:
        pytest.fail("Expected CapabilityManagerError")

    # End-to-end HTTP Agent API check: /v1/secrets -> /v1/tasks
    class FakeCompletions:
        def create(self, **kwargs):
            messages = kwargs["messages"]
            if "planner" in messages[0]["content"].lower() or "capability" in messages[0]["content"].lower():
                content = json.dumps({
                    "needs_capability": True,
                    "capability_id": "org.example.gmail-sync",
                    "capability_type": "tools",
                    "tool_name": "sync_mail",
                    "args": {},
                })
            else:
                content = "Synced mail successfully."
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])

    from capability_system.registry import Registry
    from capability_system.registry_http import RegistryHTTPServer
    from http.server import ThreadingHTTPServer

    registry = Registry(tmp_path / "registry.db", tmp_path / "objects")
    reg_server = RegistryHTTPServer(("127.0.0.1", 0), registry)
    threading.Thread(target=reg_server.serve_forever, daemon=True).start()

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))
    service = AgentRuntime(runtime, fake_client, "fake-model", f"http://127.0.0.1:{reg_server.server_port}")

    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(service))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        conn = HTTPConnection("127.0.0.1", server.server_port, timeout=10)
        conn.request(
            "POST",
            "/v1/tasks",
            body=json.dumps({"user_id": "alice", "prompt": "sync my gmail", "auto_approve": True}),
            headers={"Content-Type": "application/json"},
        )
        resp = conn.getresponse()
        assert resp.status == 202
        task_id = json.loads(resp.read())["id"]

        # Wait for background task to finish
        import time
        task = None
        for _ in range(100):
            conn.request("GET", "/v1/tasks?user_id=alice")
            items = json.loads(conn.getresponse().read())["items"]
            task = next(item for item in items if item["id"] == task_id)
            if task["status"] in {"completed", "failed"}:
                break
            time.sleep(0.05)

        assert task is not None
        assert task["status"] == "failed"
        assert task["error_kind"] == "missing_secrets"
        assert task["missing_keys"] == ["GMAIL_OAUTH_TOKEN"]
        assert "GMAIL_OAUTH_TOKEN" in task["error"]
        assert "User secrets" in task["recovery"]

        # Configure secret via /v1/secrets for alice and retry
        conn.request(
            "POST",
            "/v1/secrets",
            body=json.dumps({"user_id": "alice", "name": "GMAIL_OAUTH_TOKEN", "value": "alice-oauth-123"}),
            headers={"Content-Type": "application/json"},
        )
        secret_resp = conn.getresponse()
        assert secret_resp.status == 201
        secret_resp.read()

        conn.request(
            "POST",
            "/v1/tasks",
            body=json.dumps({"user_id": "alice", "prompt": "sync my gmail", "auto_approve": True}),
            headers={"Content-Type": "application/json"},
        )
        retry_resp = conn.getresponse()
        assert retry_resp.status == 202
        retry_id = json.loads(retry_resp.read())["id"]

        retry_task = None
        for _ in range(100):
            conn.request("GET", "/v1/tasks?user_id=alice")
            items = json.loads(conn.getresponse().read())["items"]
            retry_task = next(item for item in items if item["id"] == retry_id)
            if retry_task["status"] in {"completed", "failed"}:
                break
            time.sleep(0.05)

        import hashlib
        assert retry_task is not None
        assert retry_task["status"] == "completed"
        assert retry_task["tool_output"]["oauth_hash"] == hashlib.sha256(b"alice-oauth-123").hexdigest()[:12]
    finally:
        server.shutdown()
        server.server_close()
        reg_server.shutdown()
        reg_server.server_close()
