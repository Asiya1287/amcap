import json
import threading
import time
import zipfile
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from amcap_agent.agent_api import (
    AgentRuntime,
    KeyedSecretProtector,
    build_secret_protector,
    load_agent_environment,
    make_handler,
    settings_from_env,
    task_error_details,
)
from amcap_agent.agent import ROOT, format_capability_result
from capability_system import CapabilityRuntime, Registry, CapabilityManager, pack_package
from capability_system.registry_http import RegistryHTTPServer
from http.server import ThreadingHTTPServer


def test_task_errors_are_safe_actionable_and_retryable():
    registry = task_error_details(ConnectionError("private transport detail"), "registry")
    llm = task_error_details(RuntimeError("provider detail"), "llm")
    dependencies = task_error_details(RuntimeError("dependency installation failed: private package output"), "capability")
    for result, kind, recovery_word in ((registry, "registry_unavailable", "CAP_REGISTRY_URL"), (llm, "llm_failure", "GROQ_API_KEY"), (dependencies, "dependency_installation", "package names")):
        assert result["error_kind"] == kind
        assert result["retryable"] is True
        assert recovery_word in result["recovery"]
        assert "private" not in result["error"]
        assert "private" not in result["recovery"]


class Protector:
    def protect(self, plaintext, entropy): return entropy + b":" + plaintext
    def unprotect(self, ciphertext, entropy): return ciphertext.split(b":", 1)[1]


class FakeClient:
    def __init__(self):
        self.calls = 0
        self.chat = self
        self.completions = self

    def create(self, **_kwargs):
        self.calls += 1
        content = '{"needs_capability":false}' if self.calls == 1 else 'Hello from the test agent.'
        return type("Response", (), {"choices": [type("Choice", (), {"message": type("Message", (), {"content": content})()})()]})()


def test_agent_settings_use_defaults_and_custom_values(tmp_path):
    defaults = settings_from_env({})
    assert defaults.data_dir == (ROOT.parent / ".cap_data").resolve()
    assert defaults.registry_url == "http://127.0.0.1:8765"
    assert defaults.model == "openai/gpt-oss-120b"
    assert defaults.host == "127.0.0.1"
    assert defaults.port == 8001

    custom = settings_from_env({
        "CAP_DATA_DIR": "custom-data",
        "CAP_REGISTRY_URL": "http://registry.example.test:9000/",
        "CAP_AGENT_HOST": "0.0.0.0",
        "CAP_AGENT_PORT": "8123",
        "GROQ_MODEL": "custom-model",
        "GROQ_API_KEY": "test-key",
    })
    assert custom.data_dir == (ROOT.parent / "custom-data").resolve()
    assert custom.registry_url == "http://registry.example.test:9000"
    assert (custom.host, custom.port, custom.model, custom.api_key) == ("0.0.0.0", 8123, "custom-model", "test-key")


def test_project_dotenv_precedes_agent_fallback_and_process_env(tmp_path, monkeypatch):
    project_root = tmp_path / "project"
    agent_root = project_root / "amcap_agent"
    project_root.mkdir()
    agent_root.mkdir()
    (project_root / ".env").write_text(
        "CAP_REGISTRY_URL=http://project.example.test:8765/\nGROQ_MODEL=project-model\n", encoding="utf-8"
    )
    (agent_root / ".env").write_text(
        "CAP_REGISTRY_URL=http://agent.example.test:8765/\nCAP_AGENT_PORT=8002\n", encoding="utf-8"
    )
    for name in ("CAP_REGISTRY_URL", "GROQ_MODEL", "CAP_AGENT_PORT"):
        monkeypatch.delenv(name, raising=False)
    load_agent_environment(project_root, agent_root)
    loaded = settings_from_env()
    assert loaded.registry_url == "http://project.example.test:8765"
    assert loaded.model == "project-model"
    assert loaded.port == 8002

    monkeypatch.setenv("CAP_REGISTRY_URL", "http://custom.example.test:9100/")
    load_agent_environment(project_root, agent_root)
    custom = settings_from_env()
    assert custom.registry_url == "http://custom.example.test:9100"


def test_capability_result_is_formatted_as_readable_markdown():
    class FormatterClient:
        def __init__(self):
            self.chat = self; self.completions = self; self.messages = None
        def create(self, **kwargs):
            self.messages = kwargs["messages"]
            return type("Response", (), {"choices": [type("Choice", (), {"message": type("Message", (), {"content": "Created **birthday_card.png**."})()})()]})()
    client = FormatterClient()
    answer = format_capability_result(client, "test-model", "make a birthday card", "image-card", "create_card", {"path": "birthday_card.png"})
    assert answer == "Created **birthday_card.png**."
    assert "Do not show raw JSON" in client.messages[0]["content"]


