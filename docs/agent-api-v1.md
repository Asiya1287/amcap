# Agent API

The Agent API is the local HTTP runtime for Web Studio's Agent Playground. It
uses the configured Groq model to decide whether a task needs a capability,
then answers conversationally, reads installed skill instructions, or runs a
capability tool. Playground runs in Auto Mode: it can search the registry,
verify and install a matching package, provision its declared dependencies in
an isolated per-capability environment, and execute locally.

## Start and configure

Install the project and `amcap_agent/requirements.txt`, then set `GROQ_API_KEY`
in the repository root `.env`. Start the Registry API separately and run:

```powershell
python -m amcap_agent.agent_api
```

The API binds to `127.0.0.1:8001` by default. Settings are read from the
process environment, root `.env`, then the optional `amcap_agent/.env` fallback
(existing process values take precedence).

| Variable | Default | Purpose |
| --- | --- | --- |
| `GROQ_API_KEY` | required | Groq API key. |
| `GROQ_MODEL` | `openai/gpt-oss-120b` | Model used for planning and responses. |
| `CAP_REGISTRY_URL` | `http://127.0.0.1:8765` | Registry used in Auto Mode. |
| `CAP_DATA_DIR` | repository `./.cap_data` | Shared runtime data, task history, installs, and local encrypted defaults. |
| `CAP_AGENT_HOST` | `127.0.0.1` | Bind host. |
| `CAP_AGENT_PORT` | `8001` | Bind port. |

## HTTP endpoints

All request and response bodies are JSON. The local server does not require a
bearer token. `user_id` is supplied by Web Studio from the signed-in publisher
username; it scopes task history, installs, and user secrets.

| Method and path | Purpose |
| --- | --- |
| `POST /v1/tasks` | Submit `{ "user_id", "prompt", "auto_approve" }`; responds `202` with task ID and initial status. |
| `GET /v1/tasks?user_id=<id>` | Return up to 200 persisted task records, newest first, including status, logs, result, and safe error details. |
| `GET /v1/approvals` | List pending permission requests. |
| `POST /v1/approvals/{id}/decision` | Submit `{ "decision": "approve" }` or `{ "decision": "reject" }`; optional `permissions` limits approved scopes. |
| `GET /v1/installed?user_id=<id>` | List that user's local capabilities and latest registry versions. |
| `POST /v1/installed/{capability_id}/upgrade` | Upgrade only the supplied user's install. Permission escalation is returned for review before retry. |
| `GET /v1/secrets?user_id=<id>` | List stored per-user environment key names only. |
| `POST /v1/secrets` | Store `{ "user_id", "name", "value" }`; optional `capability_id` scopes it to one installed capability. The response omits the value. |
| `GET /v1/default-secrets?capability_id=<id>` | List local encrypted default key names for one capability. |
| `POST /v1/default-secrets` | Store `{ "capability_id", "name", "value" }` as an encrypted local default. |
| `POST /v1/default-secrets/delete` | Delete `{ "capability_id", "name" }` from local defaults. |

There is no single-task GET endpoint; poll the user's task collection for its
current status and result. Task history is stored in SQLite at
`<CAP_DATA_DIR>/runtime/agent-history.sqlite3` and survives Agent API restarts.
Tasks still running when the API restarts are marked failed with a retry
message. Prompts, results, and activity logs are persisted there, so keep
`CAP_DATA_DIR` on private local storage and avoid putting credentials in task
prompts.

## User secrets and execution

The API never returns secret values. User values are encrypted by the runtime's
host secret protector and override same-named encrypted local defaults. Local
default values are not published or sent to the Registry. Capability code
receives only variables it declared and the host granted. Host process secrets
are not inherited.

The default subprocess executor is a local MVP/development backend. It uses a
sanitized environment, per-user working directory, capability venv when
available, and an execution timeout. It does not enforce filesystem, network,
or process permissions at the OS boundary. A stricter pluggable executor is
needed for those guarantees.

## Network boundary

The Agent API responds to CORS requests from the local Web Studio origin on
`http://127.0.0.1:5173` or `http://localhost:5173`. CORS does not authenticate
requests, and this API currently has no independent publisher authentication.
Keep it bound to loopback on a trusted development machine. Do not expose it to
other machines without adding an authenticated access layer.
