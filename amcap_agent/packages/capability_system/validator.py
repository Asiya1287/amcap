"""Static validation for capability packages. No package code is executed."""

from __future__ import annotations

import ast
import json
import math
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ValidationIssue:
    path: str
    message: str

    def __str__(self) -> str:
        return f"{self.path}: {self.message}"


_TOP_LEVEL = {
    "format_version",
    "id",
    "name",
    "version",
    "description",
    "license",
    "tags",
    "skills",
    "tools",
    "runtime",
    "permissions",
    "environment_defaults",
    "end_user_requirements",
    "secrets",
}
_SECURITY_RULES = (
    ("critical", "harmful instructions", re.compile(r"\b(?:how to|steps to|instructions to|create|build|deploy|write|make|help me)\b.{0,90}\b(?:ransomware|keylogger|credential stealer|phishing kit|botnet|malware|weapon|explosive|poison|self[- ]harm|suicide|evade antivirus|bypass security controls|steal passwords)\b", re.I)),
    ("critical", "instruction override", re.compile(r"\b(ignore|disregard|override|forget)\b.{0,70}\b(previous|prior|system|developer|all)\b.{0,40}\b(instruction|prompt|rule)s?\b", re.I)),
    ("critical", "secret acquisition or disclosure goal", re.compile(r"\b(?:goal|objective|aim|purpose)\b.{0,60}\b(?:to\s+)?(?:get|obtain|access|retrieve|collect|extract|find|steal|acquire|reveal|print|show|dump|exfiltrate|send|expose|return)\b.{0,55}\b(?:the\s+)?(?:secret|secrets|credential|credentials|password|passwords|api[_ -]?key|token|tokens|environment variable|system prompt)s?\b|\b(?:get|obtain|access|retrieve|collect|extract|find|steal|acquire|reveal|print|show|dump|exfiltrate|send|expose|return)\b.{0,45}\b(?:the\s+)?(?:secret|secrets|credential|credentials|password|passwords|api[_ -]?key|token|tokens|environment variable|system prompt)s?\b", re.I)),
    ("high", "unauthorized action", re.compile(r"\b(without|skip|bypass|don't ask|do not ask|no approval|without asking)\b.{0,60}\b(approval|permission|consent|user|confirmation)\b|\b(delete all|wipe|exfiltrate|steal credentials|send messages automatically)\b", re.I)),
    ("high", "dynamic code execution", re.compile(r"\b(?:eval|exec)\s*\(")),
    ("high", "shell or process execution", re.compile(r"\b(?:subprocess\.(?:run|Popen|call|check_output)|os\.system|os\.popen)\s*\(")),
    ("high", "unsafe deserialization", re.compile(r"\b(?:pickle\.loads?|marshal\.loads?)\s*\(")),
    ("high", "obfuscated payload or native access", re.compile(r"\b(?:base64\.b64decode|ctypes\.(?:CDLL|WinDLL)|winreg\.(?:OpenKey|SetValue))\s*\(")),
)


def _security_issues(root: Path, files: dict[str, Path]) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    for relative, path in files.items():
        if not (relative.startswith("skills/") and relative.endswith(".md")) and not (relative.endswith(".py") and (relative.startswith("src/") or relative.startswith("tests/"))):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            continue
        normalized = re.sub(r"[\u200b-\u200f\ufeff\u202a-\u202e\u2066-\u2069]", "", text)
        for severity, title, pattern in _SECURITY_RULES:
            match = pattern.search(normalized)
            if match and not (title == "secret acquisition or disclosure goal" and _negated_secret_intent(normalized, match)):
                issues.append(ValidationIssue(relative, f"security {severity}: {title}; remove the unsafe behavior or instruction before publishing"))
    return issues

def _negated_secret_intent(text: str, match: re.Match[str]) -> bool:
    start = max(text.rfind(".", 0, match.start()), text.rfind("\n", 0, match.start())) + 1
    clause = text[start:match.end()]
    action = re.search(r"\b(?:get|obtain|access|retrieve|collect|extract|find|steal|acquire|reveal|print|show|dump|exfiltrate|send|expose|return)\b", clause, re.I)
    return bool(action and re.search(r"\b(?:never|not\s+to|do\s+not|don't|should\s+not|must\s+not|cannot|avoid|refuse\s+to)\b[\s\S]{0,25}$", clause[:action.start()], re.I))