def test_agent_applies_matching_skills_only_capability(tmp_path):
    capability_id = "org.example.project-guide"
    skill_text = "For a new project, first define the outcome. Then split the work into small ordered tasks, identify dependencies, and recommend a first task."
    package = tmp_path / "project-guide.cap"
    manifest = {
        "format_version": "1.0", "id": capability_id, "name": "Project Step Guide", "version": "0.1.0",
        "description": "Guide users through project planning and step-by-step task decomposition.", "license": "MIT", "tags": ["planning", "project", "tasks"],
        "skills": [{"name": "project-planning", "description": "Break a project into safe, ordered tasks and steps.", "path": "skills/project-planning/SKILL.md"}],
        "tools": [], "runtime": {"python": ">=3.10,<4", "dependencies": []},
        "permissions": {"filesystem": {"read": [], "write": []}, "network": {"connect": []}, "process": {"execute": []}, "environment": {"read": []}},
        "environment_defaults": {}, "end_user_requirements": [],
    }
    with zipfile.ZipFile(package, "w") as archive:
        archive.writestr("capability.json", json.dumps(manifest))
        archive.writestr("README.md", "# Project Step Guide")
        archive.writestr("skills/project-planning/SKILL.md", skill_text)

    class SkillClient:
        def __init__(self):
            self.chat = self; self.completions = self; self.calls = []
        def create(self, **kwargs):
            self.calls.append(kwargs)
            content = '{"needs_capability":false}' if len(self.calls) == 1 else "Let's begin by defining your project's outcome, then break it into ordered tasks."
            return type("Response", (), {"choices": [type("Choice", (), {"message": type("Message", (), {"content": content})()})()]})()

    runtime = CapabilityRuntime(tmp_path / "runtime", secret_protector=Protector())
    runtime.install_archive("dev", package)
    client = SkillClient()
    service = AgentRuntime(runtime, client, "test-model", "")
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(service))
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    prompt = "I want to create project but don't know how to do tasks step by step can you help me with that?"
    try:
        request = Request(base + "/v1/tasks", data=json.dumps({"user_id": "dev", "prompt": prompt, "auto_approve": False}).encode(), headers={"Content-Type": "application/json"}, method="POST")
        with urlopen(base + "/v1/installed?user_id=dev") as response:
            installed = json.loads(response.read())
        assert len(installed["items"]) == 1
        assert {key: installed["items"][0][key] for key in ("id", "name", "version", "description", "license", "type")} == {"id": capability_id, "name": "Project Step Guide", "version": "0.1.0", "description": manifest["description"], "license": "MIT", "type": "skills only"}
        assert installed["items"][0]["installed_at"] > 0
        with urlopen(base + "/v1/installed?user_id=someone-else") as response:
            assert json.loads(response.read())["items"] == []
        with urlopen(request) as response:
            task_id = json.loads(response.read())["id"]
        for _ in range(100):
            with urlopen(base + "/v1/tasks?user_id=dev") as response:
                current = next(item for item in json.loads(response.read())["items"] if item["id"] == task_id)
            if current["status"] in {"completed", "failed"}:
                break
            time.sleep(.02)
        assert current["status"] == "completed"
        assert current["result"].startswith("Let's begin")
        assert current["tool_output"] == {"capability_id": capability_id, "skill_name": "project-planning", "applied": True, "security_blocked": False}
        assert skill_text in client.calls[1]["messages"][1]["content"]
        assert any("apply skill project-planning" in event["message"].lower() for event in current["logs"])
        assert any("no package code was executed" in event["message"].lower() for event in current["logs"])
    finally:
        server.shutdown(); server.server_close(); thread.join(timeout=2)


