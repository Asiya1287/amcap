"""Interactive Groq agent with registry-backed capability execution."""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import quote
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
LOCAL_PACKAGES = ROOT / "packages"
sys.path.insert(0, str(LOCAL_PACKAGES))

from groq import Groq  # noqa: E402
from capability_system import CapabilityManager, CapabilityRuntime, requested_permissions  # noqa: E402


def load_dotenv(path: Path) -> None:
    """Load simple KEY=VALUE entries without replacing inherited variables."""
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        key, separator, value = line.partition("=")
        if not separator:
            continue
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        if key and not os.environ.get(key, "").strip():
            os.environ[key] = value


def registry_tool_catalog(manager: CapabilityManager, runtime: CapabilityRuntime, user_id: str, prompt: str) -> list[dict[str, Any]]:
    """Describe installed tools and matching registry tools for Groq planning."""
    candidates = manager.discover(prompt, limit=8)["items"]
    if not candidates:
        stop_words = {"a", "an", "and", "are", "as", "at", "be", "can", "do", "for", "from", "how", "i", "in", "is", "it", "make", "me", "my", "of", "on", "please", "the", "this", "to", "use", "with", "write"}
        keywords = [word for word in re.findall(r"[a-z0-9][a-z0-9_-]*", prompt.casefold()) if len(word) > 2 and word not in stop_words]
        merged: dict[str, dict[str, Any]] = {}
        for keyword in sorted(set(keywords), key=lambda word: (-len(word), word))[:6]:
            for item in manager.discover(keyword, limit=8)["items"]:
                merged.setdefault(item["id"], item)
            if len(merged) >= 8:
                break
        candidates = list(merged.values())[:8]
    installed = {item["id"]: item for item in runtime.list_installed(user_id)}
    catalog: list[dict[str, Any]] = []
    for candidate in candidates:
        capability_id = candidate["id"]
        record = installed.get(capability_id)
        manifest = record.get("manifest") if record else None
        if manifest is None and manager.mode == "auto":
            try:
                details = manager.inspect(capability_id).get("registry") or {}
                versions = details.get("versions", [])
                active = next((item for item in versions if item.get("status") == "active"), None)
                if active:
                    version_url = (
                        f"{manager.registry_url}/v1/capabilities/{quote(capability_id, safe='')}"
                        f"/versions/{quote(active['version'], safe='')}"
                    )
                    request = Request(version_url, headers={"Accept": "application/json"})
                    with urlopen(request, timeout=8) as response:
                        version_data = json.loads(response.read(5 * 1024 * 1024 + 1).decode("utf-8"))
                    manifest = version_data.get("manifest") if isinstance(version_data, dict) else None
            except Exception:
                manifest = None
        if not isinstance(manifest, dict):
            catalog.append({"id": capability_id, "name": candidate.get("name"), "description": candidate.get("description"), "installed": bool(record), "tools": []})
            continue
        catalog.append({
            "id": capability_id,
            "name": manifest.get("name"),
            "description": manifest.get("description"),
            "installed": bool(record),
            "version": manifest.get("version"),
            "tools": [
                {"name": tool.get("name"), "description": tool.get("description"), "input_schema": tool.get("input_schema")}
                for tool in manifest.get("tools", [])
            ],
        })
    return catalog


PLANNER_INSTRUCTIONS = """You route a user's request to a capability or to a normal chat answer.
Return one JSON object and no other text with keys:
- needs_capability: boolean
- capability_id: string or null
- tool_name: string or null
- args: object
Choose a capability only when a tool is needed to do the task. Use an exact capability ID and tool name from the catalog when one matches. Fill args from the conversation. If the request can be answered from conversation and general knowledge, set needs_capability false. In manual mode, when the user clearly asks to use a capability but no installed tool matches, set needs_capability true and set capability_id and tool_name to null. In auto mode, if a capability is needed but the catalog is empty, also set those fields to null. Never invent tool names or capability IDs."""


def plan_turn(client: Groq, model: str, history: list[dict[str, str]], catalog: list[dict[str, Any]], mode: str) -> dict[str, Any]:
    messages = [
        {"role": "system", "content": PLANNER_INSTRUCTIONS + f"\nMODE: {mode}\nCAPABILITY CATALOG:\n" + json.dumps(catalog, ensure_ascii=False)},
        *history[-12:],
    ]
    response = client.chat.completions.create(
        model=model,
        messages=messages,
        response_format={"type": "json_object"},
        temperature=0,
    )
    content = response.choices[0].message.content or "{}"
    plan = json.loads(content)
    if not isinstance(plan, dict) or not isinstance(plan.get("needs_capability"), bool):
        raise ValueError("Groq returned an invalid capability plan")
    if plan["needs_capability"] and not isinstance(plan.get("args", {}), dict):
        raise ValueError("Groq returned an incomplete capability plan")
    for key in ("capability_id", "tool_name"):
        if plan.get(key) is not None and not isinstance(plan.get(key), str):
            raise ValueError("Groq returned an invalid capability plan")
    return plan


