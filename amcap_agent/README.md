# Portable task driven agent

This folder contains the local capability engine under `packages/`. It starts
with no installed capabilities and no bundled `.cap` archives. The agent
searches the configured central registry and installs a matching capability
only when a task needs one.

## Setup

```powershell
cd amcap_agent
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

The agent and bundled engine use only the Python standard library. Keep
`requirements.txt` for host-side third-party packages if the agent itself
needs any in the future. The agent uses the Groq Python SDK for planning and
conversation. In Auto Mode, each capability's declared pip dependencies are
installed into its private per-user, per-version environment.

Copy `.env.example` to `.env` and set `GROQ_API_KEY`. Existing process
environment values override `.env` entries. `GROQ_MODEL`, `CAP_MODE`,
`CAP_REGISTRY_URL`, and `CAP_USER_ID` can also be set there.

## Auto Mode

Auto Mode is the default. It searches using the task and its keywords, chooses
the highest ranked registry match, installs its latest active version, selects
a suitable tool, and runs it from the local install. The registry URL defaults
to `http://127.0.0.1:8765`.

```powershell
$env:CAP_MODE = "auto"
$env:CAP_REGISTRY_URL = "http://127.0.0.1:8765"
python agent.py --task "Create a report card image" --tool make_card --input-json '{"title":"Hello","subtitle":"Created from a task","filename":"task-card"}' --json
```

Start the continuous conversation loop with `python agent.py`. Each prompt is
sent to Groq for a capability or chat plan. If a capability is selected, the
agent returns its structured output. Type `/mode manual` to restrict planning
to installed tools, `/mode auto` to enable registry acquisition, or `/quit` to
exit.

Pass `--input-json` when a tool needs structured values that the task text
cannot fill. If the chosen tool accepts a `task`, `query`, `prompt`, `text`, or
`request` field, the agent fills that field from the task. The agent asks before
granting requested permissions when run in an interactive terminal.

## Manual Mode

Manual Mode never contacts the registry and uses only capabilities already
installed for the selected user. Since this folder starts empty, requests for
uninstalled tools return an `amcap install <capability-id> --user <id>` hint.

```powershell
$env:CAP_MODE = "manual"
python agent.py --list
```

`CAP_USER_ID` chooses the local user. If it is unset, the agent uses the
publisher username saved by `amcap login`, then falls back to `amcap-user`.
The agent and `amcap` share the data root from `CAP_DATA_DIR`, or
`./.cap_data` in the current working directory, with runtime state under its
`runtime/` subdirectory. Use the same working directory or set `CAP_DATA_DIR`
to the same path in both processes.
