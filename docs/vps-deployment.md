# Deploy AMCAP on a VPS

AMCAP has three components. The registry stores packages, the Agent API runs
capabilities and serves Playground, and Web Studio is a static React application.
They can run on separate machines. This guide uses a Linux VPS and example paths
under `/opt/amcap`. Replace the example domain and paths with your own.

## Before deployment

1. Choose a VPS, a domain for Studio, and persistent disk locations for the
   registry and agent data. Point the domain to your hosting provider's address.
2. Install Python 3.10 or newer, Node.js and npm, and obtain the AMCAP source.
   The VPS needs access to Python and npm package repositories during installation.
3. Choose whether Playground is required. The current Agent API has no independent
   user authentication and its default secret protector is Windows specific.
   A Linux host needs a compatible `SecretProtector` implementation for secret
   storage. The existing API is intended for trusted local use. A public Studio
   deployment with multi-user Playground requires additional deployment work.
4. Decide the URLs that browsers can reach. A browser's `127.0.0.1` refers to the
   browser's own machine. Use public HTTPS URLs for remotely hosted APIs.
   HTTPS termination and any authenticated access layer must be supplied by the
   hosting environment before exposing the Agent API.

## Settings reference

| Setting | Default | Purpose |
| --- | --- | --- |
| `CAP_REGISTRY_HOST` | `127.0.0.1` | Registry bind address. |
| `CAP_REGISTRY_PORT` | `8765` | Registry bind port. |
| `CAP_REGISTRY_DATABASE` | `registry-data/registry.sqlite3` | SQLite registry database path. |
| `CAP_REGISTRY_STORAGE` | `registry-data` | Registry archive storage directory. |
| `CAP_REGISTRY_URL` | `http://127.0.0.1:8765` | Registry address used by the agent and CLI. |
| `CAP_DATA_DIR` | repository `.cap_data` for Agent API | Persistent runtime installs, history and local values. Use an absolute path on the VPS. |
| `CAP_AGENT_HOST` | `127.0.0.1` | Agent API bind address. |
| `CAP_AGENT_PORT` | `8001` | Agent API bind port. |
| `GROQ_API_KEY` | required for Agent API | Groq credential supplied to the backend process. |
| `GROQ_MODEL` | `openai/gpt-oss-120b` | Model used by the Agent API. |
| `VITE_REGISTRY_URL` | `http://127.0.0.1:8765` | Browser URL for registry requests. |
| `VITE_AGENT_URL` | `http://127.0.0.1:8001` | Browser URL for Playground requests. |
| `CAP_USER_ID` | CLI login username if available | Optional CLI default user. Playground uses the signed-in username. |
| `CAP_WEB_DEV_HOST` | `127.0.0.1` | Vite development server bind address. |
| `CAP_WEB_DEV_PORT` | `5173` | Vite development server port. |

Registry `serve` flags `--host`, `--port`, `--database` and `--storage` override
their corresponding environment variables. The registry reads process environment
variables. The Agent API also loads the repository `.env` and then the optional
`amcap_agent/.env` without overriding existing process values. Vite reads
`web/.env` during development or build. `VITE_*` values are included in the
browser bundle and require a rebuild when changed.

The registry currently permits localhost and 127.0.0.1 browser origins. The Agent API permits
the local Studio origins on port 5173. A Studio served from a domain needs a
compatible deployment arrangement for browser requests. The current application
does not expose an environment setting for changing those origin rules.

## 1. Install the application

Place the source at `/opt/amcap` and run from that directory:

```bash
cd /opt/amcap
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e .
.venv/bin/python -m pip install -r amcap_agent/requirements.txt
```

Use a deployment account that can read the source and write the selected data
directories. Provision `/var/lib/amcap/registry` and `/var/lib/amcap/runtime` for
that account before starting the services. Keep the SQLite database and archive directory on persistent disk.
Plan backups for both together, plus the runtime directory if used.

## 2. Configure and start the registry

Create `/etc/amcap/registry.env` with these values:

```dotenv
CAP_REGISTRY_HOST=127.0.0.1
CAP_REGISTRY_PORT=8765
CAP_REGISTRY_DATABASE=/var/lib/amcap/registry/registry.sqlite3
CAP_REGISTRY_STORAGE=/var/lib/amcap/registry
```

For a foreground launch, export these values in the shell and run
`python -m capability_system serve` with the project virtual environment active.
For a persistent Linux service, create `/etc/systemd/system/amcap-registry.service`:

