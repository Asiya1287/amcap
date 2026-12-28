"""Author and operate capabilities with the ``amcap`` command."""

from __future__ import annotations

import argparse
import getpass
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from .archive import PackageError, pack_package
from .manager import CapabilityManager
from .mcp_server import LocalMCPServer
from .registry import RegistryError
from .runtime import CapabilityRuntime, RuntimePolicyError, requested_permissions
from .validator import validate_package


def _default_data_dir() -> Path:
    configured = os.environ.get("CAP_DATA_DIR", "").strip()
    return Path(configured).expanduser() if configured else Path.cwd() / ".cap_data"


def _load_project_defaults() -> None:
    env_file = Path.cwd() / ".env"
    if not env_file.is_file():
        return
    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        key, separator, value = line.partition("=")
        key = key.strip()
        if not separator or key not in {"CAP_DATA_DIR", "CAP_USER_ID"} or os.environ.get(key, "").strip():
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        os.environ[key] = value


def _resolve_user(user: str | None, config: dict[str, Any]) -> str:
    if user and user.strip():
        return user.strip()
    configured = os.environ.get("CAP_USER_ID", "").strip()
    if configured:
        return configured
    publisher = config.get("publisher")
    username = publisher.get("username") if isinstance(publisher, dict) else None
    if isinstance(username, str) and username.strip():
        return username.strip()
    raise ValueError("no user selected; pass --user, set CAP_USER_ID, or log in with 'amcap login'")


def _config_path(data_dir: Path) -> Path:
    return data_dir / "cli-config.json"


def _read_config(data_dir: Path) -> dict[str, Any]:
    try:
        value = json.loads(_config_path(data_dir).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"could not read CLI config: {exc}") from exc
    return value if isinstance(value, dict) else {}


def _write_config(data_dir: Path, config: dict[str, Any]) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    destination = _config_path(data_dir)
    temporary = destination.with_suffix(".tmp")
    temporary.write_text(json.dumps(config, ensure_ascii=True, indent=2) + "\n", encoding="utf-8")
    if os.name != "nt":
        os.chmod(temporary, 0o600)
    os.replace(temporary, destination)
    if os.name != "nt":
        os.chmod(destination, 0o600)


def _registry_url(args: argparse.Namespace, config: dict[str, Any]) -> str:
    return (getattr(args, "registry_url", None) or config.get("registry_url") or os.environ.get("CAP_REGISTRY_URL") or "http://127.0.0.1:8765").rstrip("/")


def _request_json(url: str, *, method: str = "GET", body: dict[str, Any] | None = None, token: str | None = None) -> dict[str, Any]:
    headers = {"Accept": "application/json"}
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        with urlopen(Request(url, data=data, headers=headers, method=method), timeout=15) as response:
            payload = response.read(5 * 1024 * 1024 + 1)
        if len(payload) > 5 * 1024 * 1024:
            raise ValueError("registry response exceeds 5 MiB")
        value = json.loads(payload.decode("utf-8")) if payload else {}
    except HTTPError as exc:
        if exc.code == 401 and token:
            raise ValueError("authentication expired or was rejected; run 'amcap login' again") from exc
        try:
            payload = json.loads(exc.read(1024 * 1024).decode("utf-8"))
            detail = payload.get("error", {}).get("message", str(exc))
        except Exception:
            detail = str(exc)
        raise ValueError(str(detail)) from exc
    except (URLError, OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"registry request failed: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError("registry returned invalid JSON")
    return value


def _token(config: dict[str, Any]) -> str:
    value = config.get("access_token")
    if not isinstance(value, str) or not value:
        raise ValueError("authentication required; run 'amcap login' first")
    return value


def _emit(value: Any, *, as_json: bool, human: str | None = None) -> None:
    if as_json:
        print(json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2))
    elif human is not None:
        print(human)
    elif isinstance(value, (dict, list)):
        print(json.dumps(value, ensure_ascii=False, indent=2))
    else:
        print(value)


