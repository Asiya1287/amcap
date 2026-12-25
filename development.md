# AMCAP developer guide

This guide describes the current repository and how to work on it. The registry service, hosted Studio, local installation manager, account system, and LangGraph playground are planned but are not implemented yet. See [implementation.md](implementation.md) for the product architecture and roadmap.

## Requirements

- Python 3.12 or newer
- Git
- PowerShell on Windows or a POSIX shell

The repository uses a project-local virtual environment. Do not install project dependencies into a shared Python environment. The Trail Code context graph is optional. If installed, run `trail build` after larger code changes.

## Set up

From the repository root, create and activate a virtual environment, then install the package and test tools.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[test]"
```

On Linux or macOS, activate with `source .venv/bin/activate` and use the same pip command.

## Run the CLI

```powershell
amcap --help
amcap capability init hello-world
amcap validate capabilities\hello-world\capability.yaml
amcap test capabilities\hello-world
amcap build capabilities\hello-world --output dist\hello-world.zip
amcap verify dist\hello-world.zip
amcap show capabilities\hello-world
amcap list-local
amcap run-tool capabilities\hello-world run --arguments '{}'
amcap trust dist\hello-world.zip
amcap trust-platform
amcap install dist\hello-world.zip
amcap list
amcap uninstall hello-world
```

`capability init` writes a manifest, a Python tool, a test file, and a skill placeholder under `capabilities/<name>`. Names must start with a lowercase letter and contain lowercase letters, digits, and hyphens. It will not overwrite an existing directory.

`trust` approves the archive's SHA-256 for this OS user. `install` checks the digest and archive, then extracts it under the user's local AMCAP data directory. `list` and `uninstall` operate on that local store. These commands work with an archive already on disk. Registry download, `register`, `login`, `logout`, `publish`, `search`, `upgrade`, and `rollback` are not implemented yet.

`trust-platform` stores one explicit opt-in in local runtime state. It means auto mode may accept new release digests for all capabilities from the single configured AMCAP platform without a per-digest prompt. `--revoke` disables this setting. The current CLI does not yet download or auto-install registry releases, and local `install` still requires digest approval.

## Current code layout

| Path | Purpose |
| --- | --- |
| `src/amcap/schema.py` | JSON Schema 2020-12 definition for capability manifests |
| `src/amcap/manifest.py` | Safe YAML loading, duplicate-key detection, schema and declared-file validation |
| `src/amcap/archive.py` | Deterministic ZIP creation and checks for paths, links, entry counts, expanded size and SHA-256 |
| `src/amcap/cli.py` | Typer commands for local authoring, validation and tool execution |
| `tests/` | Automated tests for manifest and archive validation |
| `examples/hello-capability/` | Example Python tool capability |
| `implementation.md` | Approved architecture, security decisions and staged delivery plan |
| `AGENTS.md` | Instructions for coding agents working in this repository |

## Capability format and trust

Each project has a root `capability.yaml`. Tool, skill, and test paths are relative to that manifest. Manifests are validated against the shared schema. Archives require a root `capability.yaml` and reject unsafe paths, links, duplicate or case-ambiguous entries, and excessive sizes.

`amcap run-tool` loads Python from the selected capability and executes it with the current user's OS permissions. Treat this as running trusted code. The current command validates its JSON output against the declared output schema. It does not implement release-digest approvals, timeouts, cancellation, input-schema validation, dependency installation, or an OS sandbox. Do not describe subprocess or direct tool execution as sandboxed.

## Tests and checks

```powershell
python -m pytest
python -m py_compile src\amcap\__init__.py src\amcap\archive.py src\amcap\cli.py src\amcap\manifest.py src\amcap\schema.py
```

The current pytest suite covers schema validation, duplicate YAML keys, unsafe manifest paths, missing files, deterministic archives, unsafe archive paths, duplicate entries, symlinks, and checksum mismatch. New commands should get focused tests for successful behavior and invalid inputs.

## Making changes

1. Read `AGENTS.md` and the relevant implementation plan section.
2. Extend the existing schema, manifest, archive, or CLI path where possible.
3. Keep local-only commands independent of registry and Groq services.
4. Treat manifests, archive contents, tool input, and tool output as untrusted data. Validate at the boundary and avoid logging secrets.
5. Add or update focused tests and user-facing docs when command behavior changes.
6. Add an entry to `change_log.md` for every feature or behavior change.
7. Run the relevant tests. Report any failure accurately.

## Conventions

- Python source lives under `src/amcap`.
- Tests use pytest and live under `tests`.
- User-facing command errors go to stderr and use a non-zero exit code.
- Preserve offline behavior for installed local capabilities as the runtime is implemented.
- Registry code must validate and serve archives without importing or running capability code.
- Do not add Docker. Native Python capability permissions are advisory because code runs as the OS user.
