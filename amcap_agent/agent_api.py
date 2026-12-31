"""Local HTTP API for the AMCAP agent playground."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import random
import re
import secrets
import shutil
import sqlite3
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from collections.abc import Callable, Mapping, Sequence
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, urlparse
from urllib.request import Request, urlopen

from capability_system import (
    CapabilityManager,
    CapabilityManagerError,
    CapabilityRuntime,
    MissingSecretsError,
    permission_escalations,
    requested_permissions,
)
from amcap_agent.agent import (
    ROOT, Groq, answer_conversationally, answer_with_skill, capability_acquire_and_execute, capability_acquire_skill, format_capability_result,
    load_dotenv, plan_turn, registry_tool_catalog,
    repair_capability_plan, skill_security_findings,
)
from capability_system.structured import StructuredValueError, validate_tool_input
from capability_system.subprocess_executor import ToolExecutionError
from amcap_agent.artifacts import collect_outputs, output_snapshot, sanitize_tool_output


MODEL_QUOTA_MESSAGE = "Our Model quota has been reached. Please try again later."


class ModelQuotaError(RuntimeError):
    """Raised when all configured Groq API keys hit rate/quota limits."""


def parse_groq_api_keys(env: Mapping[str, str] | None = None) -> tuple[str, ...]:
    """Parse GROQ_API_KEYS and GROQ_API_KEY into a deduplicated tuple of non-empty keys."""
    source = os.environ if env is None else env
    raw_multi = source.get("GROQ_API_KEYS", "")
    raw_single = source.get("GROQ_API_KEY", "")
    candidates = [
        part.strip().strip("'\"")
        for raw in (raw_multi, raw_single)
        for part in re.split(r"[,;\r\n]+", raw)
        if part.strip().strip("'\"")
    ]
    return tuple(dict.fromkeys(candidates))


def is_rate_limit_error(exc: Exception) -> bool:
    """Return True if *exc* represents a provider rate-limit or quota error."""
    if getattr(exc, "status_code", None) == 429:
        return True
    response = getattr(exc, "response", None)
    if getattr(response, "status_code", None) == 429:
        return True
    kind = type(exc).__name__.lower()
    if "ratelimit" in kind:
        return True
    hint = str(exc).lower()
    return any(
        token in hint
        for token in ("rate limit", "rate_limit", "ratelimit", "too many requests", "quota", "429")
    )


class _ResilientCompletions:
    def __init__(self, owner: "ResilientGroqClient") -> None:
        self._owner = owner

    def create(self, **kwargs: Any) -> Any:
        return self._owner._create_completion(**kwargs)


class _ResilientChatNamespace:
    def __init__(self, owner: "ResilientGroqClient") -> None:
        self.completions = _ResilientCompletions(owner)


class ResilientGroqClient:
    """Groq client wrapper with per-execution random key selection and rate-limit failover."""

    def __init__(
        self,
        api_keys: Sequence[str],
        *,
        client_factory: Callable[[str], Any] | None = None,
        base_backoff: float = 0.5,
        max_backoff: float = 8.0,
        sleep_fn: Callable[[float], None] = time.sleep,
        rng: random.Random | None = None,
        _ordered_keys: tuple[str, ...] | None = None,
    ) -> None:
        cleaned = tuple(dict.fromkeys(k.strip() for k in api_keys if isinstance(k, str) and k.strip()))
        if not cleaned:
            raise ValueError("at least one Groq API key is required")
        self._api_keys = cleaned
        self._client_factory = client_factory or (lambda key: Groq(api_key=key))
        self._base_backoff = max(0.0, float(base_backoff))
        self._max_backoff = max(self._base_backoff, float(max_backoff))
        self._sleep = sleep_fn
        self._rng = rng or random.SystemRandom()
        self._ordered_keys = _ordered_keys
        self._clients: dict[str, Any] = {}
        self._lock = threading.Lock()
        self.chat = _ResilientChatNamespace(self)

    def for_execution(self) -> "ResilientGroqClient":
        """Return an execution-scoped client with a randomly selected starting key order."""
        keys = list(self._api_keys)
        self._rng.shuffle(keys)
        return ResilientGroqClient(
            self._api_keys,
            client_factory=self._client_factory,
            base_backoff=self._base_backoff,
            max_backoff=self._max_backoff,
            sleep_fn=self._sleep,
            rng=self._rng,
            _ordered_keys=tuple(keys),
        )

    def _get_client(self, key: str) -> Any:
        with self._lock:
            client = self._clients.get(key)
            if client is None:
                client = self._client_factory(key)
                self._clients[key] = client
            return client

    def _create_completion(self, **kwargs: Any) -> Any:
        keys = self._ordered_keys
        if keys is None:
            shuffled = list(self._api_keys)
            self._rng.shuffle(shuffled)
            keys = tuple(shuffled)
        total = len(keys)
        for attempt, key in enumerate(keys):
            client = self._get_client(key)
            try:
                return client.chat.completions.create(**kwargs)
            except Exception as exc:
                if not is_rate_limit_error(exc):
                    raise
                if attempt < total - 1 and self._base_backoff > 0:
                    delay = min(self._max_backoff, self._base_backoff * (2 ** attempt))
                    jitter = self._rng.uniform(0.0, delay * 0.25)
                    self._sleep(delay + jitter)
        raise ModelQuotaError(MODEL_QUOTA_MESSAGE)


def task_error_details(exc: Exception, stage: str = "execution") -> dict[str, Any]:
    """Return safe, actionable task failure text without echoing exception contents."""
    if isinstance(exc, ToolExecutionError):
        if exc.timed_out:
            return {
                "error_kind": "tool_timeout",
                "error": "The capability exceeded its execution time limit.",
                "recovery": "Try a smaller task or check the capability's execution time limit.",
                "retryable": True,
            }
        missing_module = re.search(r"ModuleNotFoundError: No module named ['\"]([A-Za-z_][A-Za-z0-9_.]*)['\"]", exc.stderr)
        if missing_module:
            return {
                "error_kind": "tool_dependency_missing",
                "error": f"The capability could not import {missing_module.group(1)}.",
                "recovery": "Check the capability's Python dependencies and reinstall or upgrade it, then retry.",
                "retryable": True,
            }
        if "ValueError: invalid filename" in exc.stderr:
            return {
                "error_kind": "tool_input_rejected",
                "error": "The capability rejected the filename.",
                "recovery": "Use a filename containing only letters, numbers, hyphens or underscores, without an extension.",
                "retryable": True,
            }
        if "ValueError: provide 1 to 20 nonnegative values and matching labels" in exc.stderr:
            return {
                "error_kind": "tool_input_rejected",
                "error": "The chart requires 1 to 20 nonnegative values and the same number of labels.",
                "recovery": "Include each label and its value in the task, then retry.",
                "retryable": True,
            }
        if re.search(r"(?m)^ValueError:", exc.stderr):
            return {
                "error_kind": "tool_input_rejected",
                "error": "The capability rejected the supplied values.",
                "recovery": "Check the tool's input requirements and retry with valid values.",
                "retryable": True,
            }
        if "SMTPAuthenticationError" in exc.stderr or "IMAP4.error" in exc.stderr:
            return {
                "error_kind": "tool_execution_failed",
                "error": "Email login failed during execution.",
                "recovery": "Verify AMCAP_MAIL_USER and AMCAP_MAIL_PASSWORD in User secrets (for Gmail, use an App Password).",
                "retryable": True,
            }
        last_line = next((line.strip() for line in reversed(exc.stderr.splitlines()) if line.strip()), "")
        detail = f" ({last_line})" if last_line and len(last_line) <= 220 else ""
        return {
            "error_kind": "tool_execution_failed",
            "error": f"The capability tool failed during execution{detail}.",
            "recovery": "Check the installed capability version, User secrets, and dependencies, then retry.",
            "retryable": True,
        }
    if isinstance(exc, MissingSecretsError) or (
        isinstance(exc, CapabilityManagerError) and exc.code == "missing_secrets"
    ):
        if isinstance(exc, MissingSecretsError):
            info = exc.to_dict()
            capability_id = exc.capability_id
            missing_keys = info["missing_keys"]
            missing_secrets = info["missing_secrets"]
        else:
            capability_id = str(exc.details.get("capability_id") or "")
            missing_keys = list(exc.details.get("missing_keys") or [])
            missing_secrets = list(exc.details.get("missing_secrets") or [])
        keys_label = ", ".join(missing_keys) if missing_keys else "required environment variables"
        cap_label = f" for {capability_id}" if capability_id else ""
        return {
            "error_kind": "missing_secrets",
            "error": f"Missing required secret(s){cap_label}: {keys_label}.",
            "missing_keys": missing_keys,
            "error_details": {
                "capability_id": capability_id,
                "missing_keys": missing_keys,
                "missing_secrets": missing_secrets,
            },
            "recovery": (
                f"Open User secrets in Agent Playground (or Studio -> User secrets), "
                f"configure {keys_label}, and retry the task."
            ),
            "retryable": True,
        }
    if isinstance(exc, CapabilityManagerError):
        return {
            "error_kind": exc.code or "capability_error",
            "error": str(exc),
            "error_details": dict(exc.details),
            "recovery": exc.recovery or "Review the capability configuration and retry the task.",
            "retryable": True,
        }
    if isinstance(exc, ModelQuotaError):
        return {
            "error_kind": "model_quota_reached",
            "error": MODEL_QUOTA_MESSAGE,
            "retryable": True,
        }
    kind = type(exc).__name__.lower()
    hint = str(exc).lower()
    if stage == "registry" or any(word in kind for word in ("urlerror", "httperror", "timeout", "connection")) or any(word in hint for word in ("registry", "connection refused", "name resolution", "timed out")):
        return {"error_kind": "registry_unavailable", "error": "Could not reach the capability registry.", "recovery": "Check CAP_REGISTRY_URL and confirm the registry is running, then retry the task.", "retryable": True}
    if stage == "llm" or any(word in kind for word in ("groq", "openai", "ratelimit", "apistatus", "apiconnection")) or any(word in hint for word in ("llm", "groq", "rate limit", "api key", "model")):
        return {"error_kind": "llm_failure", "error": "The AI service could not complete this request.", "recovery": "Check the configured model, GROQ_API_KEY, network access, and quota, then retry.", "retryable": True}
    if any(word in hint for word in ("pip", "dependency", "package installation", "wheel")):
        return {"error_kind": "dependency_installation", "error": "A capability dependency could not be installed.", "recovery": "Check the package names and Python compatibility, and confirm package-index access before retrying.", "retryable": True}
    if isinstance(exc, PermissionError):
        return {"error_kind": "permission_denied", "error": "The capability permission request was rejected or expired.", "recovery": "Review the requested permissions and submit the task again if you want to approve them.", "retryable": True}
    return {"error_kind": "execution_failure", "error": "The task could not be completed because the agent encountered an execution error.", "recovery": "Review the task activity and agent service logs, then retry or check the capability configuration.", "retryable": True}


@dataclass(frozen=True)
class AgentSettings:
    api_key: str = field(repr=False)
    data_dir: Path
    registry_url: str
    model: str
    host: str
    port: int
    api_keys: tuple[str, ...] = field(default=(), repr=False)
    secret_key: str = field(default="", repr=False)


class KeyedSecretProtector:
    """Cross-platform authenticated encryption for secrets at rest (Encrypt-then-MAC)."""

    _MAGIC = b"AMCAP1"
    _NONCE_SIZE = 16
    _TAG_SIZE = 32

    def __init__(self, master_key: bytes) -> None:
        if len(master_key) < 16:
            raise ValueError("master_key must be at least 16 bytes")
        self._enc_key = hmac.new(master_key, b"amcap-secret-enc-v1", hashlib.sha256).digest()
        self._mac_key = hmac.new(master_key, b"amcap-secret-mac-v1", hashlib.sha256).digest()

    @classmethod
    def from_secret(cls, secret: str) -> KeyedSecretProtector:
        if not secret:
            raise ValueError("secret must not be empty")
        return cls(hashlib.sha256(secret.encode("utf-8")).digest())

    def _keystream(self, nonce: bytes, length: int) -> bytes:
        blocks: list[bytes] = []
        generated = 0
        counter = 0
        while generated < length:
            block = hmac.new(self._enc_key, nonce + counter.to_bytes(4, "big"), hashlib.sha256).digest()
            blocks.append(block)
            generated += len(block)
            counter += 1
        return b"".join(blocks)[:length]

    def _tag(self, nonce: bytes, entropy: bytes, ciphertext: bytes) -> bytes:
        payload = b"v1" + nonce + len(entropy).to_bytes(8, "big") + entropy + ciphertext
        return hmac.new(self._mac_key, payload, hashlib.sha256).digest()

    def protect(self, plaintext: bytes, entropy: bytes) -> bytes:
        nonce = secrets.token_bytes(self._NONCE_SIZE)
        stream = self._keystream(nonce, len(plaintext))
        ciphertext = bytes(a ^ b for a, b in zip(plaintext, stream))
        tag = self._tag(nonce, entropy, ciphertext)
        return self._MAGIC + nonce + tag + ciphertext

    def unprotect(self, ciphertext: bytes, entropy: bytes) -> bytes:
        header_len = len(self._MAGIC) + self._NONCE_SIZE + self._TAG_SIZE
        if not ciphertext.startswith(self._MAGIC) or len(ciphertext) < header_len:
            raise ValueError("invalid secret ciphertext")
        offset = len(self._MAGIC)
        nonce = ciphertext[offset : offset + self._NONCE_SIZE]
        offset += self._NONCE_SIZE
        tag = ciphertext[offset : offset + self._TAG_SIZE]
        encrypted = ciphertext[offset + self._TAG_SIZE :]
        expected_tag = self._tag(nonce, entropy, encrypted)
        if not hmac.compare_digest(expected_tag, tag):
            raise ValueError("secret authentication failed")
        stream = self._keystream(nonce, len(encrypted))
        return bytes(a ^ b for a, b in zip(encrypted, stream))


def build_secret_protector(data_dir: Path, secret_key: str = "") -> KeyedSecretProtector | None:
    """Return a host SecretProtector; uses Windows DPAPI on Windows unless AMCAP_SECRET_KEY is set."""
    configured = secret_key.strip()
    if configured:
        return KeyedSecretProtector.from_secret(configured)
    if os.name == "nt":
        return None
    data_dir.mkdir(parents=True, exist_ok=True)
    key_path = data_dir / ".secret_key"
    if not key_path.exists():
        raw_key = secrets.token_bytes(32)
        try:
            fd = os.open(str(key_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                os.write(fd, raw_key)
            finally:
                os.close(fd)
        except FileExistsError:
            pass
    return KeyedSecretProtector(key_path.read_bytes())


def settings_from_env(env: Mapping[str, str] | None = None) -> AgentSettings:
    """Resolve Agent API settings, with stable project-relative path defaults."""
    source = os.environ if env is None else env
    raw_data_dir = source.get("CAP_DATA_DIR", "").strip()
    data_dir = Path(raw_data_dir).expanduser() if raw_data_dir else ROOT.parent / ".cap_data"
    if not data_dir.is_absolute():
        data_dir = ROOT.parent / data_dir
    registry_url = source.get("CAP_REGISTRY_URL", "http://127.0.0.1:8765").strip().rstrip("/")
    if not registry_url:
        registry_url = "http://127.0.0.1:8765"
    try:
        port = int(source.get("CAP_AGENT_PORT", "8001"))
    except (TypeError, ValueError) as exc:
        raise ValueError("CAP_AGENT_PORT must be an integer between 1 and 65535") from exc
    if not 1 <= port <= 65535:
        raise ValueError("CAP_AGENT_PORT must be an integer between 1 and 65535")
    api_keys = parse_groq_api_keys(source)
    return AgentSettings(
        api_key=api_keys[0] if api_keys else "",
        api_keys=api_keys,
        data_dir=data_dir.resolve(),
        registry_url=registry_url,
        model=source.get("GROQ_MODEL", "openai/gpt-oss-120b").strip() or "openai/gpt-oss-120b",
        host=source.get("CAP_AGENT_HOST", "127.0.0.1").strip() or "127.0.0.1",
        port=port,
        secret_key=source.get("AMCAP_SECRET_KEY", "").strip(),
    )


def load_agent_environment(project_root: Path = ROOT.parent, agent_root: Path = ROOT) -> None:
    """Load the project .env first, then the agent-local fallback without overriding process env."""
    load_dotenv(project_root / ".env")
    load_dotenv(agent_root / ".env")


class AgentRuntime:
    def __init__(self, runtime: CapabilityRuntime, client: Any, model: str, registry_url: str):
        self.runtime, self.client, self.model, self.registry_url = runtime, client, model, registry_url.rstrip("/")
        self.lock = threading.RLock()
        self.tasks: dict[str, dict[str, Any]] = {}
        self.approvals: dict[str, dict[str, Any]] = {}
        self.condition = threading.Condition(self.lock)
        self.history_path = runtime.root_dir / "agent-history.sqlite3"
        self.history_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.history_path) as connection:
            connection.execute("CREATE TABLE IF NOT EXISTS tasks (id TEXT PRIMARY KEY, user_id TEXT NOT NULL, created_at REAL NOT NULL, task_json TEXT NOT NULL)")
            rows = connection.execute("SELECT task_json FROM tasks ORDER BY created_at DESC LIMIT 1000").fetchall()
        for (serialized,) in rows:
            try:
                task = json.loads(serialized)
                if task.get("status") not in {"completed", "failed"}:
                    task["status"] = "failed"
                    task["error"] = "Agent API restarted before this task finished. Retry the task."
                    task.setdefault("logs", []).append({"at": time.time(), "level": "error", "message": task["error"]})
                    self._persist_task(task)
                self.tasks[task["id"]] = task
            except (ValueError, TypeError, KeyError):
                continue

    def _persist_task(self, task: dict[str, Any]) -> None:
        with sqlite3.connect(self.history_path, timeout=10) as connection:
            connection.execute("INSERT INTO tasks(id,user_id,created_at,task_json) VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET task_json=excluded.task_json", (task["id"], task["user_id"], task["created_at"], json.dumps(task, ensure_ascii=False, default=str)))

    def submit(self, user_id: str, prompt: str, auto_approve: bool) -> dict[str, Any]:
        task_id = uuid.uuid4().hex
        task = {"id": task_id, "user_id": user_id, "prompt": prompt, "status": "queued", "result": None, "tool_output": None, "error": None, "logs": [], "created_at": time.time()}
        with self.lock:
            self.tasks[task_id] = task
            self._log(task_id, "Task submitted. Preparing to inspect available capabilities.", "info")
            self._persist_task(task)
        threading.Thread(target=self._run, args=(task_id, user_id, prompt, auto_approve), daemon=True).start()
        return {k: task[k] for k in ("id", "user_id", "status", "created_at")}

    def _log(self, task_id: str, message: str, level: str = "info") -> None:
        with self.lock:
            task = self.tasks.get(task_id)
            if task is not None:
                task["logs"].append({"at": time.time(), "level": level, "message": message})
                self._persist_task(task)
        print(f"[{time.strftime('%H:%M:%S')}] [{level.upper()}] [{task_id[:8]}] {message}", flush=True)

    def _run(self, task_id: str, user_id: str, prompt: str, auto_approve: bool) -> None:
        stage = "registry"
        def approve(manifest: dict[str, Any] | None) -> tuple[str, ...]:
            scopes = tuple(requested_permissions(manifest or {}))
            if auto_approve or not scopes:
                return scopes
            self._log(task_id, "Capability requested permissions. Waiting for your decision.", "warning")
            request_id = uuid.uuid4().hex
            request = {"id": request_id, "task_id": task_id, "user_id": user_id, "capability_id": (manifest or {}).get("id"), "permissions": list(scopes), "status": "pending", "decision": None}
            with self.condition:
                self.approvals[request_id] = request
                self.tasks[task_id]["status"] = "waiting_approval"
                self.condition.notify_all()
                self.condition.wait_for(lambda: request["decision"] is not None, timeout=300)
                if request["decision"] is None or request["decision"]["decision"] != "approve":
                    request["status"] = "rejected"
                    raise PermissionError("permission request was rejected or expired")
                selected = request["decision"].get("permissions", list(scopes))
                return tuple(scope for scope in scopes if scope in selected)
        try:
            with self.lock:
                self.tasks[task_id]["status"] = "running"
            self._log(task_id, "Searching installed capabilities and the registry.")
            manager = CapabilityManager(self.runtime, user_id, mode="auto", registry_url=self.registry_url, permission_approver=approve)
            history = [{"role": "user", "content": prompt}]
            catalog = registry_tool_catalog(manager, self.runtime, user_id, prompt)
            self._log(task_id, f"Found {len(catalog)} relevant capability candidate{'s' if len(catalog) != 1 else ''}.")
            stage = "llm"
            client = self.client.for_execution() if hasattr(self.client, "for_execution") else self.client
            plan = repair_capability_plan(plan_turn(client, self.model, history, catalog, "auto"), catalog, prompt)
            if not plan["needs_capability"]:
                self._log(task_id, "Decision: no capability needed. Answering conversationally.")
                result: Any = answer_conversationally(client, self.model, history)
            elif not plan.get("capability_id"):
                self._log(task_id, "Decision: a capability is needed, but no matching registry capability was found.", "warning")
                result = f"No registry capability matched. Check {self.registry_url} or publish a matching capability."
            elif plan.get("capability_type") == "skill":
                capability_id, skill_name = plan["capability_id"], plan.get("skill_name")
                if not skill_name:
                    self._log(task_id, "Decision: a skill is needed, but the selected capability has no matching skill.", "warning")
                    result = f"No usable skill was found in {capability_id}."
                else:
                    stage = "capability"
                    installed = any(item["id"] == capability_id for item in self.runtime.list_installed(user_id))
                    self._log(task_id, f"Decision: apply skill {skill_name} from {capability_id}.")
                    self._log(task_id, "Skill is already installed." if installed else f"Installing {capability_id} to read its verified skill instructions.")
                    instructions = capability_acquire_skill(manager, self.runtime, user_id, capability_id, skill_name)
                    unsafe_findings = skill_security_findings(instructions)
                    if unsafe_findings:
                        self._log(task_id, "Potentially unsafe skill instructions were blocked before use.", "warning")
                        result = "I can't safely apply this capability because its instructions contain unsafe requests. Contact the publisher or choose another capability."
                    else:
                        self._log(task_id, f"Applying {skill_name} instructions to the request.")
                        stage = "llm"
                        result = answer_with_skill(client, self.model, prompt, capability_id, skill_name, instructions)
                    with self.lock:
                        self.tasks[task_id]["tool_output"] = {"capability_id": capability_id, "skill_name": skill_name, "applied": not bool(unsafe_findings), "security_blocked": bool(unsafe_findings)}
                    if not unsafe_findings:
                        self._log(task_id, "Skill guidance applied. No package code was executed.")
            elif not plan.get("tool_name"):
                self._log(task_id, "Decision: a tool capability is needed, but no matching registry tool was found.", "warning")
                result = f"No registry tool matched. Check {self.registry_url} or publish a matching capability."
            else:
                stage = "capability"
                capability_id, tool_name = plan["capability_id"], plan["tool_name"]
                candidate = next((item for item in catalog if item["id"] == capability_id), None)
                tool = next((item for item in (candidate or {}).get("tools", [])
                             if item.get("name") == tool_name), None)
                if tool is None:
                    raise CapabilityManagerError(
                        "The selected tool is not available in the capability catalog.",
                        code="tool_unavailable",
                        recovery="Refresh the capability catalog and retry the task.",
                    )
                try:
                    validate_tool_input(tool.get("input_schema") or {}, plan.get("args", {}))
                except StructuredValueError as exc:
                    raise CapabilityManagerError(
                        f"The planned inputs for {tool_name} are invalid: {exc}",
                        code="invalid_tool_input",
                        recovery="Provide the missing or corrected inputs in your task and retry.",
                    ) from exc
                installed = any(item["id"] == capability_id for item in self.runtime.list_installed(user_id))
                self._log(task_id, f"Decision: use {capability_id} · {tool_name}.")
                self._log(task_id, "Capability is already installed." if installed else f"Installing {capability_id} and its declared dependencies.")
                self._log(task_id, f"Executing {tool_name} with validated inputs.")
                before_outputs = output_snapshot(self.runtime, user_id, capability_id)
                result = capability_acquire_and_execute(manager, self.runtime, user_id, capability_id, tool_name, plan.get("args", {}))
                artifacts = collect_outputs(self.runtime, user_id, capability_id, task_id, before_outputs)
                if artifacts:
                    with self.lock:
                        self.tasks[task_id]["artifacts"] = artifacts
                    self._log(task_id, f"{len(artifacts)} generated file(s) available for download.")
                tool_output = sanitize_tool_output(self.runtime, user_id, capability_id, result)
                try:
                    stage = "llm"
                    result = format_capability_result(client, self.model, prompt, capability_id, tool_name, tool_output)
                except Exception:
                    result = json.dumps(tool_output, ensure_ascii=False, indent=2, default=str) if not isinstance(tool_output, str) else tool_output
                with self.lock:
                    self.tasks[task_id]["tool_output"] = tool_output
                self._log(task_id, "Capability finished. Formatted the result for display.")
            with self.lock:
                self.tasks[task_id].update(status="completed", result=result)
            self._log(task_id, "Task completed.", "success")
        except Exception as exc:
            details = task_error_details(exc, stage)
            with self.lock:
                self.tasks[task_id].update(status="failed", **details)
            recovery = details.get("recovery")
            log_text = f"Task failed: {details['error']} {recovery}" if recovery else f"Task failed: {details['error']}"
            self._log(task_id, log_text, "error")

    def decide(self, request_id: str, decision: str, permissions: list[str] | None) -> dict[str, Any] | None:
        with self.condition:
            request = self.approvals.get(request_id)
            if request is None or request["status"] != "pending":
                return None
            allowed = set(request["permissions"])
            selected = permissions if permissions is not None else request["permissions"]
            if not isinstance(selected, list) or any(item not in allowed for item in selected):
                raise ValueError("permissions must be selected from the requested scopes")
            request["decision"] = {"decision": decision, "permissions": selected}
            request["status"] = "approved" if decision == "approve" else "rejected"
            self.condition.notify_all()
            return {k: v for k, v in request.items() if k != "decision"}


def make_handler(service: AgentRuntime):
    class Handler(BaseHTTPRequestHandler):
        def _json(self, status: int, payload: Any) -> None:
            data = json.dumps(payload, ensure_ascii=False).encode()
            self.send_response(status); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(data)))
            self._cors_headers()
            self.end_headers(); self.wfile.write(data)

        def _cors_headers(self) -> None:
            origin = self.headers.get("Origin", "")
            parsed_origin = urlparse(origin)
            try:
                trusted_origin = parsed_origin.scheme == "http" and parsed_origin.hostname in {"localhost", "127.0.0.1"} and parsed_origin.port == 5173
            except ValueError:
                trusted_origin = False
            if trusted_origin:
                self.send_header("Access-Control-Allow-Origin", origin); self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Headers", "Content-Type"); self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        def do_OPTIONS(self): self._json(204, {})
        def do_GET(self):
            parsed = urlparse(self.path); query = parse_qs(parsed.query)
            parts = parsed.path.strip("/").split("/")
            if len(parts) == 5 and parts[:2] == ["v1", "tasks"] and parts[3] == "artifacts":
                user = (query.get("user_id") or [""])[0]
                with service.lock:
                    task = service.tasks.get(parts[2])
                    artifact = next((item for item in (task or {}).get("artifacts", []) if item["id"] == parts[4]), None)
                    if not user or not task or task["user_id"] != user or not artifact:
                        self._json(404, {"error": "Generated file not found."}); return
                path = service.runtime.root_dir / "task-artifacts" / parts[2] / artifact["id"]
                try:
                    stream = path.open("rb")
                except OSError:
                    self._json(404, {"error": "Generated file is no longer available."}); return
                with stream:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Length", str(os.fstat(stream.fileno()).st_size))
                    self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quote(artifact["name"], safe=""))
                    self._cors_headers()
                    self.end_headers()
                    shutil.copyfileobj(stream, self.wfile)
                return
            if parsed.path == "/v1/tasks":
                user = (query.get("user_id") or [""])[0]
                if not user: self._json(400, {"error":"user_id is required"}); return
                with sqlite3.connect(service.history_path) as connection:
                    rows = [json.loads(row[0]) for row in connection.execute("SELECT task_json FROM tasks WHERE user_id = ? ORDER BY created_at DESC LIMIT 200", (user,)).fetchall()]
                self._json(200, {"items": rows}); return
            if parsed.path == "/v1/installed":
                user = (query.get("user_id") or [""])[0].strip()
                if not user: self._json(400, {"error":"user_id is required"}); return
                rows = service.runtime.list_installed(user)
                manager = CapabilityManager(service.runtime, user, mode="auto", registry_url=service.registry_url)
                discovered = manager.discover("", limit=100).get("items", [])
                latest_by_id = {item.get("id"): item.get("latest_version") for item in discovered if item.get("id")}
                items = [{
                    "id": item["id"], "name": item["name"], "version": item["version"],
                    "description": item["description"], "license": item["license"],
                    "installed_at": item["installed_at"],
                    "type": "skills + tools" if item["manifest"].get("tools") else "skills only",
                    "latest_version": latest_by_id.get(item["id"]) or item["version"],
                    "upgrade_available": bool(latest_by_id.get(item["id"]) and latest_by_id[item["id"]] != item["version"]),
                } for item in rows]
                self._json(200, {"user_id":user,"items":items}); return
            if parsed.path == "/v1/approvals":
                with service.lock: rows = [{k:v for k,v in x.items() if k != "decision"} for x in service.approvals.values() if x["status"] == "pending"]
                self._json(200, {"items": rows}); return
            if parsed.path == "/v1/secrets":
                user = (query.get("user_id") or [""])[0]
                if not user: self._json(400, {"error":"user_id is required"}); return
                self._json(200, {"user_id":user,"keys":service.runtime.list_user_environment(user)}); return
            if parsed.path == "/v1/default-secrets":
                capability = (query.get("capability_id") or [""])[0]
                if not capability: self._json(400, {"error":"capability_id is required"}); return
                self._json(200, {"capability_id":capability,"keys":service.runtime.list_local_default_secrets(capability)}); return
            self._json(404, {"error":"not found"})
        def do_POST(self):
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if size < 1 or size > 1_000_000: raise ValueError("request body is empty or too large")
                body = json.loads(self.rfile.read(size))
                path = urlparse(self.path).path
                if path == "/v1/tasks":
                    user, prompt, auto = body.get("user_id"), body.get("prompt"), body.get("auto_approve", False)
                    if not isinstance(user,str) or not user.strip() or not isinstance(prompt,str) or not prompt.strip() or not isinstance(auto,bool): raise ValueError("user_id, prompt, and boolean auto_approve are required")
                    self._json(202, service.submit(user.strip(),prompt.strip(),auto)); return
                if path.startswith("/v1/installed/") and path.endswith("/upgrade"):
                    user = body.get("user_id")
                    if not isinstance(user, str) or not user.strip(): raise ValueError("user_id is required")
                    capability_id = path[len("/v1/installed/"):-len("/upgrade")].strip("/")
                    from urllib.parse import unquote
                    capability_id = unquote(capability_id)
                    if not capability_id: raise ValueError("capability_id is required")
                    approved = body.get("approved_permissions", [])
                    acknowledge = body.get("acknowledge_escalation", False)
                    if not isinstance(approved, list) or any(not isinstance(item, str) for item in approved): raise ValueError("approved_permissions must be a list of permission scopes")
                    if not isinstance(acknowledge, bool): raise ValueError("acknowledge_escalation must be a boolean")
                    user = user.strip()
                    installed = next((item for item in service.runtime.list_installed(user) if item["id"] == capability_id), None)
                    if installed is None: self._json(404, {"error":"capability is not installed for this user"}); return
                    manager = CapabilityManager(service.runtime, user, mode="auto", registry_url=service.registry_url)
                    discovered = manager.discover(capability_id, limit=100).get("items", [])
                    candidate = next((item for item in discovered if item.get("id") == capability_id), None)
                    latest = candidate.get("latest_version") if candidate else None
                    if not isinstance(latest, str): self._json(404, {"error":"no active registry version is available"}); return
                    if latest == installed["version"]: self._json(409, {"error":"capability is already at the latest version", "installed_version":installed["version"], "latest_version":latest}); return
                    metadata_url = f"{service.registry_url}/v1/capabilities/{quote(capability_id, safe='')}/versions/{quote(latest, safe='')}"
                    with urlopen(Request(metadata_url, headers={"Accept":"application/json"}), timeout=8) as response:
                        metadata = json.loads(response.read(5 * 1024 * 1024 + 1).decode("utf-8"))
                    manifest = metadata.get("manifest") if isinstance(metadata, dict) else None
                    if not isinstance(manifest, dict): raise ValueError("registry returned invalid capability metadata")
                    escalations = permission_escalations(installed["requested_permissions"], requested_permissions(manifest))
                    if escalations and not acknowledge:
                        self._json(409, {"error":"permission escalation requires approval", "capability_id":capability_id, "installed_version":installed["version"], "latest_version":latest, "permissions":escalations}); return
                    try:
                        result = manager.install(capability_id, version=latest, approved_permissions=approved, acknowledge_escalation=acknowledge)
                    except Exception as exc:
                        cause = exc.__cause__
                        scopes = getattr(cause, "permissions", None)
                        if cause is not None and cause.__class__.__name__ == "PermissionEscalation" and isinstance(scopes, list):
                            self._json(409, {"error":"permission escalation requires approval", "capability_id":capability_id, "installed_version":installed["version"], "latest_version":latest, "permissions":scopes}); return
                        raise
                    self._json(200, {"upgraded":True,"user_id":user,"capability_id":capability_id,"previous_version":installed["version"],"installed_version":result["version"]}); return
                if path == "/v1/secrets":
                    user, name, value = body.get("user_id"), body.get("name"), body.get("value")
                    if not isinstance(user,str) or not user or not isinstance(name,str) or not isinstance(value,str): raise ValueError("user_id, name, and value are required")
                    capability = body.get("capability_id")
                    if capability: service.runtime.set_secret(user, capability, name, value)
                    else: service.runtime.set_user_environment(user, name, value)
                    self._json(201, {"stored":True,"user_id":user,"name":name,"capability_id":capability or "*"}); return
                if path == "/v1/default-secrets":
                    capability, name, value = body.get("capability_id"), body.get("name"), body.get("value")
                    if not isinstance(capability,str) or not capability or not isinstance(name,str) or not isinstance(value,str): raise ValueError("capability_id, name, and value are required")
                    service.runtime.set_local_default_secret(capability, name, value)
                    self._json(201, {"stored":True,"capability_id":capability,"name":name}); return
                if path == "/v1/default-secrets/delete":
                    capability, name = body.get("capability_id"), body.get("name")
                    if not isinstance(capability,str) or not capability or not isinstance(name,str) or not name: raise ValueError("capability_id and name are required")
                    service.runtime.delete_local_default_secret(capability, name)
                    self._json(200, {"deleted":True,"capability_id":capability,"name":name}); return
                if path.startswith("/v1/approvals/") and path.endswith("/decision"):
                    request_id = path.split("/")[3]; decision = body.get("decision")
                    if decision not in {"approve","reject"}: raise ValueError("decision must be approve or reject")
                    result = service.decide(request_id,decision,body.get("permissions"))
                    self._json(200 if result else 404, result or {"error":"pending approval not found"}); return
                self._json(404,{"error":"not found"})
            except Exception as exc: self._json(400,{"error":str(exc)})
        def log_message(self, format_string: str, *args: Any) -> None:
            super().log_message(format_string, *args)
    return Handler


def main() -> int:
    load_agent_environment()
    settings = settings_from_env()
    if not settings.api_keys:
        print("Set GROQ_API_KEYS or GROQ_API_KEY in amcap_agent/.env before starting the Agent API.", file=sys.stderr); return 2
    secret_protector = build_secret_protector(settings.data_dir, settings.secret_key)
    service = AgentRuntime(
        CapabilityRuntime(settings.data_dir / "runtime", secret_protector=secret_protector),
        ResilientGroqClient(settings.api_keys),
        settings.model,
        settings.registry_url,
    )
    server = ThreadingHTTPServer((settings.host, settings.port), make_handler(service))
    print(f"AMCAP Agent API listening on http://{settings.host}:{settings.port}")
    try: server.serve_forever()
    except KeyboardInterrupt: return 0
    finally: server.server_close()
    return 0


if __name__ == "__main__": raise SystemExit(main())
