import io
import json
import sys
import threading
from pathlib import Path

from capability_system import Registry
from capability_system import cap_cli
from capability_system.registry_http import RegistryHTTPServer


class IdentityProtector:
    def protect(self, plaintext: bytes, entropy: bytes) -> bytes:
        return b"test:" + entropy + b":" + plaintext

    def unprotect(self, ciphertext: bytes, entropy: bytes) -> bytes:
        prefix = b"test:" + entropy + b":"
        assert ciphertext.startswith(prefix)
        return ciphertext[len(prefix):]


def invoke(monkeypatch, argv: list[str]) -> int:
    monkeypatch.setattr(sys, "argv", ["cap", *argv])
    return cap_cli.main()


def test_env_parse_errors_do_not_echo_secret_values() -> None:
    import pytest

    hidden_value = "hidden-secret-value"
    with pytest.raises(ValueError) as raised:
        cap_cli._parse_env_values([hidden_value])
    assert hidden_value not in str(raised.value)


def test_cli_json_and_error_contracts_are_consistent(tmp_path: Path, monkeypatch, capsys) -> None:
    """Exercise management command JSON envelopes, auth failures, and common bad inputs."""
    import pytest

    monkeypatch.chdir(tmp_path)
    data_dir = tmp_path / "operator-data"
    monkeypatch.setenv("CAP_USER_ID", "cli-user")
    monkeypatch.setattr(
        cap_cli,
        "CapabilityRuntime",
        lambda path: __import__("capability_system").CapabilityRuntime(
            path, secret_protector=IdentityProtector()
        ),
    )

    # Authenticated registry actions must fail with a JSON error, never a traceback
    # or an interactive prompt, when there is no saved publisher session.
    assert invoke(monkeypatch, ["init", "auth fixture", "--dir", str(tmp_path / "auth-fixture"), "--json"]) == 0
    capsys.readouterr()
    auth_cases = [
        ["publish", str(tmp_path / "auth-fixture"), "--data-dir", str(data_dir), "--json"],
        ["whoami", "--data-dir", str(data_dir), "--json"],
    ]
    for argv in auth_cases:
        assert invoke(monkeypatch, argv) == 1
        payload = json.loads(capsys.readouterr().out)
        assert isinstance(payload.get("error"), str)
        assert "login" in payload["error"].casefold()

    # Registry outages are reported as machine-readable errors for discovery and
    # install, while local commands remain usable without a registry connection.
    unavailable = "http://127.0.0.1:1"
    network_cases = [
        ["search", "anything", "--registry-url", unavailable, "--data-dir", str(data_dir), "--json"],
        ["inspect", "org.example.missing", "--registry-url", unavailable, "--data-dir", str(data_dir), "--json"],
        ["install", "org.example.missing", "--user", "cli-user", "--registry-url", unavailable, "--data-dir", str(data_dir), "--json"],
    ]
    for argv in network_cases:
        assert invoke(monkeypatch, argv) == 1
        payload = json.loads(capsys.readouterr().out)
        assert isinstance(payload.get("error"), str)
        assert "registry" in payload["error"].casefold()

    # Malformed values and mutually exclusive switches should return clean errors.
    for assignment in ("NO_EQUALS", "=empty-key", "BAD KEY=value"):
        assert invoke(
            monkeypatch,
            ["env", "set", assignment, "--user", "cli-user", "--data-dir", str(data_dir), "--json"],
        ) == 1
        payload = json.loads(capsys.readouterr().out)
        assert isinstance(payload.get("error"), str)
    with pytest.raises(SystemExit) as raised:
        invoke(
            monkeypatch,
            ["install", "org.example.missing", "--user", "cli-user", "--yes", "--no-yes", "--json"],
        )
    assert raised.value.code == 2
    assert "not allowed with argument" in capsys.readouterr().err

    # Windows drive and UNC-shaped inputs must be handled as ordinary invalid
    # package paths, without escaping the JSON error contract or raising internally.
    for windows_path in (r"Z:\amcap\missing-capability", r"\\server\share\missing-capability"):
        assert invoke(monkeypatch, ["validate", windows_path, "--json"]) == 1
        payload = json.loads(capsys.readouterr().out)
        assert payload["valid"] is False
        assert isinstance(payload["issues"], list) and payload["issues"]


