# `cap` command v1

Install this project to expose the `cap` console command. Every management and
inspection command supports `--json` for machine-readable output.

## Authoring and packaging

```powershell
cap init weather-lookup
cap validate weather-lookup
cap test weather-lookup
cap build weather-lookup --output weather-lookup.cap
```

`init` creates a valid Python starter package. `validate` performs static
package validation. `test` validates first, then runs package-local pytest
tests when a `tests` directory is present. `build` writes a validated `.cap`
archive.

## Registry and publishing

`cap register`, `cap login`, and `cap logout` manage the publisher session.
Credentials are prompted for and not included in JSON output. The CLI stores
the bearer token in its private `cli-config.json` under `--data-dir` (default
`~/.capability-system`). Set `--registry-url` on a command, or save it through
login/register. The default URL is `http://127.0.0.1:8765`.

```powershell
cap register --username alice --display-name "Alice Example"
cap login --username alice
cap publish .\weather-lookup
cap search weather
cap inspect org.example.weather
```

## Local installs and secrets

```powershell
cap install org.example.weather --user agent-42 --yes --env WEATHER_API_KEY=...
cap list --user agent-42
cap env set WEATHER_API_KEY=... --user agent-42
cap env list --user agent-42
cap env delete WEATHER_API_KEY --user agent-42
cap uninstall org.example.weather --user agent-42
```

Install accepts `--version`, `--dry-run`, `--yes` or `--no-yes`,
`--allow-yanked`, and `--data-dir`. `--yes` approves all declared permission
scopes for that install; without it the CLI asks interactively when attached
to a terminal and otherwise grants nothing. `--no-yes` grants nothing. A
yanked version requires an explicit version and `--allow-yanked`.

`--env` and `cap env set` store an encrypted per-user value. It is passed to a
capability only when that capability requested and received the matching
`environment.read` grant. `cap env list` prints key names only. On platforms
without a host secret protector, encrypted environment storage requires a
host-provided `SecretProtector` through the Python API.

## MCP and diagnostics

```powershell
cap mcp serve --transport stdio --user agent-42
cap mcp status --user agent-42
cap studio serve --user agent-42 --registry-url http://127.0.0.1:8765
cap doctor
```

The MCP server uses stdio JSON-RPC. `doctor` reports Python, data directory,
executor, secret protector availability, and registry health without printing
stored secrets or publisher tokens.

`cap studio serve` starts the local browser-based registry and authoring UI.
See [the Web Studio guide](web-studio-v1.md) for its features and security
boundaries.
