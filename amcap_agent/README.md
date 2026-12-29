# AMCAP Agent API

The Agent API is the local runtime used by Web Studio's Agent Playground. It
accepts a publisher user ID with each task, uses the configured Groq model to
plan the response, and runs relevant installed or discoverable capabilities in
Auto Mode. It also stores task history and serves the Web Studio secrets and
installed-capability views.

## Setup

From the repository root, create and activate the project virtual environment,
install the package and the Agent API dependency, and create the root `.env`:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .
python -m pip install -r amcap_agent/requirements.txt
Copy-Item .env.example .env
```

Set `GROQ_API_KEY` in `.env`. Do not put real keys in source control. The root
`.env` is loaded by the Agent API; `amcap_agent/.env` is an optional local
fallback for agent-specific settings.

## Start

Start the registry separately, then run the API from the repository root:

```powershell
python -m capability_system serve
python -m amcap_agent.agent_api
```

The API defaults to `http://127.0.0.1:8001`, the registry defaults to
`http://127.0.0.1:8765`, and local data defaults to `./.cap_data`. The API
binds to loopback and accepts browser CORS requests from the local Web Studio
on port 5173. See the [Agent API reference](../docs/agent-api-v1.md) for
settings, routes, and security boundaries.

The Playground user is supplied by the signed-in Web Studio publisher. Do not
set a fixed `CAP_USER_ID` for the API. Per-user secret values are never
returned by the API; responses include key names only.