```ini
[Unit]
Description=AMCAP registry
After=network.target

[Service]
User=amcap
WorkingDirectory=/opt/amcap
EnvironmentFile=/etc/amcap/registry.env
ExecStart=/opt/amcap/.venv/bin/python -m capability_system serve
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

This example assumes the deployment account is named `amcap`. Adjust it to your
account. Start the service:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now amcap-registry
curl http://127.0.0.1:8765/v1/health
```

## 3. Configure the Agent API if needed

Create `/etc/amcap/agent.env` with your deployment's values. Supply the Groq key
through your deployment's secret configuration. Do not put it in `web/.env`.

```dotenv
CAP_AGENT_HOST=127.0.0.1
CAP_AGENT_PORT=8001
CAP_REGISTRY_URL=http://127.0.0.1:8765
CAP_DATA_DIR=/var/lib/amcap/runtime
GROQ_MODEL=openai/gpt-oss-120b
GROQ_API_KEY=replace-with-your-key
```

For a trusted local service, create `/etc/systemd/system/amcap-agent.service`:

```ini
[Unit]
Description=AMCAP Agent API
After=network.target amcap-registry.service

[Service]
User=amcap
WorkingDirectory=/opt/amcap
EnvironmentFile=/etc/amcap/agent.env
ExecStart=/opt/amcap/.venv/bin/python -m amcap_agent.agent_api
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now amcap-agent
sudo systemctl status amcap-agent
```

The agent runs in Auto Mode. Individual capability environments may require
access to Python package repositories. The agent cannot store local secrets on
Linux with the default Windows protector. The Python runtime accepts a host
provided `SecretProtector`; the bundled Agent API does not currently expose a
configuration option to select one. Plan that integration before relying on
secret based workflows on Linux.

## 4. Build and host Web Studio

Create `web/.env.production` before building. Use browser reachable URLs for
your deployment. The following domains are examples:

```dotenv
VITE_REGISTRY_URL=/registry
VITE_AGENT_URL=https://agent.example.com
```

```bash
cd /opt/amcap/web
npm ci
npm run build
```

Publish the generated `web/dist/` directory using your static hosting service or
web server and configure the domain there. For example, an existing Nginx site
can serve the files and route the same origin's registry requests as follows:

```nginx
server {
    listen 80;
    server_name studio.example.com;
    root /opt/amcap/web/dist;
    index index.html;

    location /registry/ {
        proxy_pass http://127.0.0.1:8765/;
    }

    location / {
        try_files $uri $uri/ /index.html;
    }
}
```

Use your hosting provider's HTTPS endpoint for the public site. The `/registry`
prefix above is removed when forwarding to the registry. Apply the site through
your web server's normal configuration process. The Agent URL must point to an
appropriately controlled Agent API deployment if Playground is enabled. The
bundled server and origin behavior require additional integration for a public
multi-user deployment. Setting the URLs alone does not provide that integration.
Rebuild and republish `dist/` when the browser URLs change.

For a development preview on the VPS, `npm run dev` uses port 5173. It is not the
production static hosting step.

## 5. Review the endpoints and workflow

| Service | Endpoint | Use |
| --- | --- | --- |
| Registry | `GET /v1/health` | Service status. |
| Registry | `GET /v1/capabilities` | Search and browse. |
| Registry | `GET /v1/capabilities/{id}` | Inspect versions. |
| Registry | `POST /v1/publishers/register`, `POST /v1/sessions` | Register and log in. |
| Registry | `POST /v1/capabilities/{id}/versions` | Publish a package. |
| Agent | `POST /v1/tasks`, `GET /v1/tasks?user_id=...` | Submit tasks and view history. |
| Agent | `GET /v1/installed?user_id=...` | List installed capabilities. |
| Agent | `POST /v1/approvals/{id}/decision` | Decide a permission request. |
| Agent | `GET /v1/secrets?user_id=...`, `POST /v1/secrets` | Manage user secret entries. |

Open Studio, browse the catalog, and sign in to use authoring and account views.
Playground requires the Agent API integration described above. For CLI use, set
`CAP_REGISTRY_URL` to the registry URL and `CAP_DATA_DIR` to the intended local
runtime directory, then use `amcap login` and `amcap search <query>`. A registry
URL saved by the CLI takes precedence over `CAP_REGISTRY_URL`; use the CLI's
`--registry-url` option to override it when needed.

## 6. Operate and update

Use `systemctl status` and `journalctl -u amcap-registry` or
`journalctl -u amcap-agent` to inspect service status and logs. After changing a
service environment file, restart the corresponding service. After changing
frontend settings, rebuild and publish the static files. Back up persistent
data before upgrades and keep the registry database and archive store together.

See the [registry reference](registry-service-v1.md),
[Agent API reference](agent-api-v1.md), and [Studio guide](web-studio-v1.md) for
the complete application workflows.
