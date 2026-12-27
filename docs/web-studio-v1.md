# Local Web Studio v1

Run the local browser interface with:

```powershell
cap studio serve --user desktop-user-42 --registry-url http://127.0.0.1:8765
```

Open `http://127.0.0.1:8766`. The server binds to loopback by default. It
provides registry search and inspection, publisher registration and login,
capability authoring and publishing, local per-user secret management, and
publisher audit events.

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
available to that publisher. Local runtime operations remain isolated to the
user passed to `--user`.

## Runnable samples

* `samples/text-note` writes a UTF-8 text file into the capability's isolated
  working directory.
* `samples/image-card` installs Pillow and generates a PNG file.
* `samples/doc-report` installs `python-docx` and generates a Word document.

Validate and package any sample with `cap validate samples/text-note` and
`cap build samples/text-note`. The two document/image samples declare their
external pip dependencies in the manifest; Auto Mode provisions them into
per-install venvs.
