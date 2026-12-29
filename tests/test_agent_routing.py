from types import SimpleNamespace

from amcap_agent.agent import plan_turn, repair_capability_plan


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
