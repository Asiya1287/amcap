# AMCAP Capability Platform

AMCAP is a framework-independent platform for publishing, discovering, and
running reusable capabilities. A capability can provide written agent
instructions (**Skills Only**) or instructions plus callable Python tools
(**Skills + Tools**).

The repository includes a package format and validator, an immutable HTTP
registry, per-user local installation and execution, the `amcap` operator CLI,
a Groq-backed Agent API, and the browser-based Web Studio.

## What runs where

| Component | Default address | Purpose |
| --- | --- | --- |
| Registry | `http://127.0.0.1:8765` | Publisher accounts, package archives, search, versions, and audit events. It never runs capability code. |
| Agent API | `http://127.0.0.1:8001` | Local Auto Mode runtime used by Agent Playground; stores task history and manages local secrets. |
| Web Studio | `http://127.0.0.1:5173` | Browser UI for the catalog, authoring, secrets, audit, and Agent Playground. |
| `amcap` CLI | terminal | Author, publish, search, install, upgrade, and manage per-user settings. |

## Features and practical use cases

AMCAP lets teams package an agent capability once, publish immutable versions,
and make those packages available to different agent hosts. The package format
does not depend on a particular model framework.

| Feature | Purpose and benefit | Useful when |
| --- | --- | --- |
| Capability packages | Bundle agent instructions, structured tool schemas, Python dependencies, permission requests, and end-user requirements in one versioned package. | You want an agent to gain a focused skill, such as planning a project, or a callable tool, such as creating a report. |
| Registry | Search and inspect published capabilities, distribute verified archives, preserve immutable versions, and record publisher audit events. The registry stores packages but never executes them. | Developers need a shared place to discover and publish capabilities without binding the package format to one agent framework. |
| Local runtime and manager | Install capabilities per user, check permissions on installs and upgrades, provision declared dependencies in per-capability environments, and execute installed tools offline. | An operator wants Auto Mode to acquire capabilities on demand, or Manual Mode to use only previously installed packages without registry access. |
| Agent integrations | Use the Python API, MCP server, or optional LangChain/LangGraph adapter to connect a host agent. The local Agent API powers the Web Studio Playground and can apply Skills Only instructions as well as run tools. | You are adding reusable capabilities to an existing agent or letting a publisher try a new capability in the browser. |
| Web Studio and `amcap` CLI | Author, validate, test, publish, search, inspect, install, upgrade, and manage secrets through a browser or terminal. Review registry audit activity in Web Studio. | Developers want a guided authoring workflow; operators want scripts and machine-readable `--json` output. |
| Per-user secrets and permissions | Store encrypted user values and local encrypted fallback secrets; pass only declared and granted environment values to a capability. | Multiple users share a host but need separate installs, grants, and credentials for the same capability. |

Studio's rule-based security findings at high or critical severity block its
publish flow. These checks help catch risky patterns but do not prove that a
capability is safe. The default subprocess executor sanitizes its environment
and enforces a timeout; it does not enforce filesystem, network, or process
permissions at the OS boundary.

## Requirements

- Python 3.10 or newer.
- Node.js and npm for Web Studio.
- A Groq API key for Agent Playground. The registry, package validator, and
  most CLI commands do not need a Groq key.

## Install and configure