def test_agent_api_upgrade_is_per_user_and_execution_uses_new_version(tmp_path):
    registry = Registry(tmp_path / "registry.sqlite3", tmp_path / "registry-storage")
    publisher = registry.register_publisher("upgrade-owner", "long-upgrade-password-123", "Upgrade Owner")
    registry_server = RegistryHTTPServer(("127.0.0.1", 0), registry)
    registry_thread = threading.Thread(target=registry_server.serve_forever, daemon=True); registry_thread.start()
    registry_url = f"http://127.0.0.1:{registry_server.server_port}"

    def package(version, answer, connect=()):
        root = tmp_path / f"package-{version}"
        (root / "src").mkdir(parents=True)
        (root / "README.md").write_text("# Upgrade fixture", encoding="utf-8")
        manifest = {
            "format_version": "1.0", "id": "org.example.api-upgrade", "name": "API Upgrade Fixture", "version": version,
            "description": "A fixture for per-user Agent API upgrades.", "license": "MIT", "tags": ["upgrade-test"], "skills": [],
            "tools": [{"name": "run", "description": "Return this version.", "implementation": "src/tool.py:run", "input_schema": {"type": "object", "properties": {}, "additionalProperties": False}}],
            "runtime": {"python": ">=3.10,<4", "dependencies": []},
            "permissions": {"filesystem": {"read": [], "write": []}, "network": {"connect": list(connect)}, "process": {"execute": []}, "environment": {"read": []}},
            "environment_defaults": {}, "end_user_requirements": [],
        }
        (root / "capability.json").write_text(json.dumps(manifest), encoding="utf-8")
        (root / "src" / "tool.py").write_text(f"def run():\n    return {{'version': {answer!r}}}\n", encoding="utf-8")
        archive = tmp_path / f"{version}.cap"
        pack_package(root, archive)
        registry.publish(publisher["id"], manifest["id"], archive)

    package("0.1.0", "v1")
    runtime = CapabilityRuntime(tmp_path / "runtime", secret_protector=Protector())
    manager_a = CapabilityManager(runtime, "user-a", mode="auto", registry_url=registry_url)
    manager_b = CapabilityManager(runtime, "user-b", mode="auto", registry_url=registry_url)
    manager_a.install("org.example.api-upgrade")
    manager_b.install("org.example.api-upgrade")
    package("0.1.1", "v2", connect=("api.example.com",))

    service = AgentRuntime(runtime, FakeClient(), "test-model", registry_url)
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(service))
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with urlopen(base + "/v1/installed?user_id=user-a") as response:
            before = json.loads(response.read())["items"][0]
        assert before["version"] == "0.1.0" and before["latest_version"] == "0.1.1" and before["upgrade_available"] is True
        upgrade_path = base + "/v1/installed/org.example.api-upgrade/upgrade"
        request = Request(upgrade_path, data=json.dumps({"user_id": "user-a"}).encode(), headers={"Content-Type": "application/json"}, method="POST")
        try:
            urlopen(request)
            assert False, "permission escalation must be approved before upgrade"
        except HTTPError as error:
            error_body = error.read()
            assert error.code == 409, error_body.decode(errors="replace")
            escalation = json.loads(error_body)
        assert escalation["permissions"] == ["network.connect:api.example.com"]
        body = json.dumps({"user_id": "user-a", "approved_permissions": escalation["permissions"], "acknowledge_escalation": True}).encode()
        request = Request(upgrade_path, data=body, headers={"Content-Type": "application/json"}, method="POST")
        with urlopen(request) as response:
            upgraded = json.loads(response.read())
        assert upgraded["previous_version"] == "0.1.0" and upgraded["installed_version"] == "0.1.1"
        assert runtime.execute_tool("user-a", "org.example.api-upgrade", "run", {}) == {"version": "v2"}
        assert runtime.execute_tool("user-b", "org.example.api-upgrade", "run", {}) == {"version": "v1"}
        with urlopen(base + "/v1/installed?user_id=user-b") as response:
            unchanged = json.loads(response.read())["items"][0]
        assert unchanged["version"] == "0.1.0" and unchanged["upgrade_available"] is True
    finally:
        server.shutdown(); server.server_close(); thread.join(timeout=2)
        registry_server.shutdown(); registry_server.server_close(); registry_thread.join(timeout=2)


