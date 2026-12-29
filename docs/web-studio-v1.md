# Web Studio

Web Studio is a Vite + React frontend in `web/`. It calls the Registry API and
Agent API directly from the browser; there is no Python Studio server or
`amcap studio serve` command.

## Start the services

Follow the [root setup guide](../README.md) to create the Python environment,
install dependencies, and configure `.env`. Start the registry and Agent API in
separate terminals from the repository root:

```powershell
python -m capability_system serve
python -m amcap_agent.agent_api
```

Then start the frontend in another terminal:

```powershell
Set-Location web
Copy-Item .env.example .env # only needed once
npm install                 # only needed once
npm run dev
```

Open [http://127.0.0.1:5173](http://127.0.0.1:5173). The dev server binds to
loopback. Its API URLs come from `web/.env`:

```dotenv
VITE_REGISTRY_URL=http://127.0.0.1:8765
VITE_AGENT_URL=http://127.0.0.1:8001
```

These variables are public browser configuration. Do not place API keys,
passwords, or secret values in them. The Registry API permits local browser
origins; the Agent API permits the Studio origin on port 5173.

## Use the Studio

- **Browse:** Search the public registry, filter capabilities, and inspect
  metadata, versions, tags, tools, input schemas, and permissions.
- **Author & publish:** Create a **Skills Only** package or a **Skills + Tools**
  package. Add instructions, and for tool packages add Python source, an input
  schema, dependencies, permissions, defaults, and tests. Run **Validate** and
  **Test** on the current draft before publishing. Published versions are
  immutable; only the original publisher can publish a later version.
- **User secrets:** Store per-user environment values. The list shows key names,
  never values. These secrets override same-named package defaults at runtime.
- **Capability default secrets:** Store encrypted local fallback values for a
  capability. They stay in the local runtime store and are never included in a
  published package or sent to the registry.
- **Audit log:** Review registry events visible to the signed-in publisher.
- **Agent Playground:** In **Chat**, submit tasks as the signed-in publisher.
  Watch concise agent activity, review **History**, inspect task logs and
  results, and view or upgrade that user's installed capabilities. Permission
  requests can be approved or rejected; enabling automatic approval grants the
  requested scopes for that task.
- **Account:** Review the signed-in publisher details.

Protected tabs and pages require sign-in. Browsing remains available while
signed out. The Playground's user ID is the logged-in publisher username; it
is not a separate field to configure.

## Validate, test, and publish behavior

Validate checks the draft manifest, package paths, tool schema, defaults,
permissions, and Python entrypoint syntax. It does not import or execute
capability code.

Test runs the Studio's rule-based security scan. High and critical findings
block publishing. For Skills Only packages, the test verifies instructions
and the security scan. For Skills + Tools packages, a disposable browser
Python worker checks syntax and runs the developer's unit tests, then applies
the security result. Tests run on the current draft; editing it requires a new
validation and test before publishing. These checks reduce risk but are not a
proof that code or instructions are safe.

The Registry independently validates uploaded package structure and archives.
It does not run capability code or dependencies.

## Secrets and local data

Secret values are submitted to the local Agent API and stored through the
runtime's local secret protector. Responses and key lists omit values. On
Windows, the default protector uses DPAPI. Other platforms need a host-provided
authenticated-encryption `SecretProtector` for the Python runtime. Do not use
public `environment_defaults` for credentials.

The Agent API defaults to loopback and has no independent publisher
authentication: the browser supplies the user ID. CORS is a browser-origin
rule, not authentication. Keep the API on a trusted local machine; do not bind
it to a network interface without adding an authenticated access layer.

## Browser tests

```powershell
npm run build
npx playwright install chromium
npm run test:e2e
```

Playwright starts the Vite server and uses mocked Registry and Agent APIs for
repeatable UI workflow tests. It does not replace live service integration
testing.
