# Integrate AMCAP with an external agent

AMCAP can supply an existing agent with ranked capability discovery, verified
installation, structured local tool execution, per-user permissions, and
version upgrades. The Python `CapabilityManager` is the direct integration
point; the same APIs work whether the host is a custom loop, MCP client, or
LangChain/LangGraph agent.

## 1. Prerequisites and install

- Python 3.10 or newer.
- Access to an AMCAP Registry URL. The local reference registry defaults to
  `http://127.0.0.1:8765`.
- A stable user ID from the external agent host's authenticated user session.
  Do not accept this ID from an untrusted task prompt.
- A Groq key is not needed when using `CapabilityManager` directly. The
  optional Agent API needs one; see the [Agent API guide](agent-api-v1.md).

Install the project into the environment that runs your agent:

```powershell
python -m pip install -e C:\path\to\amcap
```

When developing from this repository, run `python -m pip install -e .` from
the repository root. Auto Mode can install each capability's declared pip
packages into that capability version's own environment on first use.

## 2. Configure the runtime

Choose one shared local data directory for the agent process and any operator
CLI commands that manage the same user. `CAP_DATA_DIR` defaults to
`./.cap_data` relative to the process working directory. `CAP_REGISTRY_URL`
defaults to the local URL above.

Create the runtime and manager in your agent startup code:

```python
import os
from pathlib import Path

from capability_system import CapabilityManager, CapabilityRuntime, requested_permissions

user_id = authenticated_session.user_id  # use your host's trusted session
data_dir = Path(os.environ.get("CAP_DATA_DIR", ".cap_data"))
registry_url = os.environ.get("CAP_REGISTRY_URL", "http://127.0.0.1:8765")
runtime = CapabilityRuntime(data_dir / "runtime")

def approve_permissions(manifest):
    requested = requested_permissions(manifest or {})
    # Replace this with the host application's explicit user approval UI.
    return tuple(requested) if host_ui.confirm_permissions(requested) else ()

manager = CapabilityManager(
    runtime,
    user_id,
    mode="auto",
    registry_url=registry_url,
    permission_approver=approve_permissions,
)
```

The callback is called for package permission requests. If the user declines,
the package can still install, but unapproved scopes are not granted. Use a
host approval UI instead of approving all requests automatically. Manual Mode
uses `mode="manual"`, reads installed capabilities only, and never contacts
the Registry.

## 3. Authentication and publisher identity

Public Registry discovery, metadata inspection, and package downloads do not
require a publisher token. An external agent's `user_id` is the host identity
used for local installs, permission grants, and secrets; it is not a Registry
login credential.

Publishing and publisher account actions require a Registry session. Manage
that session with `amcap register` and `amcap login`. The `amcap` CLI stores its
token locally; `CapabilityManager` does not read or need that token for public
discovery or installation. The current reference Registry has no private
capability read scopes.

## 4. Discover, install, and execute

Use discovery results to present choices to the user. In Auto Mode, install an
active version and then execute a declared tool with a JSON object:

```python
candidates = manager.discover("summarize an interval", limit=5)["items"]
for item in candidates:
    print(item["id"], item["name"], item.get("latest_version"))

capability_id = user_selected_capability_id
installed = runtime.list_installed(user_id)
if not any(item["id"] == capability_id for item in installed):
    install_result = manager.install(capability_id)  # latest active version
    print("Installed", install_result["version"])

result = manager.execute(
    capability_id,
    "summarize_interval",
    {"start": "2026-01-01T09:00:00Z", "end": "2026-01-01T10:30:00Z"},
)
```

`manager.install` verifies the Registry size and SHA-256 metadata, validates
the archive, checks permission escalation, and provisions declared Python
dependencies in Auto Mode. `manager.execute` runs the local installed copy and
does not contact the Registry. Inputs and outputs are structured JSON; tool
inputs are passed as keyword arguments to the declared Python entrypoint.

For a complete local example, start the Registry, then create and publish a
small Python tool package:

```powershell
amcap init external-agent-demo --id org.example.external-agent-demo
amcap validate .\external-agent-demo
amcap test .\external-agent-demo
```

If this is a new local Registry, register once. If you already have an
account, skip registration and log in:

