"""Initial AMCAP developer CLI."""

import importlib.util
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import typer

from amcap.archive import ArchiveError, build_archive, inspect_archive
from amcap.manifest import ManifestError, load_manifest
from amcap.runtime import CapabilityManager, RuntimeErrorAMCAP

app = typer.Typer(no_args_is_help=True, help="Build and validate AMCAP capabilities.")
capabilities_app = typer.Typer(no_args_is_help=True, help="Manage local capability projects.")
app.add_typer(capabilities_app, name="capability")


def _manager(data_dir: Path | None) -> CapabilityManager:
    return CapabilityManager(data_dir)


@capabilities_app.command("init")
def init_capability(
    name: str = typer.Argument(..., help="Capability name, for example hello-world."),
    root: Path = typer.Option(Path("capabilities"), "--root", help="Capabilities directory."),
) -> None:
    """Create a starter capability under capabilities/."""
    if not re.fullmatch(r"[a-z][a-z0-9-]{1,62}", name):
        typer.echo("Name must start with a lowercase letter and contain lowercase letters, digits, or hyphens.", err=True)
        raise typer.Exit(2)
    target = root / name
    if target.exists():
        typer.echo(f"Capability directory already exists: {target}", err=True)
        raise typer.Exit(1)
    module = name.replace("-", "_")
    (target / "tools").mkdir(parents=True)
    (target / "skills").mkdir()
    (target / "tests").mkdir()
    (target / "capability.yaml").write_text(
        f"schema_version: 1\nid: {name}\nversion: 0.1.0\ndescription: Describe what this capability does.\n"
        "permissions:\n  filesystem: []\n  network: []\n  secrets: []\ndependencies:\n  python_packages: []\n  capabilities: []\n"
        "skills: []\ntools:\n  - name: run\n    description: Replace with a concise tool description.\n"
        f"    path: tools/{module}.py\n    entrypoint: {module}:run\n    input_schema:\n      type: object\n      properties: {{}}\n"
        "    output_schema:\n      type: object\n      properties: {}\n",
        encoding="utf-8",
    )
    (target / "tools" / f"{module}.py").write_text(
        '"""Example capability tool."""\n\n\ndef run(arguments: dict) -> dict:\n'
        '    """Implement the capability tool."""\n    return {"ok": True}\n', encoding="utf-8"
    )
    (target / "tests" / "test_tool.py").write_text(
        f"from tools.{module} import run\n\n\ndef test_run() -> None:\n    assert run({{}}) == {{'ok': True}}\n", encoding="utf-8"
    )
    (target / "skills" / "README.md").write_text("Add skill instructions here.\n", encoding="utf-8")
    typer.echo(f"Created {target}")


@app.command()
def validate(path: Path = typer.Argument(Path("capability.yaml"), exists=True, dir_okay=False)) -> None:
    """Validate a capability manifest and its declared files."""
    try:
        manifest = load_manifest(path)
    except ManifestError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"Valid capability {manifest['id']}@{manifest['version']}")


@app.command()
def build(
    source: Path = typer.Argument(Path("."), exists=True, file_okay=False),
    output: Path = typer.Option(Path("dist/capability.zip"), "--output", "-o"),
) -> None:
    """Validate and build a deterministic capability archive."""
    try:
        load_manifest(source / "capability.yaml")
        digest = build_archive(source, output)
    except (ManifestError, ArchiveError, OSError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"Built {output} (sha256:{digest})")


@app.command()
def verify(
    archive: Path = typer.Argument(..., exists=True, dir_okay=False),
    sha256: str | None = typer.Option(None, "--sha256", help="Expected archive SHA-256 digest."),
) -> None:
    """Validate archive paths, entry types, sizes, and optional checksum."""
    try:
        files = inspect_archive(archive, sha256)
    except (ArchiveError, OSError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"Valid archive with {len(files)} files")


@app.command()
def test(source: Path = typer.Argument(Path("."), exists=True, file_okay=False)) -> None:
    """Run a capability's declared pytest files."""
    try:
        manifest = load_manifest(source / "capability.yaml")
    except ManifestError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    paths = [str(source / entry["path"]) for entry in manifest.get("tests", [])]
    if not paths:
        typer.echo("Capability declares no tests", err=True)
        raise typer.Exit(1)
    result = subprocess.run([sys.executable, "-m", "pytest", *paths], cwd=source, check=False)
    raise typer.Exit(result.returncode)


@app.command()
def show(source: Path = typer.Argument(Path("."), exists=True, file_okay=False)) -> None:
    """Show validated local capability metadata."""
    try:
        manifest = load_manifest(source / "capability.yaml")
    except ManifestError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    typer.echo(json.dumps(manifest, indent=2, ensure_ascii=False))


