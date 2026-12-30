from types import SimpleNamespace

import pytest

from amcap_agent.agent import plan_turn, registry_tool_catalog, repair_capability_plan
from amcap_agent import agent_api
from capability_system import CapabilityManagerError


CATALOG = [
    {
        "id": "example.mail-search",
        "name": "Mail search",
        "description": "Search and read email messages",
        "tools": [{"name": "search_emails", "description": "Search email messages",
                   "input_schema": {"type": "object", "properties": {"query": {"type": "string"}}}}],
    },
    {
        "id": "example.mail-send",
        "name": "Mail sender",
        "description": "Send email messages",
        "tools": [{"name": "send_email", "description": "Send an email", "input_schema": {}}],
    },
]


def test_explicit_external_request_recovers_from_chat_decision():
    plan = repair_capability_plan(
        {"needs_capability": False}, CATALOG, "I want you to check my emails and give me a report"
    )
    assert plan["needs_capability"]
    assert plan["capability_id"] == "example.mail-search"
    assert plan["tool_name"] == "search_emails"


def test_how_to_question_stays_conversational():
    plan = repair_capability_plan(
        {"needs_capability": False}, CATALOG, "How do I search my emails?"
    )
    assert not plan["needs_capability"]


def test_ambiguous_retrieval_does_not_choose_arbitrarily():
    duplicate = dict(CATALOG[0], id="example.other")
    plan = repair_capability_plan(
        {"needs_capability": False}, [CATALOG[0], duplicate], "Read my emails"
    )
    assert not plan["needs_capability"]


def test_planner_requests_arguments_for_recovered_tool():
    replies = iter(['{"needs_capability":false}', '{"args":{"query":"new"}}'])

    def complete(**kwargs):
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=next(replies)))])

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=complete)))
    plan = plan_turn(client, "test", [{"role": "user", "content": "Search my emails"}], CATALOG, "auto")
    assert plan["tool_name"] == "search_emails"
    assert plan["args"] == {"query": "new"}


@pytest.mark.parametrize("args, expected", [
    ({}, "invalid_tool_input"),
    ({"query": 42}, "invalid_tool_input"),
    ({"query": "today"}, None),
])
def test_playground_validates_before_acquiring(tmp_path, monkeypatch, args, expected):
    runtime = SimpleNamespace(root_dir=tmp_path, users_dir=tmp_path / "users", list_installed=lambda _user: [])
    service = agent_api.AgentRuntime(runtime, object(), "test", "")
    schema = {"type": "object", "properties": {"query": {"type": "string"}},
              "required": ["query"], "additionalProperties": False}
    catalog = [{"id": "example.mail-search",
                "tools": [{"name": "search_emails", "input_schema": schema}]}]
    plan = {"needs_capability": True, "capability_id": "example.mail-search",
            "capability_type": "tool", "tool_name": "search_emails", "args": args}
    monkeypatch.setattr(agent_api, "registry_tool_catalog", lambda *a: catalog)
    monkeypatch.setattr(agent_api, "plan_turn", lambda *a: plan)
    monkeypatch.setattr(agent_api, "repair_capability_plan", lambda p, *a: p)
    calls = []
    def acquire(*a):
        calls.append(a)
        return {"count": 2}
    monkeypatch.setattr(agent_api, "capability_acquire_and_execute", acquire)
    monkeypatch.setattr(agent_api, "format_capability_result", lambda *a: "Two messages.")
    service.tasks["task"] = {"id": "task", "user_id": "dev", "created_at": 1,
                             "status": "queued", "logs": []}
    service._run("task", "dev", "Search my emails", True)
    task = service.tasks["task"]
    if expected:
        assert task["status"] == "failed"
        assert task["error_kind"] == expected
        assert not calls
        assert "inputs" in task["recovery"]
    else:
        assert task["status"] == "completed"
        assert task["result"] == "Two messages."
        assert len(calls) == 1


def test_registry_failure_uses_installed_keyword_matches():
    local = {"id": "example.mail-search", "name": "Mail search", "description": "Search email",
             "manifest": {"name": "Mail search", "description": "Search email",
                          "tools": [{"name": "search_emails", "input_schema": {}}]}}
    remote_calls = []
    def discover(query, **kwargs):
        remote_calls.append(query)
        return {"items": [], "registry_error": "unavailable"}
    manager = SimpleNamespace(
        discover=discover,
        discovery=SimpleNamespace(discover=lambda user, query, **kw: {"items": [{"id": local["id"]}]})
    )
    runtime = SimpleNamespace(list_installed=lambda user: [local])
    catalog = registry_tool_catalog(manager, runtime, "dev", "Search my emails")
    assert catalog[0]["id"] == local["id"]
    assert catalog[0]["installed"]
    assert len(remote_calls) == 1


def test_registry_failure_without_local_match_is_actionable():
    manager = SimpleNamespace(
        discover=lambda *a, **kw: {"items": [], "registry_error": "unavailable"},
        discovery=SimpleNamespace(discover=lambda *a, **kw: {"items": []}),
    )
    with pytest.raises(CapabilityManagerError) as failure:
        registry_tool_catalog(manager, SimpleNamespace(list_installed=lambda user: []), "dev", "Search email")
    assert failure.value.code == "registry_unavailable"
    assert "CAP_REGISTRY_URL" in failure.value.recovery


