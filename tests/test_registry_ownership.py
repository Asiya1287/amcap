import json
import sys
import threading
from pathlib import Path

import pytest

from capability_system import Registry
from capability_system.registry import RegistryError
from capability_system import cap_cli
from capability_system import CapabilityManager
from capability_system.registry_http import RegistryHTTPServer
from capability_system.runtime import _user_key


class IdentityProtector:
    def protect(self, plaintext: bytes, entropy: bytes) -> bytes:
        return b"test:" + entropy + b":" + plaintext

    def unprotect(self, ciphertext: bytes, entropy: bytes) -> bytes:
        prefix = b"test:" + entropy + b":"
        assert ciphertext.startswith(prefix)
        return ciphertext[len(prefix):]


def _run_cli(monkeypatch, *args: str) -> int:
    monkeypatch.setattr(sys, "argv", ["amcap", *args])
    return cap_cli.main()


def test_only_original_publisher_can_publish_capability_updates_and_search_exposes_filters(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    monkeypatch.chdir(tmp_path)
    registry = Registry(tmp_path / "registry.sqlite3", tmp_path / "registry-storage")
    password = "long-test-password-123"
    owner = registry.register_publisher("original-owner", password, "Original Owner")
    other = registry.register_publisher("other-developer", password, "Other Developer")

    assert _run_cli(monkeypatch, "init", "Ownership Check", "--id", "org.example.ownership-check") == 0
    capsys.readouterr()
    package = tmp_path / "ownership-check"
    manifest_path = package / "capability.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["tags"] = ["ownership", "registry-test"]
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    first_archive = tmp_path / "ownership-v010.cap"
    assert _run_cli(monkeypatch, "build", str(package), "--output", str(first_archive)) == 0
    capsys.readouterr()
    first = registry.publish(owner["id"], manifest["id"], first_archive)
    assert first["version"] == "0.1.0"

    manifest["version"] = "0.1.1"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    second_archive = tmp_path / "ownership-v011.cap"
    assert _run_cli(monkeypatch, "build", str(package), "--output", str(second_archive)) == 0
    capsys.readouterr()

    updated = registry.publish(owner["id"], manifest["id"], second_archive)
    assert updated["version"] == "0.1.1"
    with pytest.raises(RegistryError) as raised:
        registry.publish(other["id"], manifest["id"], second_archive)
    assert raised.value.status == 403
    assert raised.value.code == "not_capability_owner"

    result = registry.search(query="registry-test")
    assert len(result["items"]) == 1
    assert result["items"][0]["capability_type"] == "tools"
    assert result["items"][0]["tags"] == ["ownership", "registry-test"]


def test_cli_upgrade_installs_latest_and_preserves_previous_installation(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.chdir(tmp_path)
    registry = Registry(tmp_path / "registry.sqlite3", tmp_path / "registry-storage")
    server = RegistryHTTPServer(("127.0.0.1", 0), registry)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setattr(cap_cli, "CapabilityRuntime", lambda path: __import__("capability_system").CapabilityRuntime(path, secret_protector=IdentityProtector()))
    try:
        owner = registry.register_publisher("lifecycle-owner", "long-test-password-123", "Lifecycle Owner")
        assert _run_cli(monkeypatch, "init", "Upgrade Test", "--id", "org.example.upgrade-test") == 0
        capsys.readouterr()
        package = tmp_path / "upgrade-test"
        manifest_path = package / "capability.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["tags"] = ["upgrade-test"]
        (package / "src" / "tool.py").write_text('def run():\n    return {"version": "v1"}\n', encoding="utf-8")
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        first_archive = tmp_path / "upgrade-v1.cap"
        assert _run_cli(monkeypatch, "build", str(package), "--output", str(first_archive)) == 0
        capsys.readouterr()
        registry.publish(owner["id"], manifest["id"], first_archive)

        data_dir = tmp_path / "agent-data"
        registry_url = f"http://127.0.0.1:{server.server_port}"
        cli_args = ["--user", "temporary-agent", "--data-dir", str(data_dir), "--registry-url", registry_url, "--yes", "--json"]
        assert _run_cli(monkeypatch, "install", manifest["id"], *cli_args) == 0
        capsys.readouterr()
        runtime = cap_cli.CapabilityRuntime(data_dir / "runtime")
        agent = CapabilityManager(runtime, "temporary-agent", mode="manual")
        assert agent.run(manifest["id"], "run", {}) == {"version": "v1"}

        manifest["version"] = "0.1.1"
        (package / "src" / "tool.py").write_text('def run():\n    return {"version": "v2"}\n', encoding="utf-8")
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        second_archive = tmp_path / "upgrade-v2.cap"
        assert _run_cli(monkeypatch, "build", str(package), "--output", str(second_archive)) == 0
        capsys.readouterr()
        registry.publish(owner["id"], manifest["id"], second_archive)

        assert agent.run(manifest["id"], "run", {}) == {"version": "v1"}
        assert _run_cli(monkeypatch, "upgrade", manifest["id"], *cli_args) == 0
        upgraded = json.loads(capsys.readouterr().out)
        assert upgraded["version"] == "0.1.1"
        assert agent.run(manifest["id"], "run", {}) == {"version": "v2"}
        assert runtime._installation_path(_user_key("temporary-agent"), manifest["id"], "0.1.0").is_dir()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