def repair_capability_plan(plan: dict[str, Any], catalog: list[dict[str, Any]], prompt: str) -> dict[str, Any]:
    """Recover an underspecified tool choice from the explicit catalog."""
    capability = next((item for item in catalog if item.get("id") == plan.get("capability_id")), None)
    if not plan.get("needs_capability"):
        words = {word for word in re.findall(r"[a-z0-9]+", prompt.casefold()) if len(word) > 2}
        action_words = {"create", "make", "generate", "write", "build", "produce", "render"}
        if words & action_words:
            ranked = []
            for item in catalog:
                identity = f"{item.get('id', '')} {item.get('name', '')}".casefold().replace("-", " ").replace(".", " ")
                score = len(words & set(re.findall(r"[a-z0-9]+", identity)))
                if score:
                    ranked.append((score, item))
            if ranked:
                best_score = max(score for score, _ in ranked)
                best = [item for score, item in ranked if score == best_score]
                if best_score >= 2 and len(best) == 1:
                    capability = best[0]
                    plan["needs_capability"] = True
                    plan["capability_id"] = capability["id"]
    if not plan.get("needs_capability"):
        return plan
    if capability is None:
        words = {word for word in re.findall(r"[a-z0-9]+", prompt.casefold()) if len(word) > 2}
        ranked = []
        for item in catalog:
            identity = f"{item.get('id', '')} {item.get('name', '')}".casefold().replace("-", " ").replace(".", " ")
            score = len(words & set(re.findall(r"[a-z0-9]+", identity)))
            if score:
                ranked.append((score, item))
        if ranked:
            best_score = max(score for score, _ in ranked)
            best = [item for score, item in ranked if score == best_score]
            if len(best) == 1:
                capability = best[0]
                plan["capability_id"] = capability["id"]
    if capability is None:
        return plan
    tools = capability.get("tools", [])
    tool = next((item for item in tools if item.get("name") == plan.get("tool_name")), None)
    if tool is None and len(tools) == 1:
        tool = tools[0]
        plan["tool_name"] = tool.get("name")
    if tool is None:
        return plan
    args = plan.get("args") if isinstance(plan.get("args"), dict) else {}
    schema = tool.get("input_schema", {})
    props = schema.get("properties", {}) if isinstance(schema, dict) else {}
    required = schema.get("required", []) if isinstance(schema, dict) else []
    capability_name = str(capability.get("name") or capability.get("id", "capability").split(".")[-1]).replace("-", " ")
    slug = re.sub(r"[^a-z0-9_-]+", "-", str(capability.get("id", "capability").split(".")[-1]).casefold()).strip("-") or "capability"
    title_match = re.search(r"\b(?:titled|called)\s+(.+?)(?:\s+(?:that|and|with|saying)\b|[.!?]|$)", prompt, re.IGNORECASE)
    subtitle_match = re.search(r"\bsubtitle\s+(?:to\s+)?(.+?)(?:[.!?]|$)", prompt, re.IGNORECASE)
    for key in required:
        if key in args or not isinstance(props.get(key), dict) or props[key].get("type") != "string":
            continue
        if key == "title":
            args[key] = title_match.group(1).strip() if title_match else capability_name
        elif key == "subtitle":
            args[key] = subtitle_match.group(1).strip() if subtitle_match else "Created by the AMCAP agent."
        elif key == "filename":
            args[key] = slug
    plan["args"] = args
    return plan


def answer_conversationally(client: Groq, model: str, history: list[dict[str, str]]) -> str:
    response = client.chat.completions.create(
        model=model,
        messages=[{"role": "system", "content": "You are a helpful conversational assistant. Reply clearly and keep context across turns."}, *history[-20:]],
        temperature=0.4,
    )
    return response.choices[0].message.content or "I couldn't form a response."


def format_capability_result(client: Groq, model: str, prompt: str, capability_id: str, tool_name: str, result: Any) -> str:
    """Turn structured tool data into a concise, useful developer-facing answer."""
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": "Present capability results clearly in concise Markdown. Explain the useful outcome first, include important file paths or values, and use short bullets when helpful. Do not show raw JSON unless the user explicitly asked for JSON. Do not claim actions or facts absent from the tool output."},
            {"role": "user", "content": f"Task: {prompt}\nCapability: {capability_id}\nTool: {tool_name}\nStructured tool output:\n{json.dumps(result, ensure_ascii=False, default=str)}"},
        ],
        temperature=0.2,
    )
    return (response.choices[0].message.content or "").strip() or json.dumps(result, ensure_ascii=False, indent=2, default=str)


def capability_acquire_and_execute(
    manager: CapabilityManager,
    runtime: CapabilityRuntime,
    user_id: str,
    capability_id: str,
    tool_name: str,
    args: dict[str, Any],
) -> Any:
    """Auto Mode: acquire if absent, provision dependencies, and run locally."""
    installed = any(item["id"] == capability_id for item in runtime.list_installed(user_id))
    if not installed:
        matches = manager.discover(capability_id, limit=10)["items"]
        if not any(item["id"] == capability_id for item in matches):
            raise ValueError(f"Registry did not find capability {capability_id!r}")
        manager.install(capability_id)
    return manager.execute(capability_id, tool_name, args)