def test_plan_turn_fills_missing_required_args_with_focused_pass():
    catalog = [{
        "id": "org.amcap.checklist",
        "name": "Checklist builder",
        "description": "Build a structured checklist from task names.",
        "tools": [{
            "name": "run",
            "description": "Build a structured checklist from task names.",
            "input_schema": {
                "type": "object",
                "properties": {"tasks": {"type": "array", "items": {"type": "string"}}},
                "required": ["tasks"],
            },
        }],
    }]
    replies = iter([
        '{"needs_capability":true,"capability_id":"org.amcap.checklist","capability_type":"tool","tool_name":"run","args":{}}',
        '{"args":{"tasks":["Domain setup","SSL certificate"]}}',
    ])

    def complete(**kwargs):
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=next(replies)))])

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=complete)))
    plan = plan_turn(client, "test", [{"role": "user", "content": "Build a checklist: Domain setup, SSL certificate"}], catalog, "auto")
    assert plan["args"] == {"tasks": ["Domain setup", "SSL certificate"]}


def test_repair_capability_plan_sanitizes_filenames_and_breaks_ties():
    catalog = [
        {
            "id": "org.amcap.csv-export",
            "name": "CSV export",
            "description": "Write tabular rows to a CSV file.",
            "tags": ["csv-export"],
            "tools": [{"name": "run", "input_schema": {"type": "object", "properties": {"filename": {"type": "string"}, "rows": {"type": "array"}}, "required": ["filename", "rows"]}}],
        },
        {
            "id": "org.amcap.meeting-facilitation",
            "name": "Meeting facilitation",
            "description": "Prepare and summarize productive meetings.",
            "tags": ["meeting-facilitation"],
            "skills": [{"name": "meeting-facilitation", "description": "Prepare and summarize productive meetings."}],
            "tools": [],
        },
        {
            "id": "org.amcap.project-planning",
            "name": "Project planning",
            "description": "Prepare project milestones.",
            "tags": ["project-planning"],
            "skills": [{"name": "project-planning", "description": "Prepare project milestones."}],
            "tools": [],
        },
    ]
    csv_plan = repair_capability_plan(
        {"needs_capability": True, "capability_id": "org.amcap.csv-export", "tool_name": "run", "args": {"filename": "outputs/q1_sales.csv", "rows": [["a", "b"]]}},
        catalog,
        "Export CSV",
    )
    assert csv_plan["args"]["filename"] == "q1_sales"

    meeting_plan = repair_capability_plan(
        {"needs_capability": True, "capability_id": None},
        catalog,
        "Prepare a 45-minute meeting agenda",
    )
    assert meeting_plan["capability_id"] == "org.amcap.meeting-facilitation"
    assert meeting_plan["capability_type"] == "skill"


def test_registry_tool_catalog_does_not_starve_short_keywords():
    seen_queries = []
    def discover(query, **kwargs):
        seen_queries.append(query)
        if query == "reading":
            return {"items": [{"id": "org.amcap.reading-time", "name": "Reading time", "description": "Estimate reading time", "tags": ["reading-time"]}]}
        return {"items": []}

    manager = SimpleNamespace(
        mode="manual",
        discover=discover,
        discovery=SimpleNamespace(discover=lambda *a, **kw: {"items": []}),
    )
    runtime = SimpleNamespace(list_installed=lambda user: [])
    catalog = registry_tool_catalog(
        manager,
        runtime,
        "dev",
        "Estimate the reading time at 200 words per minute for this text: 'Software engineering architecture systematic application development.'",
    )
    assert "reading" in seen_queries
    assert any(item["id"] == "org.amcap.reading-time" for item in catalog)


def test_email_send_recovers_args_when_planner_omits_capability_id_and_args():
    catalog = [{
        "id": "org.amcap.email-send",
        "name": "Send email",
        "description": "Send an email to one recipient after the user confirms the recipient and content.",
        "tags": ["integration", "email-send"],
        "tools": [{
            "name": "email_send",
            "description": "Send an email to one recipient.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "to": {"type": "string"},
                    "subject": {"type": "string"},
                    "body": {"type": "string"},
                },
                "required": ["to", "subject", "body"],
            },
        }],
    }]
    prompt = "Send an email to sangaonkarasiya@gmail.com with subject-'Status Update' and body - 'The build succeeded.'"
    replies = iter([
        '{"needs_capability":true,"capability_id":null,"capability_type":"tool","tool_name":null,"args":{}}',
        '{"args":{"to":"sangaonkarasiya@gmail.com","subject":"Status Update","body":"The build succeeded."}}',
    ])

    def complete(**kwargs):
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=next(replies)))])

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=complete)))
    plan = plan_turn(client, "test", [{"role": "user", "content": prompt}], catalog, "auto")
    assert plan["capability_id"] == "org.amcap.email-send"
    assert plan["tool_name"] == "email_send"
    assert plan["args"] == {
        "to": "sangaonkarasiya@gmail.com",
        "subject": "Status Update",
        "body": "The build succeeded.",
    }

    # Also verify deterministic fallback if args are still empty in repair_capability_plan
    repaired = repair_capability_plan(
        {"needs_capability": True, "capability_id": "org.amcap.email-send", "tool_name": "email_send", "args": {}},
        catalog,
        prompt,
    )
    assert repaired["args"] == {
        "to": "sangaonkarasiya@gmail.com",
        "subject": "Status Update",
        "body": "The build succeeded.",
    }
