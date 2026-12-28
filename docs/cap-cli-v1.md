# `amcap` command v1

Install this project to expose the `amcap` console command. Every management and
inspection command supports `--json` for machine-readable output.

## Authoring and packaging

```powershell
amcap init weather-lookup
amcap init weather-tool --template python-tool --dir .\weather-tool
amcap validate weather-lookup
amcap test weather-lookup
amcap build weather-lookup --output weather-lookup.cap
```

`init` creates a complete Python tool package with a manifest, README, default
skill, entrypoint, and unit test. The default destination is `./<name>`;
`--dir <path>` selects another destination. `--template python-tool` selects
the starter template. Existing destinations are preserved unless `--force`
is passed. `validate` performs static
package validation. `test` validates first, then runs package-local pytest
tests when available, or unittest tests with Python's standard library when
pytest is not installed. `build` writes a validated `.cap` archive.

## Registry and publishing

`amcap register`, `amcap login`, and `amcap logout` manage the publisher session.
Credentials are prompted for and not included in JSON output. The CLI stores
the bearer token in its private `cli-config.json` under `--data-dir`. The data
directory defaults to `CAP_DATA_DIR` or `./.cap_data` in the current working
directory. Set `CAP_DATA_DIR` in the shell or project `.env` to share the same
location with the agent. Set `--registry-url` on a command, or save it through
login/register. The default URL is `http://127.0.0.1:8765`.

```powershell
amcap register --username alice --display-name "Alice Example"
amcap login --username alice
amcap publish .\weather-lookup
amcap search weather
amcap inspect org.example.weather
```

## Local installs and secrets

```powershell
amcap install org.example.weather --yes --env WEATHER_API_KEY=...
amcap list
amcap env set WEATHER_API_KEY=...
amcap env list
amcap env delete WEATHER_API_KEY
amcap uninstall org.example.weather
```

For install, list, uninstall, and env commands, `--user <id>` is optional.
When omitted, the CLI uses `CAP_USER_ID`, then the username saved by `amcap login`.
An explicit `--user` always takes precedence. Install accepts `--version`,
`--dry-run`, `--yes` or `--no-yes`,
`--allow-yanked`, and `--data-dir`. `--yes` approves all declared permission
scopes for that install; without it the CLI asks interactively when attached
to a terminal and otherwise grants nothing. `--no-yes` grants nothing. A
yanked version requires an explicit version and `--allow-yanked`.

`--env` and `amcap env set` store an encrypted per-user value. It is passed to a
capability only when that capability requested and received the matching
`environment.read` grant. `amcap env list` prints key names only. On platforms
without a host secret protector, encrypted environment storage requires a
host-provided `SecretProtector` through the Python API.

## MCP and diagnostics

```powershell
amcap mcp serve --transport stdio --user agent-42
amcap mcp status --user agent-42
amcap studio serve --registry-url http://127.0.0.1:8765
amcap doctor
```

The MCP server uses stdio JSON-RPC. `doctor` reports Python, data directory,
executor, secret protector availability, and registry health without printing
stored secrets or publisher tokens.

`amcap studio serve` starts the local browser-based registry and authoring UI.
See [the Web Studio guide](web-studio-v1.md) for its features and security
boundaries.
