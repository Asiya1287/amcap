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


def mode_from_env() -> str:
    mode = os.environ.get("CAP_MODE", "auto").strip().casefold()
    if mode not in {"auto", "manual"}:
        raise ValueError("CAP_MODE must be auto or manual")
    return mode


def default_user_id(data_dir: Path) -> str:
    configured = os.environ.get("CAP_USER_ID", "").strip()
    if configured:
        return configured
    try:
        config = json.loads((data_dir / "cli-config.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        config = {}
    publisher = config.get("publisher") if isinstance(config, dict) else None
    username = publisher.get("username") if isinstance(publisher, dict) else None
    return username.strip() if isinstance(username, str) and username.strip() else "amcap-user"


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


def approve_permissions(manifest: dict[str, Any]) -> tuple[str, ...]:
    scopes = requested_permissions(manifest)
    if not scopes:
        return ()
    print("Capability permission request:")
    for scope in scopes:
        print(f"  {scope}")
    if not sys.stdin.isatty():
        return ()
    return tuple(scopes) if input("Grant these permissions? [y/N] ").strip().casefold() in {"y", "yes"} else ()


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


def manual_execute(
    manager: CapabilityManager,
    runtime: CapabilityRuntime,
    user_id: str,
    capability_id: str,
    tool_name: str,
    args: dict[str, Any],
) -> Any:
    """Manual Mode: run installed local tools only and provide an install hint."""
    installed = {item["id"] for item in runtime.list_installed(user_id)}
    if capability_id not in installed:
        raise ValueError(
            f"Capability {capability_id!r} is not installed for user {user_id!r}. "
            f"Install it with: amcap install {capability_id} --user {user_id}"
        )
    return manager.execute(capability_id, tool_name, args)


def main() -> int:
    load_dotenv(ROOT / ".env")
    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key:
        print("Set GROQ_API_KEY in .env before starting the agent.", file=sys.stderr)
        return 2
    try:
        mode = mode_from_env()
        registry_url = os.environ.get("CAP_REGISTRY_URL", "http://127.0.0.1:8765").rstrip("/")
        model = os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b")
        client = Groq(api_key=api_key)
        data_dir = Path(os.environ.get("CAP_DATA_DIR", "")).expanduser() if os.environ.get("CAP_DATA_DIR", "").strip() else Path.cwd() / ".cap_data"
        user_id = default_user_id(data_dir)
        runtime = CapabilityRuntime(data_dir / "runtime")
        manager = CapabilityManager(runtime, user_id, mode=mode, registry_url=registry_url, permission_approver=approve_permissions)
        print(f"amcap agent · {mode} mode · {registry_url if mode == 'auto' else 'local tools only'}")
        print("Ask a question or request a task. Type /quit to exit, /mode auto|manual to switch.")
        history: list[dict[str, str]] = []
        while True:
            try:
                prompt = input("\nYou> ").strip()
            except EOFError:
                print()
                return 0
            if not prompt:
                continue
            if prompt.casefold() in {"/quit", "/exit", "quit", "exit"}:
                return 0
            if prompt.startswith("/mode "):
                selected = prompt.split(maxsplit=1)[1].strip().casefold()
                if selected not in {"auto", "manual"}:
                    print("Use /mode auto or /mode manual")
                    continue
                mode = selected
                manager = CapabilityManager(runtime, user_id, mode=mode, registry_url=registry_url, permission_approver=approve_permissions)
                print(f"Mode set to {mode}.")
                continue

            history.append({"role": "user", "content": prompt})
            try:
                catalog = registry_tool_catalog(manager, runtime, user_id, prompt)
                plan = repair_capability_plan(plan_turn(client, model, history, catalog, mode), catalog, prompt)
                if not plan["needs_capability"]:
                    reply = answer_conversationally(client, model, history)
                elif mode == "manual":
                    if not plan.get("capability_id") or not plan.get("tool_name"):
                        reply = f"No pre-installed capability matches that request. Install one first with: amcap install <capability-id> --user {user_id}"
                    else:
                        value = manual_execute(manager, runtime, user_id, plan["capability_id"], plan["tool_name"], plan.get("args", {}))
                        reply = json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2)
                else:
                    if not plan.get("capability_id") or not plan.get("tool_name"):
                        reply = f"No registry capability matched that request. Check CAP_REGISTRY_URL ({registry_url}) or install a capability with amcap install <capability-id> --user {user_id}."
                    else:
                        value = capability_acquire_and_execute(manager, runtime, user_id, plan["capability_id"], plan["tool_name"], plan.get("args", {}))
                        reply = json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2)
            except Exception as exc:
                reply = f"I couldn't complete that request: {exc}"
            print(f"\nAgent> {reply}")
            history.append({"role": "assistant", "content": reply})
            history = history[-20:]
    except Exception as exc:
        print(f"amcap agent: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
