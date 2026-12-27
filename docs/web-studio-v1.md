# Local Web Studio v1

Start the browser interface without selecting a local user:

```powershell
amcap studio serve --registry-url http://127.0.0.1:8765
```

Optionally provide the local agent endpoint for display in the Studio header:

```powershell
amcap studio serve --registry-url http://127.0.0.1:8765 --agent-url http://127.0.0.1:8767
```

Open `http://127.0.0.1:8766`. The server binds to loopback by default. After
publisher sign-in, Studio fills the Active user ID from the publisher username
and scopes local secret management to that ID. Signing out clears the ID and
hides the secrets view. Use the same username as the user argument for CLI
local operations such as `amcap install <name> --user <id>` and
`amcap list --user <id>`.

The Studio provides registry search and inspection, publisher registration and
login, capability authoring and publishing, per-user secret management, and
publisher audit events. Registry browsing and publishing do not require sign-in.

Studio keeps the registry bearer token in server memory and sends it only from
the local Python service to the configured registry. It never returns the
token to browser JavaScript. Secret values are submitted to the local service,
stored through the runtime's host secret protector, and never returned by the
secrets API. The interface lists key names and supports deletion.

The authoring form creates a v1 package with one Python tool at `src/tool.py`.
Authors can edit its entrypoint source, input schema, and `environment_defaults`
JSON object. Every default key is added to the package's environment read
request. Defaults are package data; credentials belong in the per-user secrets
panel.

The audit panel requires a signed-in publisher and shows registry events
available to that publisher.