def test_management_commands_emit_parseable_json_in_table(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.chdir(tmp_path)
    data_dir = tmp_path / "json-data"
    monkeypatch.setenv("CAP_USER_ID", "json-user")
    monkeypatch.setattr(cap_cli.getpass, "getpass", lambda _prompt="": "temporary-test-password")
    monkeypatch.setattr(
        cap_cli,
        "CapabilityRuntime",
        lambda path: __import__("capability_system").CapabilityRuntime(
            path, secret_protector=IdentityProtector()
        ),
    )
    package = tmp_path / "json-cap"
    assert invoke(monkeypatch, ["init", "json cap", "--dir", str(package), "--json"]) == 0
    json.loads(capsys.readouterr().out)

    cases = [
        (["validate", str(package), "--json"], 0),
        (["test", str(package), "--json"], 0),
        (["build", str(package), "--output", str(tmp_path / "json-cap.cap"), "--json"], 0),
        (["list", "--data-dir", str(data_dir), "--json"], 0),
        (["env", "set", "VALUE=private", "--data-dir", str(data_dir), "--json"], 0),
        (["env", "list", "--data-dir", str(data_dir), "--json"], 0),
        (["env", "delete", "VALUE", "--data-dir", str(data_dir), "--json"], 0),
        (["env", "default-set", "org.example.json", "TOKEN=private", "--data-dir", str(data_dir), "--json"], 0),
        (["env", "default-list", "org.example.json", "--data-dir", str(data_dir), "--json"], 0),
        (["env", "default-delete", "org.example.json", "TOKEN", "--data-dir", str(data_dir), "--json"], 0),
        (["mcp", "status", "--user", "json-user", "--data-dir", str(data_dir), "--json"], 0),
        (["doctor", "--data-dir", str(data_dir), "--registry-url", "http://127.0.0.1:1", "--json"], 0),
        (["uninstall", "org.example.missing", "--data-dir", str(data_dir), "--json"], 1),
        (["register", "--username", "json-user", "--display-name", "JSON User", "--registry-url", "http://127.0.0.1:1", "--data-dir", str(data_dir), "--json"], 1),
        (["login", "--username", "json-user", "--registry-url", "http://127.0.0.1:1", "--data-dir", str(data_dir), "--json"], 1),
        (["logout", "--registry-url", "http://127.0.0.1:1", "--data-dir", str(data_dir), "--json"], 0),
    ]
    for argv, expected_code in cases:
        assert invoke(monkeypatch, argv) == expected_code, argv
        output = capsys.readouterr().out
        parsed = json.loads(output)
        assert isinstance(parsed, (dict, list)), argv
        if expected_code:
            assert isinstance(parsed, dict) and isinstance(parsed.get("error"), str), argv

    # Invalid command values also keep a JSON error object and do not disclose
    # the supplied secret value.
    hidden = "table-secret-not-for-output"
    assert invoke(
        monkeypatch,
        ["env", "set", hidden, "--data-dir", str(data_dir), "--json"],
    ) == 1
    output = capsys.readouterr().out
    assert isinstance(json.loads(output).get("error"), str)
    assert hidden not in output


def test_cli_test_runs_plain_pytest_functions_without_pytest(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.chdir(tmp_path)
    assert invoke(monkeypatch, ["init", "CLI Fallback", "--json"]) == 0
    capsys.readouterr()
    package = tmp_path / "cli-fallback"
    (package / "tests" / "test_tool.py").write_text(
        "def test_plain_assertion():\n    assert 2 + 2 == 4\n", encoding="utf-8"
    )
    monkeypatch.setattr(cap_cli.importlib.util, "find_spec", lambda _name: None)

    assert invoke(monkeypatch, ["test", str(package), "--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["tests"] == "passed"


def test_cap_author_registry_install_env_mcp_and_diagnostics(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.chdir(tmp_path)
    registry = Registry(tmp_path / "registry.sqlite3", tmp_path / "registry-storage")
    server = RegistryHTTPServer(("127.0.0.1", 0), registry)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    data_dir = tmp_path / "cli-data"
    monkeypatch.setattr(cap_cli, "CapabilityRuntime", lambda path: __import__("capability_system").CapabilityRuntime(path, secret_protector=IdentityProtector()))
    monkeypatch.setattr(cap_cli.getpass, "getpass", lambda _prompt="": "long-test-password-123")
    try:
        assert invoke(monkeypatch, ["init", "Echo Service", "--json"]) == 0
        assert json.loads(capsys.readouterr().out)["capability_id"] == "echo-service"
        package = Path("echo-service").resolve()
        manifest_path = package / "capability.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["permissions"]["environment"]["read"] = ["API_TOKEN"]
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

        assert invoke(monkeypatch, ["validate", str(package), "--json"]) == 0
        assert json.loads(capsys.readouterr().out)["valid"] is True
        assert invoke(monkeypatch, ["test", str(package), "--json"]) == 0
        assert json.loads(capsys.readouterr().out)["tests"] == "passed"
        assert invoke(monkeypatch, ["build", str(package), "--output", str(tmp_path / "echo.cap"), "--json"]) == 0
        assert (tmp_path / "echo.cap").is_file()
        capsys.readouterr()

        registry_url = f"http://127.0.0.1:{server.server_port}"
        common = ["--data-dir", str(data_dir), "--registry-url", registry_url, "--json"]
        assert invoke(monkeypatch, ["register", "--username", "cli-publisher", "--display-name", "CLI Publisher", *common]) == 0
        capsys.readouterr()
        assert invoke(monkeypatch, ["login", "--username", "cli-publisher", *common]) == 0
        assert "access_token" not in json.loads(capsys.readouterr().out)
        assert invoke(monkeypatch, ["publish", str(package), *common]) == 0
        assert json.loads(capsys.readouterr().out)["version"] == "0.1.0"
        assert invoke(monkeypatch, ["search", "echo", *common]) == 0
        assert json.loads(capsys.readouterr().out)["items"][0]["id"] == "echo-service"
        assert invoke(monkeypatch, ["inspect", "echo-service", *common]) == 0
        assert json.loads(capsys.readouterr().out)["id"] == "echo-service"

        assert invoke(monkeypatch, ["whoami", *common]) == 0
        identity = json.loads(capsys.readouterr().out)
        assert identity["user"]["username"] == "cli-publisher"
        assert [item["id"] for item in identity["published_capabilities"]] == ["echo-service"]
        assert identity["installed_capabilities"] == []
        human_common = ["--data-dir", str(data_dir), "--registry-url", registry_url]
        assert invoke(monkeypatch, ["whoami", *human_common]) == 0
        assert "Developer: cli-publisher" in capsys.readouterr().out

        config = json.loads((data_dir / "cli-config.json").read_text(encoding="utf-8"))
        publisher = registry.authenticate(config["access_token"])
        registry.change_version_status(publisher["id"], "echo-service", "0.1.0", "yanked", "exercise allow-yanked")

        install = ["install", "echo-service", "--user", "alice", "--data-dir", str(data_dir), "--registry-url", registry_url]
        assert invoke(monkeypatch, [*install, "--version", "0.1.0", "--dry-run", "--json"]) == 1
        assert "yanked" in json.loads(capsys.readouterr().out)["error"]
        assert invoke(monkeypatch, [*install, "--version", "0.1.0", "--allow-yanked", "--dry-run", "--json"]) == 0
        assert json.loads(capsys.readouterr().out)["dry_run"] is True
        assert invoke(monkeypatch, [*install, "--version", "0.1.0", "--allow-yanked", "--yes", "--env", "API_TOKEN=secret-value", "--json"]) == 0
        assert json.loads(capsys.readouterr().out)["environment_keys_set"] == ["API_TOKEN"]
        assert invoke(monkeypatch, ["install", "echo-service", "--archive", str(tmp_path / "echo.cap"), "--user", "bob", "--no-yes", "--data-dir", str(data_dir), "--json"]) == 0
        bob_install = json.loads(capsys.readouterr().out)
        assert bob_install["granted_permissions"] == []
        assert invoke(monkeypatch, ["list", "--user", "alice", "--data-dir", str(data_dir), "--json"]) == 0
        assert json.loads(capsys.readouterr().out)[0]["id"] == "echo-service"
        assert invoke(monkeypatch, ["install", "echo-service", "--version", "0.1.0", "--allow-yanked", "--yes", *common]) == 0
        capsys.readouterr()
        assert invoke(monkeypatch, ["whoami", *common]) == 0
        identity = json.loads(capsys.readouterr().out)
        assert [item["id"] for item in identity["installed_capabilities"]] == ["echo-service"]

        cli_secret = "CLI_PRIVATE_VALUE"
        assert invoke(monkeypatch, ["env", "set", f"SECOND={cli_secret}", "--user", "alice", "--data-dir", str(data_dir), "--json"]) == 0
        set_output = capsys.readouterr().out
        assert json.loads(set_output)["stored"] is True
        assert cli_secret not in set_output
        assert invoke(monkeypatch, ["env", "list", "--user", "alice", "--data-dir", str(data_dir), "--json"]) == 0
        list_output = capsys.readouterr().out
        assert json.loads(list_output)["keys"] == ["API_TOKEN", "SECOND"]
        assert cli_secret not in list_output
        local_default = "CLI_LOCAL_DEFAULT_PRIVATE"
        assert invoke(monkeypatch, ["env", "default-set", "echo-service", f"API_TOKEN={local_default}", "--data-dir", str(data_dir), "--json"]) == 0
        default_set_output = capsys.readouterr().out
        assert json.loads(default_set_output)["stored"] is True
        assert local_default not in default_set_output
        assert invoke(monkeypatch, ["env", "default-list", "echo-service", "--data-dir", str(data_dir), "--json"]) == 0
        default_list_output = capsys.readouterr().out
        assert json.loads(default_list_output)["keys"] == ["API_TOKEN"]
        assert local_default not in default_list_output
        assert invoke(monkeypatch, ["env", "default-delete", "echo-service", "API_TOKEN", "--data-dir", str(data_dir), "--json"]) == 0
        assert local_default not in capsys.readouterr().out
        assert invoke(monkeypatch, ["env", "delete", "SECOND", "--user", "alice", "--data-dir", str(data_dir), "--json"]) == 0
        assert json.loads(capsys.readouterr().out)["deleted"] is True

        assert invoke(monkeypatch, ["mcp", "status", "--user", "alice", "--data-dir", str(data_dir), "--json"]) == 0
        assert json.loads(capsys.readouterr().out)["status"] == "ready"
        monkeypatch.setattr(sys, "stdin", io.StringIO('{"jsonrpc":"2.0","id":1,"method":"tools/list"}\n'))
        assert invoke(monkeypatch, ["mcp", "serve", "--transport", "stdio", "--user", "alice", "--data-dir", str(data_dir)]) == 0
        assert json.loads(capsys.readouterr().out)["result"]["tools"]
        assert invoke(monkeypatch, ["doctor", "--data-dir", str(data_dir), "--registry-url", registry_url, "--json"]) == 0
        assert json.loads(capsys.readouterr().out)["registry"] == "ok"
        assert invoke(monkeypatch, ["uninstall", "echo-service", "--user", "alice", "--data-dir", str(data_dir), "--json"]) == 0
        assert json.loads(capsys.readouterr().out)["uninstalled"] is True
        assert invoke(monkeypatch, ["logout", *common]) == 0
        assert json.loads(capsys.readouterr().out)["logged_out"] is True
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