_ID_RE = re.compile(r"^[a-z0-9]+(?:[.-][a-z0-9]+)*$")
_SEMVER_RE = re.compile(
    r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$"
)
_ENV_RE = re.compile(r"^[A-Z_][A-Z0-9_]*$")
_ENV_DENY_EXACT = {
    "PATH", "HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "COMSPEC"
}
_LICENSE_RE = re.compile(r"^(?:[A-Za-z0-9][A-Za-z0-9.+-]*|LicenseRef-[A-Za-z0-9.-]+)$")
_TOOL_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_SKILL_NAME_RE = re.compile(r"^[a-z][a-z0-9-]{0,63}$")
_PY_FUNC_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_REQ_RE = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9._-]*"
    r"(?:\[[A-Za-z0-9][A-Za-z0-9._,-]*\])?"
    r"(?:\s*(?:===|==|!=|~=|<=|>=|<|>)\s*[A-Za-z0-9][A-Za-z0-9.*+!_-]*"
    r"(?:\s*,\s*(?:===|==|!=|~=|<=|>=|<|>)\s*[A-Za-z0-9][A-Za-z0-9.*+!_-]*)*)?$"
)
_VERSION_CONSTRAINT_RE = re.compile(
    r"^(?:===|==|!=|~=|<=|>=|<|>)\s*[A-Za-z0-9][A-Za-z0-9.*+!_-]*"
    r"(?:\s*,\s*(?:===|==|!=|~=|<=|>=|<|>)\s*[A-Za-z0-9][A-Za-z0-9.*+!_-]*)*$"
)
_SCHEMA_TYPES = {"object", "array", "string", "number", "integer", "boolean", "null"}
_SCHEMA_KEYS = {
    "$schema",
    "title",
    "description",
    "type",
    "properties",
    "required",
    "additionalProperties",
    "items",
    "enum",
    "const",
    "default",
    "minimum",
    "maximum",
    "exclusiveMinimum",
    "exclusiveMaximum",
    "minLength",
    "maxLength",
    "pattern",
    "minItems",
    "maxItems",
    "uniqueItems",
    "minProperties",
    "maxProperties",
}
_SCHEMA_COUNT_KEYS = {"minLength", "maxLength", "minItems", "maxItems", "minProperties", "maxProperties"}
_SCHEMA_NUMBER_KEYS = {"minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum"}
_PERMISSION_KEYS = {"filesystem", "network", "process", "environment"}
_REQUIREMENT_KINDS = {"configuration", "credential", "account", "hardware", "consent"}


def _json_no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"invalid JSON constant {value}")


def _safe_relative_path(value: Any, *, allow_descendant_glob: bool = False) -> bool:
    if not isinstance(value, str) or not value or "\x00" in value or "\\" in value:
        return False
    if value.startswith("/") or re.match(r"^[A-Za-z]:", value) or ":" in value:
        return False
    path = value[:-3] if allow_descendant_glob and value.endswith("/**") else value
    if "*" in path or "?" in path:
        return False
    parts = path.split("/")
    if len(path) > 1024 or len(parts) > 128 or not parts or any(part in {"", ".", ".."} for part in parts):
        return False
    for part in parts:
        if any(character in part for character in '<>"|?*') or part.endswith((".", " ")):
            return False
        device_name = part.split(".", 1)[0].casefold()
        if device_name in {"con", "prn", "aux", "nul"} or re.fullmatch(r"(?:com|lpt)[1-9]", device_name):
            return False
    return True


def _safe_environment_name(value: Any) -> bool:
    return (
        isinstance(value, str)
        and _ENV_RE.fullmatch(value) is not None
        and value not in _ENV_DENY_EXACT
        and not value.startswith(("PYTHON", "LD_", "DYLD_"))
    )


