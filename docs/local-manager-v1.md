# Unified local capability manager v1

`CapabilityManager` combines discovery, package installation, dependency setup,
and structured tool execution for one local user.

Capability type is inferred from the manifest. A Skills Only capability has
instruction files and no tools; a Skills + Tools capability has instructions
and callable tools. Agents can read skill instructions without launching
capability code. Tool calls go through the local runtime's sandbox executor.

## Modes

* **Auto Mode** can search the configured registry. When `run` names an
  uninstalled capability, the manager selects its latest active version,
  downloads it, verifies the registry SHA-256 and size metadata, then installs
  it through the runtime's validated archive path. Declared pip dependencies
  are installed into a per-user, per-capability, per-version venv before the
  first tool call. Dependency installation uses a minimal host launch
  environment, excludes host secrets and `PIP_*` overrides, and accepts wheels
  only so pip does not run source build hooks.
* **Manual Mode** never queries a registry. Discovery reads only local
  installations, and `run` rejects a capability that is not installed. An
  explicitly supplied local `.cap` archive can still be installed through the
  direct manager API while offline. Manual Mode never invokes pip; if a local
  installation declares dependencies, its isolated venv must already be
  provisioned or execution returns a clear setup error.

The manager does not approve permissions implicitly. Without a
`permission_approver`, an automatic install grants no requested permissions.
The runtime's upgrade escalation checks remain in force. The manager never
contacts the registry during `execute`; the tool runs from the verified local
installation and its per-install Python environment.

## Python API

```python
from capability_system import CapabilityManager, CapabilityRuntime

runtime = CapabilityRuntime("./capability-data")
manager = CapabilityManager(
    runtime,
    user_id="desktop-user-42",
    mode="auto",
    registry_url="https://registry.example.org",
)

candidates = manager.discover("weather")
result = manager.run(
    "org.example.weather",
    "current_weather",
    {"place": "Oslo"},
)
```

Manual Mode uses `mode="manual"` and can omit `registry_url`.
`manager.execute(...)` always runs an already installed tool and never does
discovery or network requests. `manager.install(...)` can install an explicit
local archive in either mode; registry installation is available only in Auto
Mode.

## Local MCP server

The stdio MCP server exposes discovery, inspection, installation, and run
tools. Point an MCP client at:

```powershell
python -m capability_system mcp --root capability-data --user desktop-user-42 --mode manual
```

Add `--registry-url https://registry.example.org --mode auto` for Auto Mode.
The server uses JSON-RPC stdio and does not print logs or startup text to its
protocol output stream.

## LangChain and LangGraph

Install the optional adapter dependency with
`pip install capability-system-reference[langchain]`. Then pass the returned
tools to a LangChain or LangGraph agent builder:

```python
from capability_system.langchain import as_langchain_tools

tools = as_langchain_tools(manager)
```

`CapabilityToolkit(manager).get_tools()` offers the same tool list. The
adapter imports `langchain-core` only when requested; the base package does not
require LangChain.

The default subprocess executor remains an MVP/development backend. It
sanitizes the child environment and applies timeouts but does not enforce
filesystem, network, or process permissions at the OS boundary. Production
hosts can inject a stricter `SandboxExecutor` into `CapabilityRuntime`.

## Web Studio Agent Playground

The local Agent API wraps `CapabilityManager` in Auto Mode and uses the Groq
client to select conversational answers, skill instructions, or callable
tools for a submitted task. The signed-in Studio publisher username is passed
as `user_id`; task history and installations are scoped to that ID. The API
and its configuration are described in the [Agent API guide](agent-api-v1.md).
For a direct host-side integration example, see the
[external agent integration guide](external-agent-integration.md).
