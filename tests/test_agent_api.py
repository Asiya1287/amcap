import json
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from amcap_agent.agent_api import AgentRuntime, load_agent_environment, make_handler, settings_from_env
from amcap_agent.agent import ROOT, format_capability_result
from capability_system import CapabilityRuntime
from http.server import ThreadingHTTPServer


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


def test_agent_api_tasks_and_secret_names(tmp_path):
    runtime = CapabilityRuntime(tmp_path / "runtime", secret_protector=Protector())
    service = AgentRuntime(runtime, FakeClient(), "test-model", "")
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(service))
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        allowed = Request(base + "/v1/tasks", headers={"Origin":"http://localhost:5173"})
        with urlopen(allowed) as response:
            assert response.headers["Access-Control-Allow-Origin"] == "http://localhost:5173"
        denied = Request(base + "/v1/tasks", headers={"Origin":"http://localhost:5173.attacker.invalid"})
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