def test_agent_api_tasks_and_secret_names(tmp_path):
    runtime = CapabilityRuntime(tmp_path / "runtime", secret_protector=Protector())
    service = AgentRuntime(runtime, FakeClient(), "test-model", "")
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(service))
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        allowed = Request(base + "/v1/tasks?user_id=dev", headers={"Origin":"http://localhost:5173"})
        with urlopen(allowed) as response:
            assert response.headers["Access-Control-Allow-Origin"] == "http://localhost:5173"
        denied = Request(base + "/v1/tasks?user_id=dev", headers={"Origin":"http://localhost:5173.attacker.invalid"})
        with urlopen(denied) as response:
            assert response.headers.get("Access-Control-Allow-Origin") is None
        invalid = Request(base + "/v1/tasks", data=b'{"user_id":"dev"}', headers={"Content-Type":"application/json"}, method="POST")
        try:
            urlopen(invalid)
            assert False, "incomplete task request should fail"
        except HTTPError as error:
            assert error.code == 400
        request = Request(base + "/v1/secrets", data=json.dumps({"user_id":"dev","name":"DEMO_KEY","value":"secret-value"}).encode(), headers={"Content-Type":"application/json"}, method="POST")
        with urlopen(request) as response:
            saved = json.loads(response.read())
        assert saved["stored"] is True and "value" not in saved
        assert "secret-value" not in json.dumps(saved)
        with urlopen(base + "/v1/secrets?user_id=dev") as response:
            listed = response.read().decode()
            assert json.loads(listed)["keys"] == ["DEMO_KEY"]
            assert "secret-value" not in listed
        default_value = "local-default-private-value"
        request = Request(base + "/v1/default-secrets", data=json.dumps({"capability_id":"org.example.demo","name":"DEMO_KEY","value":default_value}).encode(), headers={"Content-Type":"application/json"}, method="POST")
        with urlopen(request) as response:
            saved_default = response.read().decode()
        assert json.loads(saved_default)["stored"] is True
        assert default_value not in saved_default
        with urlopen(base + "/v1/default-secrets?capability_id=org.example.demo") as response:
            listed_defaults = response.read().decode()
        assert json.loads(listed_defaults)["keys"] == ["DEMO_KEY"]
        assert default_value not in listed_defaults
        request = Request(base + "/v1/tasks", data=json.dumps({"user_id":"dev","prompt":"Say hello","auto_approve":False}).encode(), headers={"Content-Type":"application/json"}, method="POST")
        with urlopen(request) as response:
            submitted = json.loads(response.read())
            task_id = submitted["id"]
        assert submitted["user_id"] == "dev"
        assert submitted["created_at"] > 0
        for _ in range(50):
            with urlopen(base + "/v1/tasks?user_id=dev") as response:
                task = next(item for item in json.loads(response.read())["items"] if item["id"] == task_id)
            if task["status"] in {"completed", "failed"}: break
            time.sleep(.02)
        assert task["status"] == "completed"
        assert task["result"] == "Hello from the test agent."
        assert "secret-value" not in json.dumps(task)
        assert any("no capability needed" in event["message"].lower() for event in task["logs"])
        assert task["logs"][-1]["level"] == "success"
        restarted = AgentRuntime(runtime, FakeClient(), "test-model", "")
        assert restarted.tasks[task_id]["result"] == task["result"]
        assert restarted.tasks[task_id]["user_id"] == "dev"
        with urlopen(base + "/v1/tasks?user_id=someone-else") as response:
            assert json.loads(response.read())["items"] == []
        service.approvals["approval-http"] = {"id":"approval-http","user_id":"dev","permissions":["environment.read:API_KEY"],"status":"pending","decision":None}
        with urlopen(base + "/v1/approvals") as response:
            assert json.loads(response.read())["items"][0]["id"] == "approval-http"
        decision = Request(base + "/v1/approvals/approval-http/decision", data=json.dumps({"decision":"approve"}).encode(), headers={"Content-Type":"application/json"}, method="POST")
        with urlopen(decision) as response:
            assert json.loads(response.read())["status"] == "approved"
    finally:
        server.shutdown(); server.server_close(); thread.join(timeout=2)


def test_permission_decisions_cannot_expand_requested_scopes(tmp_path):
    service = AgentRuntime(CapabilityRuntime(tmp_path / "runtime", secret_protector=Protector()), FakeClient(), "test-model", "")
    service.approvals["approval-1"] = {
        "id": "approval-1", "user_id": "dev", "permissions": ["environment.read:API_KEY"],
        "status": "pending", "decision": None,
    }
    import pytest
    with pytest.raises(ValueError, match="selected from the requested scopes"):
        service.decide("approval-1", "approve", ["filesystem.write:/**"])
    result = service.decide("approval-1", "approve", ["environment.read:API_KEY"])
    assert result["status"] == "approved"
    assert service.decide("approval-1", "reject", []) is None


def test_agent_runtime_emits_logs_to_stdout(tmp_path, capsys):
    service = AgentRuntime(CapabilityRuntime(tmp_path / "runtime", secret_protector=Protector()), FakeClient(), "test-model", "")
    submitted = service.submit("dev", "Hello", False)
    task_id = submitted["id"]
    service._log(task_id, "Inspecting capabilities", "warning")
    captured = capsys.readouterr()
    assert f"[WARNING] [{task_id[:8]}] Inspecting capabilities" in captured.out