From the repository root, create a virtual environment and install the Python
project and Agent API dependency:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e .
python -m pip install -r amcap_agent/requirements.txt
Copy-Item .env.example .env
```

Open `.env` and set `GROQ_API_KEY` to your own key. Keep `.env` private; do not
commit real keys. The project `.gitignore` excludes local environment files.

Install the frontend dependencies and its local configuration:

```powershell
Set-Location web
Copy-Item .env.example .env
npm install
Set-Location ..
```

The Web Studio `.env` contains `VITE_REGISTRY_URL` and `VITE_AGENT_URL`. Their
defaults point to the local Registry and Agent API. Vite exposes `VITE_*`
values to browser code, so never put credentials or secrets in them.

## Start the application

Start each service in a separate terminal from the repository root. Activate
`.venv` in each terminal first.

**1. Registry**

```powershell
python -m capability_system serve
```

The default registry database and archive storage are created under
`registry-data/`.

**2. Agent API**

```powershell
python -m amcap_agent.agent_api
```

This requires `GROQ_API_KEY` in the root `.env`. It binds to loopback by
default.

**3. Web Studio**

```powershell
Set-Location web
npm run dev
```

Open [http://127.0.0.1:5173](http://127.0.0.1:5173). Register or log in as a
publisher. Browse is public; authoring, account, secrets, audit, and Playground
features appear after login. The signed-in publisher username is the local
user ID used for that publisher's Playground tasks, secrets, installations,
and history.

## Publish and use a capability

The same flow is available in Web Studio and through the CLI.

1. Create a package with `amcap init my-capability` or use **Author & publish**
   in Web Studio.
2. Choose **Skills Only** for instruction files alone, or **Skills + Tools**
   when the package also needs callable Python tools. Add useful tags and keep
   permission requests narrow.
3. Validate and test the package. In Web Studio, publishing is enabled only
   after the current draft passes both actions and has no high or critical
   security finding.
4. Register or log in, then publish. A published `(capability ID, version)` is
   immutable; the original publisher can publish a later version.
5. In Agent Playground, submit a task. Auto Mode can discover and install a
   matching capability, then use its skill instructions or execute a tool.
   Manual Mode uses installed capabilities only and stays offline.

Example CLI workflow:

```powershell
amcap init interval-summary
amcap validate .\interval-summary
amcap test .\interval-summary
amcap build .\interval-summary --output .\interval-summary.cap
amcap register --username alice --display-name "Alice Example"
amcap login --username alice
amcap publish .\interval-summary
amcap search time
amcap inspect interval-summary
```

The CLI's full command list, including installs, upgrades, secrets, JSON output,
and the lower-level `capability-system` CLI, is in the
[CLI guide](docs/cap-cli-v1.md).

## Configuration

| Variable | Default | Used by |
| --- | --- | --- |
| `GROQ_API_KEY` | unset | Agent API. Required to start the Agent API. |
| `GROQ_MODEL` | `openai/gpt-oss-120b` | Groq model name. |
| `CAP_REGISTRY_URL` | `http://127.0.0.1:8765` | Agent API. CLI can also use `--registry-url`. |
| `CAP_DATA_DIR` | `./.cap_data` | Shared local runtime and CLI data directory, relative to the project working directory. |
| `CAP_USER_ID` | logged-in CLI username, otherwise unset | Optional default user for CLI install/list/uninstall/env commands. |
| `CAP_AGENT_HOST` | `127.0.0.1` | Agent API bind host. |
| `CAP_AGENT_PORT` | `8001` | Agent API port. |
| `VITE_REGISTRY_URL` | `http://127.0.0.1:8765` | Web Studio browser API URL; set in `web/.env`. |
| `VITE_AGENT_URL` | `http://127.0.0.1:8001` | Web Studio browser API URL; set in `web/.env`. |

The CLI loads `CAP_DATA_DIR` and `CAP_USER_ID` from the process environment or
the project `.env`. When a CLI user is omitted, it uses `CAP_USER_ID`, then the
publisher username saved by `amcap login`. An explicit `--user` takes
precedence. The Agent API takes the Playground user from each request; do not
set a fixed user ID for it.

## Secrets and execution security

Put credentials in **User secrets** in Web Studio or use `amcap env set`.
Values are encrypted in the local runtime store and only key names are shown
after saving. Capability default secrets are stored separately in the local
encrypted store and are never uploaded. A user's secret overrides a local
default with the same key. Public `environment_defaults` in a package are for
non-secret values only. Playground prompts, results, and activity logs are
stored locally in task history; avoid putting credentials in prompts.

The runtime passes a capability only the environment values it requested and
the user granted; host process environment values are not inherited. The
default subprocess executor is intended for local MVP/development use. It
sanitizes the environment and enforces a timeout, but it is not an OS-level
filesystem, network, or process sandbox. Use a stricter pluggable executor
when those boundaries are required. The registry stores packages but never
executes them.

## Tests

Run Python tests from the repository root:

```powershell
python -m pip install pytest
$env:PYTHONPATH = ".;amcap_agent;amcap_agent/packages"
python -m pytest -q
```

Run the frontend build and browser tests:

```powershell
Set-Location web
npm run build
npx playwright install chromium
npm run test:e2e
```

The browser suite starts Vite itself and mocks the Registry and Agent APIs.
For live integration checks, start the three application services and use the
Web Studio manually.

## More documentation

- [VPS deployment guide](docs/vps-deployment.md)
- [AMCAP capability catalog](docs/capability-catalog.md)
- [Email and calendar integrations](docs/integration-capabilities.md)
- [Capability package format](docs/package-format-v1.md)
- [Registry service and HTTP API](docs/registry-service-v1.md)
- [Agent API and Playground endpoints](docs/agent-api-v1.md)
- [Per-user runtime isolation](docs/runtime-isolation-v1.md)
- [Discovery and local execution](docs/discovery-and-execution-v1.md)
- [Local manager, MCP, and LangChain](docs/local-manager-v1.md)
- [External agent integration guide](docs/external-agent-integration.md)
- [CLI reference](docs/cap-cli-v1.md)
- [Web Studio guide](docs/web-studio-v1.md)