@app.command()
def list_local(root: Path = typer.Option(Path("capabilities"), "--root")) -> None:
    """List capability projects in a local directory."""
    if not root.is_dir():
        typer.echo("No local capabilities directory")
        return
    found = False
    for manifest_path in sorted(root.glob("*/capability.yaml")):
        try:
            data = load_manifest(manifest_path)
        except ManifestError as exc:
            typer.echo(f"Invalid {manifest_path.parent}: {exc}", err=True)
            continue
        typer.echo(f"{data['id']}@{data['version']}  {data['description']}")
        found = True
    if not found:
        typer.echo("No valid capabilities found")


@app.command()
def run_tool(
    source: Path = typer.Argument(..., exists=True, file_okay=False),
    tool: str = typer.Argument(...),
    arguments: str = typer.Option("{}", "--arguments", help="JSON object passed to the tool."),
) -> None:
    """Run a trusted local Python tool from a capability project."""
    try:
        manifest = load_manifest(source / "capability.yaml")
        payload = json.loads(arguments)
        if not isinstance(payload, dict):
            raise ValueError("Tool arguments must be a JSON object")
        selected = next(item for item in manifest["tools"] if item["name"] == tool)
        relative = Path(selected["path"])
        module_name = relative.stem
        module_path = source / relative
        spec = importlib.util.spec_from_file_location(module_name, module_path)
        if spec is None or spec.loader is None:
            raise ValueError(f"Cannot load tool module {module_path}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        function_name = selected["entrypoint"].split(":", 1)[1]
        result = getattr(module, function_name)(payload)
        jsonschema.validate(result, selected["output_schema"])
    except (ManifestError, ValueError, KeyError, StopIteration, OSError, json.JSONDecodeError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    except Exception as exc:
        typer.echo(f"Tool failed: {exc}", err=True)
        raise typer.Exit(1) from exc
    typer.echo(json.dumps(result, ensure_ascii=False))


@app.command("trust")
def trust_digest(
    archive: Path = typer.Argument(..., exists=True, dir_okay=False),
    sha256: str | None = typer.Option(None, "--sha256"),
    data_dir: Path | None = typer.Option(None, "--data-dir", hidden=True),
) -> None:
    """Approve a verified release archive digest for this OS user."""
    try:
        inspect_archive(archive, sha256)
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        _manager(data_dir).approve(digest)
    except (ArchiveError, RuntimeErrorAMCAP, OSError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"Trusted sha256:{digest}")


@app.command("trust-platform")
def trust_platform(
    revoke: bool = typer.Option(False, "--revoke", help="Remove this registry from the trusted list."),
    data_dir: Path | None = typer.Option(None, "--data-dir", hidden=True),
) -> None:
    """Trust or revoke all capabilities published by the configured AMCAP platform."""
    try:
        manager = _manager(data_dir)
        manager.trust_platform(enabled=not revoke)
    except RuntimeErrorAMCAP as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    typer.echo("Revoked trust for all AMCAP platform capabilities" if revoke else "Trusted all AMCAP platform capabilities")


@app.command()
def install(
    archive: Path = typer.Argument(..., exists=True, dir_okay=False),
    sha256: str | None = typer.Option(None, "--sha256"),
    data_dir: Path | None = typer.Option(None, "--data-dir", hidden=True),
) -> None:
    """Install a locally available, previously trusted archive."""
    try:
        result = _manager(data_dir).install(archive, sha256)
    except RuntimeErrorAMCAP as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"Installed {result['id']}@{result['version']} sha256:{result['digest']}")


@app.command("list")
def list_installed(data_dir: Path | None = typer.Option(None, "--data-dir", hidden=True)) -> None:
    """List locally installed capabilities."""
    try:
        entries = _manager(data_dir).list_installed()
    except RuntimeErrorAMCAP as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    if not entries:
        typer.echo("No installed capabilities")
        return
    for entry in entries:
        typer.echo(f"{entry['id']}@{entry['version']}  sha256:{entry['digest']}")


@app.command("uninstall")
def uninstall_installed(
    capability_id: str,
    data_dir: Path | None = typer.Option(None, "--data-dir", hidden=True),
) -> None:
    """Remove an installed local capability."""
    try:
        _manager(data_dir).uninstall(capability_id)
    except RuntimeErrorAMCAP as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"Uninstalled {capability_id}")


@app.command()
def registry_unavailable() -> None:
    """Explain that registry commands are not available in this release."""
    typer.echo("Registry commands are not implemented yet. Local commands work offline.", err=True)
    raise typer.Exit(2)


app.command("register")(registry_unavailable)
app.command("login")(registry_unavailable)
app.command("logout")(registry_unavailable)
app.command("publish")(registry_unavailable)
app.command("search")(registry_unavailable)
app.command("upgrade")(registry_unavailable)
app.command("rollback")(registry_unavailable)

