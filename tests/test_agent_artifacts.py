import threading
from http.server import ThreadingHTTPServer
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import urlopen

import pytest

from amcap_agent import agent_api
from capability_system.runtime import _user_key


def test_generated_outputs_are_downloadable_from_task_history(tmp_path, monkeypatch):
    runtime = SimpleNamespace(root_dir=tmp_path, users_dir=tmp_path / "users",
                              list_installed=lambda user: [])
    folder = runtime.users_dir / _user_key("dev") / "work" / "example.report" / "outputs"
    folder.mkdir(parents=True)
    (folder / "old.txt").write_text("old", encoding="utf-8")
    service = agent_api.AgentRuntime(runtime, object(), "test", "")
    catalog = [{"id": "example.report", "tools": [{"name": "run", "input_schema": {}}]}]
    plan = {"needs_capability": True, "capability_id": "example.report",
            "capability_type": "tool", "tool_name": "run", "args": {}}
    monkeypatch.setattr(agent_api, "registry_tool_catalog", lambda *a: catalog)
    monkeypatch.setattr(agent_api, "plan_turn", lambda *a: plan)
    monkeypatch.setattr(agent_api, "repair_capability_plan", lambda p, *a: p)
    def execute(*args):
        (folder / "report.txt").write_text("new report", encoding="utf-8")
        return {"path": "outputs/report.txt"}
    monkeypatch.setattr(agent_api, "capability_acquire_and_execute", execute)
    monkeypatch.setattr(agent_api, "format_capability_result", lambda *a: "Report ready")
    service.tasks["task"] = {"id": "task", "user_id": "dev", "created_at": 1,
                             "status": "queued", "logs": []}
    service._run("task", "dev", "Create a report", True)
    task = service.tasks["task"]
    assert task["status"] == "completed"
    assert [item["name"] for item in task["artifacts"]] == ["report.txt"]
    artifact_id = task["artifacts"][0]["id"]
    server = ThreadingHTTPServer(("127.0.0.1", 0), agent_api.make_handler(service))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/v1/tasks/task/artifacts/{artifact_id}"
    try:
        with urlopen(url + "?user_id=dev") as response:
            assert response.read() == b"new report"
            assert "attachment" in response.headers["Content-Disposition"]
        with pytest.raises(HTTPError) as error:
            urlopen(url + "?user_id=other")
        assert error.value.code == 404
        restored = agent_api.AgentRuntime(runtime, object(), "test", "")
        assert restored.tasks["task"]["artifacts"] == task["artifacts"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_collects_outputs_written_directly_to_work_root(tmp_path, monkeypatch):
    runtime = SimpleNamespace(root_dir=tmp_path, users_dir=tmp_path / "users", list_installed=lambda user: [])
    work_root = runtime.users_dir / _user_key("dev") / "work" / "org.example.text-note"
    work_root.mkdir(parents=True)
    service = agent_api.AgentRuntime(runtime, object(), "test", "")
    catalog = [{"id": "org.example.text-note", "tools": [{"name": "run", "input_schema": {}}]}]
    plan = {"needs_capability": True, "capability_id": "org.example.text-note",
            "capability_type": "tool", "tool_name": "run", "args": {}}
    monkeypatch.setattr(agent_api, "registry_tool_catalog", lambda *a: catalog)
    monkeypatch.setattr(agent_api, "plan_turn", lambda *a: plan)
    monkeypatch.setattr(agent_api, "repair_capability_plan", lambda p, *a: p)
    def execute(*args):
        (work_root / "release_checklist.txt").write_text("Verify migrations", encoding="utf-8")
        return {"path": "release_checklist.txt"}
    monkeypatch.setattr(agent_api, "capability_acquire_and_execute", execute)
    monkeypatch.setattr(agent_api, "format_capability_result", lambda *a: "Note saved")
    service.tasks["task2"] = {"id": "task2", "user_id": "dev", "created_at": 1,
                              "status": "queued", "logs": []}
    service._run("task2", "dev", "Write a text note", True)
    task = service.tasks["task2"]
    assert task["status"] == "completed"
    assert [item["name"] for item in task["artifacts"]] == ["release_checklist.txt"]