def _id_from_manifest(package_dir: Path) -> str:
    try:
        manifest = json.loads((package_dir / "capability.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"could not read capability manifest: {exc}") from exc
    capability_id = manifest.get("id") if isinstance(manifest, dict) else None
    if not isinstance(capability_id, str):
        raise ValueError("capability manifest has no valid id")
    return capability_id


def _install_metadata(registry_url: str, capability_id: str, version: str | None) -> dict[str, Any]:
    if version is None:
        details = _request_json(f"{registry_url}/v1/capabilities/{quote(capability_id, safe='')}?limit=100")
        versions = details.get("versions", [])
        active = [v for v in versions if isinstance(v, dict) and v.get("status") == "active"]
        if not active:
            raise ValueError("registry has no active version")
        version = active[0].get("version")
        if not isinstance(version, str):
            raise ValueError("registry returned invalid latest version metadata")
        return _request_json(
            f"{registry_url}/v1/capabilities/{quote(capability_id, safe='')}/versions/{quote(version, safe='')}"
        )
    return _request_json(
        f"{registry_url}/v1/capabilities/{quote(capability_id, safe='')}/versions/{quote(version, safe='')}"
    )


def _download_version(registry_url: str, capability_id: str, version: str, expected: dict[str, Any], data_dir: Path) -> Path:
    url = f"{registry_url}/v1/capabilities/{quote(capability_id, safe='')}/versions/{quote(version, safe='')}/download"
    try:
        with urlopen(Request(url, headers={"Accept": "application/vnd.capability+zip"}), timeout=30) as response:
            payload = response.read(300 * 1024 * 1024 + 1)
            advertised = response.headers.get("X-Content-SHA256", "")
    except (HTTPError, URLError, OSError) as exc:
        raise ValueError(f"registry package download failed: {exc}") from exc
    digest = hashlib.sha256(payload).hexdigest()
    if len(payload) > 300 * 1024 * 1024 or len(payload) != expected.get("size"):
        raise ValueError("downloaded package size did not match registry metadata")
    if digest != expected.get("sha256") or (advertised and advertised != digest):
        raise ValueError("downloaded package SHA-256 did not match registry metadata")
    staging = data_dir / "downloads"
    staging.mkdir(parents=True, exist_ok=True)
    file = tempfile.NamedTemporaryFile(prefix="install-", suffix=".cap", dir=staging, delete=False)
    try:
        file.write(payload)
        file.flush()
        os.fsync(file.fileno())
    finally:
        file.close()
    return Path(file.name)


def _parse_env_values(values: list[str]) -> dict[str, str]:
    result: dict[str, str] = {}
    for item in values:
        if "=" not in item:
            raise ValueError("environment entries must use KEY=VALUE; values are omitted from errors")
        key, value = item.split("=", 1)
        if not key or key in result:
            raise ValueError(f"environment key {key!r} is empty or repeated")
        result[key] = value
    return result


def _approve_permissions(args: argparse.Namespace, manifest: dict[str, Any]) -> tuple[str, ...]:
    requested = requested_permissions(manifest)
    if not requested:
        return ()
    if args.yes:
        return tuple(requested)
    if args.no_yes:
        return ()
    if not sys.stdin.isatty():
        return ()
    print("Capability requests these permissions:")
    for permission in requested:
        print(f"  {permission}")
    answer = input("Grant these permissions? [y/N] ").strip().casefold()
    return tuple(requested) if answer in {"y", "yes"} else ()


def _add_json(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--json", action="store_true", help="print machine-readable JSON")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="amcap", description="Create, publish, and operate AI capabilities")
    commands = parser.add_subparsers(dest="command", required=True)

    init = commands.add_parser("init", help="create a capability starter package")
    init.add_argument("name")
    init.add_argument("--id")
    init.add_argument("--dir", dest="output_dir", type=Path, help="output directory (default: ./<name>)")
    init.add_argument("--template", choices=("python-tool",), default="python-tool")
    init.add_argument("--force", action="store_true", help="replace an existing output directory")
    init.add_argument("--json", action="store_true")

    for name, help_text in (("validate", "statically validate a capability"), ("test", "validate and run package tests"), ("build", "validate and build a .cap archive")):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("directory")
        if name == "build":
            command.add_argument("--output")
        _add_json(command)

    register = commands.add_parser("register", help="register as a capability developer")
    register.add_argument("--username")
    register.add_argument("--display-name")
    register.add_argument("--data-dir", type=Path, default=_default_data_dir())
    register.add_argument("--registry-url")
    _add_json(register)
    login = commands.add_parser("login", help="log in to a registry")
    login.add_argument("--username")
    login.add_argument("--data-dir", type=Path, default=_default_data_dir())
    login.add_argument("--registry-url")
    _add_json(login)
    logout = commands.add_parser("logout", help="log out and revoke the saved registry session")
    logout.add_argument("--data-dir", type=Path, default=_default_data_dir())
    logout.add_argument("--registry-url")
    _add_json(logout)

    publish = commands.add_parser("publish", help="build and publish a capability package")
    publish.add_argument("directory")
    publish.add_argument("--data-dir", type=Path, default=_default_data_dir())
    publish.add_argument("--registry-url")
    _add_json(publish)
    search = commands.add_parser("search", help="search registry capabilities")
    search.add_argument("query")
    search.add_argument("--data-dir", type=Path, default=_default_data_dir())
    search.add_argument("--registry-url")
    _add_json(search)
    inspect = commands.add_parser("inspect", help="inspect a capability in the registry")
    inspect.add_argument("name")
    inspect.add_argument("--data-dir", type=Path, default=_default_data_dir())
    inspect.add_argument("--registry-url")
    _add_json(inspect)

    whoami = commands.add_parser("whoami", help="show the logged-in developer and their capabilities")
    whoami.add_argument("--data-dir", type=Path, default=_default_data_dir())
    whoami.add_argument("--registry-url")
    _add_json(whoami)

    install = commands.add_parser("install", help="install a capability for one user")
    install.add_argument("name")
    install.add_argument("--user")
    install.add_argument("--env", action="append", default=[], metavar="KEY=VALUE")
    install.add_argument("--version")
    install.add_argument("--archive", help="install this local .cap archive while offline")
    install.add_argument("--dry-run", action="store_true")
    confirmation = install.add_mutually_exclusive_group()
    confirmation.add_argument("--yes", action="store_true")
    confirmation.add_argument("--no-yes", action="store_true")
    install.add_argument("--allow-yanked", action="store_true")
    install.add_argument("--data-dir", type=Path, default=_default_data_dir())
    install.add_argument("--registry-url")
    _add_json(install)

    upgrade = commands.add_parser("upgrade", help="upgrade an installed capability to the latest registry version")
    upgrade.add_argument("name")
    upgrade.add_argument("--user")
    upgrade.add_argument("--env", action="append", default=[], metavar="KEY=VALUE")
    upgrade.add_argument("--dry-run", action="store_true")
    upgrade_confirmation = upgrade.add_mutually_exclusive_group()
    upgrade_confirmation.add_argument("--yes", action="store_true")
    upgrade_confirmation.add_argument("--no-yes", action="store_true")
    upgrade.add_argument("--data-dir", type=Path, default=_default_data_dir())
    upgrade.add_argument("--registry-url")
    upgrade.set_defaults(archive=None, allow_yanked=False, version=None)
    _add_json(upgrade)

    listing = commands.add_parser("list", help="list one user's installed capabilities")
    listing.add_argument("--user")
    listing.add_argument("--data-dir", type=Path, default=_default_data_dir())
    _add_json(listing)
    uninstall = commands.add_parser("uninstall", help="remove one user's installed capability")
    uninstall.add_argument("name")
    uninstall.add_argument("--user")
    uninstall.add_argument("--data-dir", type=Path, default=_default_data_dir())
    _add_json(uninstall)

    env = commands.add_parser("env", help="manage encrypted per-user environment values")
    env_commands = env.add_subparsers(dest="env_command", required=True)
    env_set = env_commands.add_parser("set")
    env_set.add_argument("assignment", metavar="KEY=VALUE")
    env_set.add_argument("--user")
    env_set.add_argument("--data-dir", type=Path, default=_default_data_dir())
    _add_json(env_set)
    env_list = env_commands.add_parser("list")
    env_list.add_argument("--user")
    env_list.add_argument("--data-dir", type=Path, default=_default_data_dir())
    _add_json(env_list)
    env_delete = env_commands.add_parser("delete")
    env_delete.add_argument("key")
    env_delete.add_argument("--user")
    env_delete.add_argument("--data-dir", type=Path, default=_default_data_dir())
    _add_json(env_delete)
    env_default_set = env_commands.add_parser("default-set", help="store an encrypted local default for one capability")
    env_default_set.add_argument("capability_id")
    env_default_set.add_argument("assignment", metavar="KEY=VALUE")
    env_default_set.add_argument("--data-dir", type=Path, default=_default_data_dir())
    _add_json(env_default_set)
    env_default_list = env_commands.add_parser("default-list", help="list local default secret names for one capability")
    env_default_list.add_argument("capability_id")
    env_default_list.add_argument("--data-dir", type=Path, default=_default_data_dir())
    _add_json(env_default_list)
    env_default_delete = env_commands.add_parser("default-delete", help="delete an encrypted local default")
    env_default_delete.add_argument("capability_id")
    env_default_delete.add_argument("key")
    env_default_delete.add_argument("--data-dir", type=Path, default=_default_data_dir())
    _add_json(env_default_delete)

    mcp = commands.add_parser("mcp", help="serve or inspect the local MCP endpoint")
    mcp_commands = mcp.add_subparsers(dest="mcp_command", required=True)
    mcp_serve = mcp_commands.add_parser("serve")
    mcp_serve.add_argument("--transport", choices=("stdio",), default="stdio")
    mcp_serve.add_argument("--user", required=True)
    mcp_serve.add_argument("--data-dir", type=Path, default=_default_data_dir())
    _add_json(mcp_serve)
    mcp_status = mcp_commands.add_parser("status")
    mcp_status.add_argument("--user", required=True)
    mcp_status.add_argument("--data-dir", type=Path, default=_default_data_dir())
    _add_json(mcp_status)

    doctor = commands.add_parser("doctor", help="check the local capability installation")
    doctor.add_argument("--data-dir", type=Path, default=_default_data_dir())
    doctor.add_argument("--registry-url")
    _add_json(doctor)

    return parser


def _run(args: argparse.Namespace) -> int:
    if args.command == "init":
        slug = re.sub(r"[^a-z0-9]+", "-", args.name.casefold()).strip("-")
        if not slug:
            raise ValueError("name must contain at least one ASCII letter or digit")
        capability_id = args.id or slug
        if not re.fullmatch(r"[a-z0-9]+(?:[.-][a-z0-9]+)*", capability_id):
            raise ValueError("capability id must be lowercase ASCII segments separated by dots or hyphens")
        destination = args.output_dir or Path.cwd() / slug
        if os.path.lexists(destination) and not args.force:
            raise ValueError(f"destination already exists: {destination}")
        if os.path.lexists(destination):
            if destination.is_symlink():
                raise ValueError(f"refusing to replace symlink destination: {destination}")
            if destination.is_dir():
                shutil.rmtree(destination)
            else:
                destination.unlink()
        (destination / "skills" / "default").mkdir(parents=True)
        (destination / "src").mkdir(parents=True)
        (destination / "tests").mkdir(parents=True)
        tool_description = f"Run the {args.name} capability tool."
        message = f"hello from {args.name}"
        manifest = {
            "format_version": "1.0", "id": capability_id, "name": args.name, "version": "0.1.0",
            "description": f"A Python tool capability named {args.name}.", "license": "MIT",
            "skills": [{"name": "default", "description": f"Instructions for using the {args.name} capability.", "path": "skills/default/SKILL.md"}],
            "tools": [{"name": "run", "description": tool_description, "implementation": "src/tool.py:run", "input_schema": {"type": "object", "properties": {"message": {"type": "string", "description": "Optional message to include in the result."}}, "additionalProperties": False}}],
            "runtime": {"python": ">=3.10,<4", "dependencies": []},
            "permissions": {"filesystem": {"read": [], "write": []}, "network": {"connect": []}, "process": {"execute": []}, "environment": {"read": []}},
            "environment_defaults": {}, "end_user_requirements": [],
        }
        (destination / "capability.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        (destination / "README.md").write_text(
            f"# {args.name}\n\nA starter capability created with amcap init.\n\n"
            "Edit src/tool.py, update the tool schema and description in capability.json, "
            "and add or change tests under tests/.\n",
            encoding="utf-8",
        )
        (destination / "skills" / "default" / "SKILL.md").write_text(
            f"# Using {args.name}\n\nCall the run tool with an optional message string. "
            "The tool returns a JSON object with a message and the supplied input.\n",
            encoding="utf-8",
        )
        (destination / "src" / "tool.py").write_text(
            f"def run(**args):\n"
            f"    \"\"\"Return a JSON-serializable result for the supplied inputs.\"\"\"\n"
            f"    return {{\"message\": args.get(\"message\", {message!r}), \"input\": args}}\n",
            encoding="utf-8",
        )
        (destination / "tests" / "test_tool.py").write_text(
            "import json\nimport unittest\n\nfrom src.tool import run\n\n\n"
            "class TestRun(unittest.TestCase):\n"
            "    def test_returns_json_serializable_result(self):\n"
            f"        result = run(message={message!r})\n"
            f"        self.assertEqual(result, {{\"message\": {message!r}, \"input\": {{\"message\": {message!r}}}}})\n"
            "        json.dumps(result)\n",
            encoding="utf-8",
        )
        _emit({"directory": str(destination), "capability_id": capability_id, "template": args.template}, as_json=args.json, human=f"Created {destination}")
        return 0

    if args.command == "validate":
        issues = validate_package(args.directory)
        result = {"valid": not issues, "issues": [{"path": i.path, "message": i.message} for i in issues]}
        _emit(result, as_json=args.json, human="package is valid" if not issues else "package validation failed")
        return 1 if issues else 0

    if args.command == "test":
        issues = validate_package(args.directory)
        if issues:
            _emit({"valid": False, "issues": [str(i) for i in issues], "tests": "not-run"}, as_json=args.json, human="package validation failed")
            return 1
        tests_dir = Path(args.directory) / "tests"
        if not tests_dir.is_dir() or not any(tests_dir.glob("test*.py")):
            _emit({"valid": True, "tests": "none"}, as_json=args.json, human="package is valid; no package tests found")
            return 0
        if importlib.util.find_spec("pytest") is not None:
            command = [sys.executable, "-m", "pytest", "-q", "tests"]
        else:
            runner = (
                "import inspect, runpy, sys, unittest\n"
                "namespace = runpy.run_path('tests/test_tool.py')\n"
                "suite = unittest.TestSuite()\n"
                "loader = unittest.TestLoader()\n"
                "for name, value in namespace.items():\n"
                "    if inspect.isclass(value) and issubclass(value, unittest.TestCase) and value is not unittest.TestCase:\n"
                "        suite.addTests(loader.loadTestsFromTestCase(value))\n"
                "    elif name.startswith('test_') and callable(value):\n"
                "        if inspect.signature(value).parameters:\n"
                "            raise RuntimeError(f'{name} uses fixtures; install pytest to run this test')\n"
                "        suite.addTest(unittest.FunctionTestCase(value, description=name))\n"
                "result = unittest.TextTestRunner(verbosity=2).run(suite)\n"
                "sys.exit(0 if result.wasSuccessful() else 1)\n"
            )
            command = [sys.executable, "-c", runner]
        result = subprocess.run(command, cwd=args.directory, check=False)
        _emit({"valid": True, "tests": "passed" if result.returncode == 0 else "failed", "return_code": result.returncode}, as_json=args.json)
        return result.returncode

    if args.command == "build":
        source = Path(args.directory)
        output = Path(args.output) if args.output else Path.cwd() / f"{source.name}.cap"
        result = pack_package(source, output)
        _emit({"archive": str(result), "capability_id": _id_from_manifest(source)}, as_json=args.json, human=f"Built {result}")
        return 0

    data_dir = getattr(args, "data_dir", _default_data_dir())
    config = _read_config(data_dir)
    if args.command in {"install", "list", "uninstall", "env"}:
        args.user = _resolve_user(getattr(args, "user", None), config)
    registry_url = _registry_url(args, config)
    if args.command == "register":
        username = args.username or input("Developer username: ").strip()
        display_name = args.display_name or input("Publisher display name: ").strip()
        password = getpass.getpass("Password (12+ characters): ")
        result = _request_json(registry_url + "/v1/publishers/register", method="POST", body={"username": username, "display_name": display_name, "password": password})
        config["registry_url"] = registry_url
        _write_config(data_dir, config)
        _emit(result, as_json=args.json)
        return 0
    if args.command == "login":
        username = args.username or input("Developer username: ").strip()
        password = getpass.getpass("Password: ")
        result = _request_json(registry_url + "/v1/sessions", method="POST", body={"username": username, "password": password})
        config.update({"registry_url": registry_url, "access_token": result["access_token"], "publisher": result["publisher"]})
        _write_config(data_dir, config)
        result.pop("access_token", None)
        _emit(result, as_json=args.json, human=f"Logged in as {username}")
        return 0
    if args.command == "logout":
        token = config.get("access_token")
        if token:
            try:
                request = Request(registry_url + "/v1/sessions/revoke", data=b"", headers={"Authorization": f"Bearer {token}"}, method="POST")
                with urlopen(request, timeout=15):
                    pass
            except (HTTPError, URLError, OSError) as exc:
                raise ValueError(f"registry logout failed: {exc}") from exc
        config.pop("access_token", None)
        config.pop("publisher", None)
        _write_config(data_dir, config)
        _emit({"logged_out": True}, as_json=args.json, human="Logged out")
        return 0
    if args.command == "whoami":
        token = _token(config)
        publisher = config.get("publisher")
        if not isinstance(publisher, dict) or not isinstance(publisher.get("username"), str):
            raise ValueError("saved login has no developer identity; run 'amcap login' again")
        username = publisher["username"]
        published = _request_json(
            f"{registry_url}/v1/capabilities?{urlencode({'publisher': username, 'limit': 100})}"
        ).get("items", [])
        runtime = CapabilityRuntime(data_dir / "runtime")
        installed = runtime.list_installed(username)
        result = {
            "user": {
                "id": publisher.get("id"),
                "username": username,
                "display_name": publisher.get("display_name", username),
            },
            "published_capabilities": published,
            "installed_capabilities": [
                {"id": item["id"], "name": item["name"], "version": item["version"]}
                for item in installed
            ],
        }
        # A saved token is required for this account view; use it on an authenticated
        # registry request so expired or revoked sessions receive a useful login hint.
        _request_json(registry_url + "/v1/audit?limit=1", token=token)
        _emit(
            result,
            as_json=args.json,
            human=(
                f"Developer: {username} ({result['user']['display_name']})\n"
                f"Published capabilities: {len(published)}\n"
                + ("\n".join(f"  {item.get('id')} {item.get('latest_version')} — {item.get('name')}" for item in published) or "  None")
                + f"\nInstalled capabilities: {len(installed)}\n"
                + ("\n".join(f"  {item['id']} {item['version']} — {item['name']}" for item in installed) or "  None")
            ),
        )
        return 0
    if args.command == "publish":
        capability_id = _id_from_manifest(Path(args.directory))
        token = _token(config)
        with tempfile.TemporaryDirectory(prefix="cap-publish-") as temp:
            archive = pack_package(args.directory, Path(temp) / "package.cap")
            body = archive.read_bytes()
        url = f"{registry_url}/v1/capabilities/{quote(capability_id, safe='')}/versions"
        request = Request(url, data=body, headers={"Authorization": f"Bearer {token}", "Content-Type": "application/vnd.capability+zip", "Accept": "application/json"}, method="POST")
        try:
            with urlopen(request, timeout=60) as response:
                result = json.loads(response.read(1024 * 1024).decode("utf-8"))
        except HTTPError as exc:
            if exc.code == 401:
                raise ValueError("authentication expired or was rejected; run 'amcap login' again") from exc
            raise ValueError(f"publish failed: {exc}") from exc
        except (URLError, OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"publish failed: {exc}") from exc
        _emit(result, as_json=args.json)
        return 0
    if args.command == "search":
        result = _request_json(f"{registry_url}/v1/capabilities?{urlencode({'q': args.query})}")
        _emit(result, as_json=args.json)
        return 0
    if args.command == "inspect":
        result = _request_json(f"{registry_url}/v1/capabilities/{quote(args.name, safe='')}")
        _emit(result, as_json=args.json)
        return 0

    if args.command in {"install", "upgrade", "list", "uninstall", "env", "mcp", "doctor"}:
        runtime = CapabilityRuntime(data_dir / "runtime")
    if args.command == "upgrade":
        if not any(item["id"] == args.name for item in runtime.list_installed(args.user)):
            raise ValueError(f"{args.name!r} is not installed for {args.user}; use amcap install first")
        args.command = "install"
    if args.command == "install":
        env_values = _parse_env_values(args.env)
        temporary: Path | None = None
        manifest: dict[str, Any]
        if args.archive:
            package_dir = Path(args.archive)
            if args.dry_run:
                from .archive import extract_package
                with tempfile.TemporaryDirectory(prefix="cap-dryrun-") as temp:
                    extracted = extract_package(args.archive, Path(temp) / "package")
                    manifest = json.loads((extracted / "capability.json").read_text(encoding="utf-8"))
            else:
                from .archive import extract_package
                with tempfile.TemporaryDirectory(prefix="cap-install-meta-") as temp:
                    extracted = extract_package(args.archive, Path(temp) / "package")
                    manifest = json.loads((extracted / "capability.json").read_text(encoding="utf-8"))
        else:
            metadata = _install_metadata(registry_url, args.name, args.version)
            status = metadata.get("status")
            if status == "yanked" and not args.allow_yanked:
                raise ValueError("requested version is yanked; pass --allow-yanked to install it explicitly")
            if status not in {"active", "deprecated", "yanked"}:
                raise ValueError(f"registry version cannot be installed (status: {status})")
            manifest = metadata.get("manifest", {})
            if args.dry_run:
                _emit({"dry_run": True, "id": args.name, "version": metadata.get("version"), "status": status, "permissions": requested_permissions(manifest) if isinstance(manifest, dict) else [], "environment": list((manifest.get("environment_defaults") or {}).keys()) if isinstance(manifest, dict) else [], "dependencies": manifest.get("runtime", {}).get("dependencies", []) if isinstance(manifest, dict) else [], "end_user_requirements": manifest.get("end_user_requirements", []) if isinstance(manifest, dict) else []}, as_json=args.json)
                return 0
            temporary = _download_version(registry_url, args.name, metadata["version"], metadata, data_dir)
            package_dir = temporary
        if args.dry_run:
            _emit({"dry_run": True, "id": manifest.get("id"), "version": manifest.get("version"), "permissions": requested_permissions(manifest), "environment": list(manifest.get("environment_defaults", {}).keys())}, as_json=args.json)
            return 0
        capability_id = manifest.get("id")
        if not isinstance(capability_id, str):
            if temporary is not None:
                temporary.unlink(missing_ok=True)
            raise ValueError("capability manifest has no id")
        if args.archive and capability_id != args.name:
            raise ValueError(f"archive capability id {capability_id!r} does not match requested name {args.name!r}")
        scopes = _approve_permissions(args, manifest)
        requested = set(requested_permissions(manifest))
        allowed_env = {
            permission.split(":", 1)[1]
            for permission in scopes
            if permission.startswith("environment.read:") and permission in requested
        }
        disallowed_env = sorted(set(env_values) - allowed_env)
        if disallowed_env:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
            raise ValueError("--env keys must have explicitly granted environment.read permissions: " + ", ".join(disallowed_env))
        try:
            manager = CapabilityManager(runtime, args.user, mode="auto", registry_url=registry_url)
            result = manager.install(
                capability_id,
                archive_path=package_dir,
                approved_permissions=scopes,
                acknowledge_escalation=args.yes,
            )
            for key, value in env_values.items():
                runtime.set_user_environment(args.user, key, value)
            result["environment_keys_set"] = sorted(env_values)
            _emit(result, as_json=args.json)
            return 0
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    if args.command == "list":
        values = runtime.list_installed(args.user)
        result = [{"id": item["id"], "name": item["name"], "version": item["version"], "requested_permissions": item["requested_permissions"], "granted_permissions": item["granted_permissions"]} for item in values]
        _emit(result, as_json=args.json, human="\n".join(f"{item['id']} {item['version']} — {item['name']}" for item in result) if result else "No installed capabilities")
        return 0
    if args.command == "uninstall":
        _emit(runtime.uninstall(args.user, args.name), as_json=args.json, human=f"Uninstalled {args.name} for {args.user}")
        return 0
    if args.command == "env":
        if args.env_command == "set":
            values = _parse_env_values([args.assignment])
            key, value = next(iter(values.items()))
            runtime.set_user_environment(args.user, key, value)
            result = {"key": key, "stored": True}
        elif args.env_command == "list":
            result = {"keys": runtime.list_user_environment(args.user)}
        elif args.env_command == "delete":
            runtime.delete_user_environment(args.user, args.key)
            result = {"key": args.key, "deleted": True}
        elif args.env_command == "default-set":
            values = _parse_env_values([args.assignment])
            key, value = next(iter(values.items()))
            runtime.set_local_default_secret(args.capability_id, key, value)
            result = {"capability_id": args.capability_id, "key": key, "stored": True}
        elif args.env_command == "default-list":
            result = {"capability_id": args.capability_id, "keys": runtime.list_local_default_secrets(args.capability_id)}
        else:
            runtime.delete_local_default_secret(args.capability_id, args.key)
            result = {"capability_id": args.capability_id, "key": args.key, "deleted": True}
        _emit(result, as_json=args.json)
        return 0
    if args.command == "mcp":
        if args.mcp_command == "serve":
            LocalMCPServer(CapabilityManager(runtime, args.user, mode="manual")).serve()
            return 0
        result = {"status": "ready", "transport": "stdio", "user": args.user, "installed_count": len(runtime.list_installed(args.user))}
        _emit(result, as_json=args.json)
        return 0
    if args.command == "doctor":
        result = {"python": sys.version.split()[0], "python_ok": sys.version_info >= (3, 10), "data_dir": str(data_dir), "data_dir_writable": os.access(data_dir, os.W_OK) if data_dir.exists() else os.access(data_dir.parent, os.W_OK), "executor": type(runtime.executor).__name__, "secret_protector": type(runtime.secret_protector).__name__ if runtime.secret_protector else None}
        result["registry"] = None
        try:
            result["registry"] = _request_json(registry_url + "/v1/health").get("status")
        except ValueError as exc:
            result["registry_error"] = str(exc)
        result["ok"] = result["python_ok"] and result["data_dir_writable"]
        _emit(result, as_json=args.json)
        return 0 if result["ok"] else 1
    raise ValueError(f"unsupported command {args.command}")


def main() -> int:
    _load_project_defaults()
    parser = _build_parser()
    args = parser.parse_args()
    try:
        return _run(args)
    except (ValueError, RuntimePolicyError, PackageError, RegistryError, OSError, KeyError) as exc:
        if getattr(args, "json", False):
            print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        else:
            print(f"amcap: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