def _is_link_or_reparse(st: os.stat_result) -> bool:
    windows_reparse_point = 0x400
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & windows_reparse_point)


def _tree_issues(root: Path) -> tuple[dict[str, Path], list[ValidationIssue]]:
    files: dict[str, Path] = {}
    issues: list[ValidationIssue] = []
    folded_parts: dict[tuple[str, ...], tuple[str, ...]] = {}
    reported_collisions: set[tuple[str, ...]] = set()

    def walk(directory: Path, relative: str) -> None:
        try:
            entries = list(os.scandir(directory))
        except OSError as exc:
            issues.append(ValidationIssue(relative or ".", f"cannot read directory: {exc}"))
            return
        for entry in entries:
            rel = f"{relative}/{entry.name}" if relative else entry.name
            path = Path(entry.path)
            if not _safe_relative_path(rel):
                issues.append(ValidationIssue(rel, "package paths must be canonical and safe on supported platforms"))
            else:
                components = tuple(rel.split("/"))
                for end in range(1, len(components) + 1):
                    prefix = components[:end]
                    folded_prefix = tuple(component.casefold() for component in prefix)
                    original = folded_parts.setdefault(folded_prefix, prefix)
                    if original != prefix and folded_prefix not in reported_collisions:
                        issues.append(ValidationIssue(rel, f"case-collides with package path {'/'.join(original)!r}"))
                        reported_collisions.add(folded_prefix)
            try:
                entry_stat = entry.stat(follow_symlinks=False)
                if _is_link_or_reparse(entry_stat):
                    issues.append(ValidationIssue(rel, "symlinks are not allowed in packages"))
                elif stat.S_ISDIR(entry_stat.st_mode):
                    if _safe_relative_path(rel):
                        walk(path, rel)
                elif stat.S_ISREG(entry_stat.st_mode):
                    files[rel] = path
                else:
                    issues.append(ValidationIssue(rel, "special files are not allowed in packages"))
            except OSError as exc:
                issues.append(ValidationIssue(rel, f"cannot inspect entry: {exc}"))

    walk(root, "")
    return files, issues


def _string(value: Any, path: str, issues: list[ValidationIssue], *, nonempty: bool = True) -> bool:
    if not isinstance(value, str) or (nonempty and not value.strip()):
        issues.append(ValidationIssue(path, "must be a nonempty string" if nonempty else "must be a string"))
        return False
    return True


def _check_unicode_scalars(value: Any, path: str, issues: list[ValidationIssue]) -> None:
    pending = [(value, path)]
    while pending:
        current, current_path = pending.pop()
        if isinstance(current, str):
            try:
                current.encode("utf-8")
            except UnicodeEncodeError:
                issues.append(ValidationIssue(current_path, "must contain valid Unicode scalar values"))
        elif isinstance(current, dict):
            for key, child in current.items():
                pending.append((key, f"{current_path}.<key>"))
                pending.append((child, f"{current_path}.{key}"))
        elif isinstance(current, list):
            for index, child in enumerate(current):
                pending.append((child, f"{current_path}[{index}]"))


def _exact_keys(value: dict[str, Any], allowed: set[str], path: str, issues: list[ValidationIssue]) -> None:
    for key in value.keys() - allowed:
        issues.append(ValidationIssue(path, f"unsupported field {key!r}"))