```powershell
amcap register --username demo-publisher --display-name "Demo Publisher"
amcap login --username demo-publisher
amcap publish .\external-agent-demo
```

Now run the external-host adapter in Auto Mode:

```powershell
python examples/amcap_external_agent.py `
  --user-id consumer-42 `
  --query "external agent demo" `
  --capability-id org.example.external-agent-demo `
  --tool run `
  --input-json '{"message":"hello from my agent"}'
```

The package created by `amcap init` has no permission requests, so this first
run executes without an approval prompt. The example adapter prints candidate
IDs, asks for requested permissions in an interactive terminal, installs when
needed, and executes locally. In a noninteractive host, replace its
`permission_approver` callback with the host's own approval flow.

You can also test an offline Manual Mode install from a local archive:

```powershell
amcap build .\external-agent-demo --output .\external-agent-demo.cap
python examples/amcap_external_agent.py `
  --mode manual `
  --user-id offline-user `
  --query "external agent demo" `
  --capability-id org.example.external-agent-demo `
  --archive .\external-agent-demo.cap `
  --tool run `
  --input-json '{"message":"offline run"}'
```

The adapter source is at
[`examples/amcap_external_agent.py`](../examples/amcap_external_agent.py).

## 5. Upgrade a user's installation

Discover the latest active version and compare it with that user's current
installation. Ask the user before upgrading, especially when the new version
requests additional permissions:

```python
installed = runtime.inspect_installed(user_id, capability_id)
details = manager.inspect(capability_id)
versions = details["registry"]["versions"]
latest = next(item for item in versions if item["status"] == "active")

if latest["version"] != installed["version"] and host_ui.confirm_upgrade(
    installed["version"], latest["version"]
):
    upgraded = manager.install(
        capability_id,
        version=latest["version"],
        acknowledge_escalation=True,  # only after the user reviews the change
    )
```

The permission callback still determines which scopes are granted; acknowledging
an escalation does not grant it. The new version is installed for this
`user_id` only. Existing immutable version files remain available to other
users and the previous install is not changed for them. After upgrading,
`manager.execute` selects the user's current installed version. Manual Mode
does not check for or download newer versions.

## 6. Store secrets safely

Ask for a secret through your host's secret-entry UI or a protected prompt,
then store it without logging or returning the value:

```python
runtime.set_user_environment(user_id, "WEATHER_API_KEY", secret_value)
```

The key is passed only to a capability that declares the matching
`environment.read` request and has that permission granted. For a value scoped
to one installed capability, use `runtime.set_secret(user_id, capability_id,
"WEATHER_API_KEY", secret_value)`; the runtime verifies that the user has the
matching grant. Never put credentials in a published package's
`environment_defaults`.

Local encrypted fallback secrets can be stored with
`runtime.set_local_default_secret(capability_id, key, value)`. A per-user value
overrides a same-named local default. On Windows the built-in protector uses
DPAPI; other platforms need a host-provided authenticated-encryption
`SecretProtector`. The CLI equivalents are `amcap env set`, `amcap env list`,
and `amcap env default-set`.

## Skills Only capabilities

Skills Only packages contain instruction files and no callable tools. They
can be discovered and installed with `CapabilityManager`, but
`manager.execute` applies only to declared tools. An external agent host should
read the installed skill file named by the manifest and provide its text to
its own model. The AMCAP Agent API also has skill-aware orchestration and can
be used through the local Playground; see the [Agent API guide](agent-api-v1.md).

## Other integration options

- **MCP:** Run `python -m capability_system mcp --root .cap_data --user <id>
  --mode auto --registry-url <url>` and configure your MCP client to launch
  that stdio process. Manual Mode omits the registry URL.
- **LangChain/LangGraph:** Install `python -m pip install -e ".[langchain]"`
  and pass `as_langchain_tools(manager)` or
  `CapabilityToolkit(manager).get_tools()` to your agent. See the
  [local manager guide](local-manager-v1.md).

## Runtime boundary

The default subprocess executor sanitizes the child environment, uses a
per-user working directory and capability venv, and applies a timeout. It does
not enforce filesystem, network, or process permissions at the OS boundary.
Use a stricter injected `SandboxExecutor` when your host needs those controls.
See [runtime isolation](runtime-isolation-v1.md) for the full boundary.