def test_keyed_secret_protector_roundtrip_and_tamper_detection():
    import pytest

    protector = KeyedSecretProtector.from_secret("prod-master-secret")
    entropy = b"user:alice:env:AMCAP_CALENDAR_TOKEN"
    plaintext = "ya29.super-secret-token-✓".encode("utf-8")

    first = protector.protect(plaintext, entropy)
    second = protector.protect(plaintext, entropy)
    assert first != second
    assert plaintext not in first
    assert protector.unprotect(first, entropy) == plaintext
    assert protector.unprotect(second, entropy) == plaintext

    with pytest.raises(ValueError, match="authentication failed"):
        protector.unprotect(first, b"user:bob:env:AMCAP_CALENDAR_TOKEN")

    tampered = bytearray(first)
    tampered[-1] ^= 0xFF
    with pytest.raises(ValueError, match="authentication failed"):
        protector.unprotect(bytes(tampered), entropy)

    wrong_key = KeyedSecretProtector.from_secret("other-secret")
    with pytest.raises(ValueError, match="authentication failed"):
        wrong_key.unprotect(first, entropy)


def test_build_secret_protector_non_windows_and_http_secrets(tmp_path, monkeypatch):
    import amcap_agent.agent_api as agent_api

    assert settings_from_env({"AMCAP_SECRET_KEY": "  my-key  "}).secret_key == "my-key"
    assert isinstance(build_secret_protector(tmp_path, "explicit-key"), KeyedSecretProtector)

    with monkeypatch.context() as ctx:
        ctx.setattr(agent_api.os, "name", "nt")
        assert build_secret_protector(tmp_path) is None

    data_dir = tmp_path / "prod_data"
    with monkeypatch.context() as ctx:
        ctx.setattr(agent_api.os, "name", "posix")
        protector_a = build_secret_protector(data_dir)
    assert isinstance(protector_a, KeyedSecretProtector)
    assert (data_dir / ".secret_key").is_file()

    runtime_a = CapabilityRuntime(data_dir / "runtime", secret_protector=protector_a)
    service = AgentRuntime(runtime_a, FakeClient(), "test-model", "")
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(service))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        req = Request(
            base + "/v1/secrets",
            data=json.dumps({"user_id": "alice", "name": "AMCAP_CALENDAR_TOKEN", "value": "tok-123"}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(req) as resp:
            assert resp.status == 201
            assert json.loads(resp.read())["stored"] is True

        default_req = Request(
            base + "/v1/default-secrets",
            data=json.dumps({"capability_id": "org.amcap.calendar-list", "name": "AMCAP_CALENDAR_URL", "value": "http://127.0.0.1:9999"}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(default_req) as resp:
            assert resp.status == 201
    finally:
        server.shutdown(); server.server_close(); thread.join(timeout=2)

    # Simulate restart on non-Windows: protector_b reloads .secret_key and decrypts stored secrets
    with monkeypatch.context() as ctx:
        ctx.setattr(agent_api.os, "name", "posix")
        protector_b = build_secret_protector(data_dir)
    runtime_b = CapabilityRuntime(data_dir / "runtime", secret_protector=protector_b)
    assert runtime_b.list_user_environment("alice") == ["AMCAP_CALENDAR_TOKEN"]
    import hashlib
    assert runtime_b._read_secrets(hashlib.sha256(b"alice").hexdigest(), "org.amcap.calendar-list", {"AMCAP_CALENDAR_TOKEN"}) == {"AMCAP_CALENDAR_TOKEN": "tok-123"}


def test_sanitize_tool_output_strips_runtime_paths(tmp_path):
    from capability_system.runtime import _user_key
    from amcap_agent.artifacts import sanitize_tool_output

    runtime = CapabilityRuntime(tmp_path / "runtime", secret_protector=Protector())
    cap_id = "org.example.doc-report"
    work_dir = runtime.users_dir / _user_key("alice") / "work" / cap_id
    output_file = work_dir / "outputs" / "doc-report.docx"
    sanitized = sanitize_tool_output(
        runtime,
        "alice",
        cap_id,
        {
            "path": str(output_file),
            "posix": output_file.as_posix(),
            "work_dir": str(work_dir),
            "nested": [f"Saved to {output_file.as_posix()}"],
            "format": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        },
    )
    assert sanitized == {
        "path": "outputs/doc-report.docx" if "/" in str(output_file) else "outputs\\doc-report.docx",
        "posix": "outputs/doc-report.docx",
        "work_dir": ".",
        "nested": ["Saved to outputs/doc-report.docx"],
        "format": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    }