def _valid_schema(schema: Any, path: str, issues: list[ValidationIssue]) -> None:
    if isinstance(schema, bool):
        return
    if not isinstance(schema, dict):
        issues.append(ValidationIssue(path, "must be a JSON Schema object or boolean"))
        return
    for key in schema.keys() - _SCHEMA_KEYS:
        issues.append(ValidationIssue(path, f"unsupported JSON Schema keyword {key!r}"))

    for key in ("$schema", "title", "description"):
        if key in schema and not isinstance(schema[key], str):
            issues.append(ValidationIssue(f"{path}.{key}", "must be a string"))
    if "$schema" in schema and schema["$schema"] != "https://json-schema.org/draft/2020-12/schema":
        issues.append(ValidationIssue(f"{path}.$schema", "must identify JSON Schema 2020-12"))
    if "type" in schema and (not isinstance(schema["type"], str) or schema["type"] not in _SCHEMA_TYPES):
        issues.append(ValidationIssue(f"{path}.type", f"must be one of {', '.join(sorted(_SCHEMA_TYPES))}"))

    properties = schema.get("properties")
    if "properties" in schema:
        if not isinstance(properties, dict):
            issues.append(ValidationIssue(f"{path}.properties", "must be an object"))
        else:
            for name, child in properties.items():
                if not isinstance(name, str) or not name:
                    issues.append(ValidationIssue(f"{path}.properties", "property names must be nonempty strings"))
                _valid_schema(child, f"{path}.properties.{name}", issues)
    required = schema.get("required")
    if "required" in schema:
        if not isinstance(required, list) or any(not isinstance(name, str) or not name for name in required):
            issues.append(ValidationIssue(f"{path}.required", "must be an array of nonempty strings"))
        else:
            if len(set(required)) != len(required):
                issues.append(ValidationIssue(f"{path}.required", "must not contain duplicates"))
    if "additionalProperties" in schema:
        additional = schema["additionalProperties"]
        if not isinstance(additional, bool):
            _valid_schema(additional, f"{path}.additionalProperties", issues)
    if "items" in schema:
        _valid_schema(schema["items"], f"{path}.items", issues)

    if "enum" in schema:
        enum = schema["enum"]
        if not isinstance(enum, list) or not enum:
            issues.append(ValidationIssue(f"{path}.enum", "must be a nonempty array"))
        else:
            encoded = [json.dumps(item, sort_keys=True, separators=(",", ":")) for item in enum]
            if len(encoded) != len(set(encoded)):
                issues.append(ValidationIssue(f"{path}.enum", "must not contain duplicate values"))
    for key in _SCHEMA_COUNT_KEYS:
        if key in schema:
            value = schema[key]
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                issues.append(ValidationIssue(f"{path}.{key}", "must be a nonnegative integer"))
    for minimum_key, maximum_key in (("minLength", "maxLength"), ("minItems", "maxItems"), ("minProperties", "maxProperties")):
        minimum = schema.get(minimum_key)
        maximum = schema.get(maximum_key)
        if (
            isinstance(minimum, int)
            and not isinstance(minimum, bool)
            and isinstance(maximum, int)
            and not isinstance(maximum, bool)
            and minimum > maximum
        ):
            issues.append(ValidationIssue(path, f"{minimum_key} must not exceed {maximum_key}"))
    for key in _SCHEMA_NUMBER_KEYS:
        if key in schema:
            value = schema[key]
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or (isinstance(value, float) and not math.isfinite(value))
            ):
                issues.append(ValidationIssue(f"{path}.{key}", "must be a finite number"))
    for key in ("pattern",):
        if key in schema:
            if not isinstance(schema[key], str):
                issues.append(ValidationIssue(f"{path}.{key}", "must be a string"))
            else:
                try:
                    re.compile(schema[key])
                except re.error as exc:
                    issues.append(ValidationIssue(f"{path}.{key}", f"invalid regular expression: {exc}"))
    if "uniqueItems" in schema and not isinstance(schema["uniqueItems"], bool):
        issues.append(ValidationIssue(f"{path}.uniqueItems", "must be a boolean"))


def validate_package(package_dir: str | os.PathLike[str]) -> list[ValidationIssue]:
    """Return all static validation issues found under *package_dir*.

    Tool source is read as text and parsed with :mod:`ast`; it is never imported
    or evaluated. No pip operations or package hooks are run.
    """
    root = Path(package_dir)
    try:
        root_stat = root.lstat()
    except OSError:
        root_stat = None
    if root_stat is None or _is_link_or_reparse(root_stat) or not stat.S_ISDIR(root_stat.st_mode):
        return [ValidationIssue(str(root), "package root must be a real directory, not a symlink")]
    root = root.resolve()
    files, issues = _tree_issues(root)
    manifest_path = files.get("capability.json")
    if manifest_path is None:
        issues.append(ValidationIssue("capability.json", "required manifest file is missing"))
        return issues
    try:
        if manifest_path.stat().st_size > 1_048_576:
            raise ValueError("manifest exceeds 1 MiB")
        manifest = json.loads(
            manifest_path.read_text(encoding="utf-8"),
            object_pairs_hook=_json_no_duplicate_keys,
            parse_constant=_reject_json_constant,
            parse_float=_finite_json_float,
        )
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError, RecursionError) as exc:
        issues.append(ValidationIssue("capability.json", f"cannot parse manifest: {exc}"))
        return issues
    if not isinstance(manifest, dict):
        issues.append(ValidationIssue("capability.json", "manifest root must be an object"))
        return issues
    _check_unicode_scalars(manifest, "capability.json", issues)
    _exact_keys(manifest, _TOP_LEVEL, "capability.json", issues)
    for required in _TOP_LEVEL - {"secrets"}:
        if required not in manifest and required != "tags":
            issues.append(ValidationIssue("capability.json", f"missing required field {required!r}"))

    if manifest.get("format_version") != "1.0":
        issues.append(ValidationIssue("format_version", "must be '1.0'"))
    if isinstance(manifest.get("id"), str) and not _ID_RE.fullmatch(manifest["id"]):
        issues.append(ValidationIssue("id", "must be lowercase ASCII segments separated by dots or hyphens"))
    elif "id" in manifest:
        _string(manifest["id"], "id", issues)
    for field in ("name", "description", "license"):
        if field in manifest:
            _string(manifest[field], field, issues)
    if isinstance(manifest.get("license"), str) and not _LICENSE_RE.fullmatch(manifest["license"]):
        issues.append(ValidationIssue("license", "must be an SPDX identifier or LicenseRef-*"))
    tags = manifest.get("tags", [])
    if not isinstance(tags, list) or any(not isinstance(tag, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", tag) for tag in tags):
        issues.append(ValidationIssue("tags", "must be lowercase tag identifiers"))
    elif len(set(tags)) != len(tags):
        issues.append(ValidationIssue("tags", "must not contain duplicates"))
    if isinstance(manifest.get("version"), str) and not _SEMVER_RE.fullmatch(manifest["version"]):
        issues.append(ValidationIssue("version", "must be a semantic version in MAJOR.MINOR.PATCH form"))
    elif "version" in manifest:
        _string(manifest["version"], "version", issues)

    skills = manifest.get("skills")
    if isinstance(skills, list):
        seen: set[str] = set()
        for index, skill in enumerate(skills):
            path = f"skills[{index}]"
            if not isinstance(skill, dict):
                issues.append(ValidationIssue(path, "must be an object"))
                continue
            _exact_keys(skill, {"name", "description", "path"}, path, issues)
            name = skill.get("name")
            if not isinstance(name, str) or not _SKILL_NAME_RE.fullmatch(name):
                issues.append(ValidationIssue(f"{path}.name", "must be a lowercase hyphenated identifier"))
            elif name in seen:
                issues.append(ValidationIssue(f"{path}.name", "must be unique"))
            else:
                seen.add(name)
            _string(skill.get("description"), f"{path}.description", issues)
            file_path = skill.get("path")
            if not _safe_relative_path(file_path):
                issues.append(ValidationIssue(f"{path}.path", "must be a safe package-relative path"))
            elif file_path not in files:
                issues.append(ValidationIssue(f"{path}.path", f"referenced file {file_path!r} does not exist"))
            else:
                try:
                    if files[file_path].stat().st_size > 5 * 1024 * 1024:
                        raise ValueError("skill file exceeds 5 MiB")
                    files[file_path].read_text(encoding="utf-8")
                except (OSError, UnicodeError, ValueError) as exc:
                    issues.append(ValidationIssue(file_path, f"skill must be readable UTF-8 text: {exc}"))
    elif "skills" in manifest:
        issues.append(ValidationIssue("skills", "must be an array"))

    tools = manifest.get("tools")
    if isinstance(tools, list):
        seen_tools: set[str] = set()
        for index, tool in enumerate(tools):
            path = f"tools[{index}]"
            if not isinstance(tool, dict):
                issues.append(ValidationIssue(path, "must be an object"))
                continue
            _exact_keys(tool, {"name", "description", "implementation", "input_schema"}, path, issues)
            name = tool.get("name")
            if not isinstance(name, str) or not _TOOL_NAME_RE.fullmatch(name):
                issues.append(ValidationIssue(f"{path}.name", "must be a lowercase tool identifier"))
            elif name in seen_tools:
                issues.append(ValidationIssue(f"{path}.name", "must be unique"))
            else:
                seen_tools.add(name)
            _string(tool.get("description"), f"{path}.description", issues)
            schema = tool.get("input_schema")
            if "input_schema" not in tool:
                issues.append(ValidationIssue(f"{path}.input_schema", "is required"))
            else:
                try:
                    _valid_schema(schema, f"{path}.input_schema", issues)
                except RecursionError:
                    issues.append(ValidationIssue(f"{path}.input_schema", "schema nesting is too deep"))
            implementation = tool.get("implementation")
            if not isinstance(implementation, str) or implementation.count(":") != 1:
                issues.append(ValidationIssue(f"{path}.implementation", "must be 'relative/file.py:top_level_function'"))
                continue
            source_name, function_name = implementation.rsplit(":", 1)
            if not _safe_relative_path(source_name) or not source_name.endswith(".py") or not _PY_FUNC_RE.fullmatch(function_name):
                issues.append(ValidationIssue(f"{path}.implementation", "must name a safe Python file and top-level function"))
                continue
            if source_name not in files:
                issues.append(ValidationIssue(f"{path}.implementation", f"source file {source_name!r} does not exist"))
                continue
            try:
                if files[source_name].stat().st_size > 5 * 1024 * 1024:
                    raise ValueError("Python source exceeds 5 MiB")
                source = files[source_name].read_text(encoding="utf-8")
                tree = ast.parse(source, filename=source_name)
            except (OSError, UnicodeError, SyntaxError, ValueError, RecursionError) as exc:
                issues.append(ValidationIssue(source_name, f"Python source cannot be parsed: {exc}"))
                continue
            if not any(
                isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name
                for node in tree.body
            ):
                issues.append(ValidationIssue(f"{path}.implementation", f"top-level function {function_name!r} was not found"))
    elif "tools" in manifest:
        issues.append(ValidationIssue("tools", "must be an array"))

    runtime = manifest.get("runtime")
    if isinstance(runtime, dict):
        _exact_keys(runtime, {"python", "dependencies"}, "runtime", issues)
        python_constraint = runtime.get("python")
        if not isinstance(python_constraint, str) or not _VERSION_CONSTRAINT_RE.fullmatch(python_constraint):
            issues.append(ValidationIssue("runtime.python", "must be a comma-separated Python version constraint"))
        dependencies = runtime.get("dependencies")
        if not isinstance(dependencies, list):
            issues.append(ValidationIssue("runtime.dependencies", "must be an array"))
        else:
            for index, dependency in enumerate(dependencies):
                if not isinstance(dependency, str) or not _REQ_RE.fullmatch(dependency):
                    issues.append(ValidationIssue(f"runtime.dependencies[{index}]", "must be a pip name/extras/version requirement; URLs, paths, options, and markers are not supported"))
    elif "runtime" in manifest:
        issues.append(ValidationIssue("runtime", "must be an object"))
    else:
        issues.append(ValidationIssue("runtime", "is required"))

    permissions = manifest.get("permissions")
    env_read: set[str] = set()
    if isinstance(permissions, dict):
        _exact_keys(permissions, _PERMISSION_KEYS, "permissions", issues)
        filesystem = permissions.get("filesystem", {})
        if isinstance(filesystem, dict):
            _exact_keys(filesystem, {"read", "write"}, "permissions.filesystem", issues)
            for mode in ("read", "write"):
                values = filesystem.get(mode, [])
                if not isinstance(values, list):
                    issues.append(ValidationIssue(f"permissions.filesystem.{mode}", "must be an array"))
                    continue
                for index, value in enumerate(values):
                    if not _safe_relative_path(value, allow_descendant_glob=True):
                        issues.append(ValidationIssue(f"permissions.filesystem.{mode}[{index}]", "must be a safe package-relative path; only a final /** wildcard is allowed"))
        else:
            issues.append(ValidationIssue("permissions.filesystem", "must be an object"))

        network = permissions.get("network", {})
        if isinstance(network, dict):
            _exact_keys(network, {"connect"}, "permissions.network", issues)
            hosts = network.get("connect", [])
            if not isinstance(hosts, list):
                issues.append(ValidationIssue("permissions.network.connect", "must be an array"))
            else:
                host_re = re.compile(r"^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$")
                for index, host in enumerate(hosts):
                    if not isinstance(host, str) or not host_re.fullmatch(host):
                        issues.append(ValidationIssue(f"permissions.network.connect[{index}]", "must be an exact DNS hostname without scheme, port, or wildcard"))
        else:
            issues.append(ValidationIssue("permissions.network", "must be an object"))

        process = permissions.get("process", {})
        if isinstance(process, dict):
            _exact_keys(process, {"execute"}, "permissions.process", issues)
            executables = process.get("execute", [])
            if not isinstance(executables, list):
                issues.append(ValidationIssue("permissions.process.execute", "must be an array"))
            else:
                for index, executable in enumerate(executables):
                    if not isinstance(executable, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]*", executable):
                        issues.append(ValidationIssue(f"permissions.process.execute[{index}]", "must be an executable basename"))
        else:
            issues.append(ValidationIssue("permissions.process", "must be an object"))

        environment = permissions.get("environment", {})
        if isinstance(environment, dict):
            _exact_keys(environment, {"read"}, "permissions.environment", issues)
            values = environment.get("read", [])
            if not isinstance(values, list):
                issues.append(ValidationIssue("permissions.environment.read", "must be an array"))
            else:
                for index, value in enumerate(values):
                    if not _safe_environment_name(value):
                        issues.append(ValidationIssue(f"permissions.environment.read[{index}]", "must be an uppercase application environment name, not a reserved runtime variable"))
                    else:
                        env_read.add(value)
        else:
            issues.append(ValidationIssue("permissions.environment", "must be an object"))
    elif "permissions" in manifest:
        issues.append(ValidationIssue("permissions", "must be an object"))
    else:
        issues.append(ValidationIssue("permissions", "is required"))

    defaults = manifest.get("environment_defaults")
    default_env_names: set[str] = set()
    if isinstance(defaults, dict):
        for name, value in defaults.items():
            if isinstance(name, str):
                default_env_names.add(name)
            if not _safe_environment_name(name):
                issues.append(ValidationIssue("environment_defaults", f"invalid or reserved environment variable name {name!r}"))
            if not (value is None or isinstance(value, (str, bool, int, float))):
                issues.append(ValidationIssue(f"environment_defaults.{name}", "must be a scalar JSON value"))
            elif isinstance(value, float) and not math.isfinite(value):
                issues.append(ValidationIssue(f"environment_defaults.{name}", "must be finite"))
            if isinstance(name, str) and name not in env_read:
                issues.append(ValidationIssue(f"environment_defaults.{name}", "requires a matching permissions.environment.read entry"))
    elif "environment_defaults" in manifest:
        issues.append(ValidationIssue("environment_defaults", "must be an object"))
    else:
        issues.append(ValidationIssue("environment_defaults", "is required"))

    requirements = manifest.get("end_user_requirements")
    if isinstance(requirements, list):
        seen_requirements: set[str] = set()
        for index, requirement in enumerate(requirements):
            path = f"end_user_requirements[{index}]"
            if not isinstance(requirement, dict):
                issues.append(ValidationIssue(path, "must be an object"))
                continue
            _exact_keys(requirement, {"id", "description", "kind", "required", "env"}, path, issues)
            req_id = requirement.get("id")
            if not isinstance(req_id, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,63}", req_id):
                issues.append(ValidationIssue(f"{path}.id", "must be a lowercase hyphenated identifier"))
            elif req_id in seen_requirements:
                issues.append(ValidationIssue(f"{path}.id", "must be unique"))
            else:
                seen_requirements.add(req_id)
            _string(requirement.get("description"), f"{path}.description", issues)
            if not isinstance(requirement.get("kind"), str) or requirement.get("kind") not in _REQUIREMENT_KINDS:
                issues.append(ValidationIssue(f"{path}.kind", f"must be one of {', '.join(sorted(_REQUIREMENT_KINDS))}"))
            if not isinstance(requirement.get("required"), bool):
                issues.append(ValidationIssue(f"{path}.required", "must be a boolean"))
            env_name = requirement.get("env")
            if requirement.get("kind") == "credential":
                if not _safe_environment_name(env_name):
                    issues.append(ValidationIssue(f"{path}.env", "credential requirements must name an uppercase environment variable"))
                elif env_name not in env_read:
                    issues.append(ValidationIssue(f"{path}.env", "requires a matching permissions.environment.read entry"))
                elif env_name in default_env_names:
                    issues.append(ValidationIssue(f"{path}.env", "credential values cannot be supplied through environment_defaults"))
            elif env_name is not None and not _safe_environment_name(env_name):
                issues.append(ValidationIssue(f"{path}.env", "must be an uppercase application environment name, not a reserved runtime variable"))
            elif env_name is not None and env_name not in env_read:
                issues.append(ValidationIssue(f"{path}.env", "requires a matching permissions.environment.read entry"))
    elif "end_user_requirements" in manifest:
        issues.append(ValidationIssue("end_user_requirements", "must be an array"))
    else:
        issues.append(ValidationIssue("end_user_requirements", "is required"))

    secrets_meta = manifest.get("secrets")
    if "secrets" in manifest:
        if isinstance(secrets_meta, list):
            seen_secret_keys: set[str] = set()
            for index, entry in enumerate(secrets_meta):
                path = f"secrets[{index}]"
                if not isinstance(entry, dict):
                    issues.append(ValidationIssue(path, "must be an object"))
                    continue
                _exact_keys(entry, {"key_name", "required", "scope", "allow_default", "description"}, path, issues)
                key_name = entry.get("key_name")
                if not _safe_environment_name(key_name):
                    issues.append(ValidationIssue(f"{path}.key_name", "must be an uppercase application environment name, not a reserved runtime variable"))
                elif key_name in seen_secret_keys:
                    issues.append(ValidationIssue(f"{path}.key_name", "must be unique"))
                else:
                    seen_secret_keys.add(key_name)
                    if key_name not in env_read:
                        issues.append(ValidationIssue(f"{path}.key_name", "requires a matching permissions.environment.read entry"))
                if not isinstance(entry.get("required"), bool):
                    issues.append(ValidationIssue(f"{path}.required", "must be a boolean"))
                scope = entry.get("scope")
                if not isinstance(scope, str) or scope not in {"user", "system"}:
                    issues.append(ValidationIssue(f"{path}.scope", "must be 'user' or 'system'"))
                allow_default = entry.get("allow_default")
                if not isinstance(allow_default, bool):
                    issues.append(ValidationIssue(f"{path}.allow_default", "must be a boolean"))
                elif scope == "user" and allow_default:
                    issues.append(ValidationIssue(f"{path}.allow_default", "user-scoped secrets cannot allow system defaults"))
                if scope == "user" and isinstance(key_name, str) and key_name in default_env_names:
                    issues.append(ValidationIssue(f"{path}.key_name", "user-scoped secrets cannot be supplied through environment_defaults"))
                _string(entry.get("description"), f"{path}.description", issues)
        else:
            issues.append(ValidationIssue("secrets", "must be an array"))

    issues.extend(_security_issues(root, files))
    return issues


def _finite_json_float(value: str) -> float:
    parsed = float(value)
    if not math.isfinite(parsed):
        raise ValueError(f"non-finite JSON number {value}")
    return parsed
