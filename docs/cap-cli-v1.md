# `amcap` command v1

Install this project to expose the `amcap` console command. Every management and
inspection command supports `--json` for machine-readable output.

## Authoring and packaging

```powershell
amcap init weather-lookup
amcap validate weather-lookup
amcap test weather-lookup
amcap build weather-lookup --output weather-lookup.cap
```

`init` creates a valid Python starter package. `validate` performs static
package validation. `test` validates first, then runs package-local pytest
tests when a `tests` directory is present. `build` writes a validated `.cap`
archive.

## Registry and publishing

`amcap register`, `amcap login`, and `amcap logout` manage the publisher session.
Credentials are prompted for and not included in JSON output. The CLI stores
the bearer token in its private `cli-config.json` under `--data-dir` (default
`~/.capability-system`). Set `--registry-url` on a command, or save it through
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
amcap install org.example.weather --user agent-42 --yes --env WEATHER_API_KEY=...
amcap list --user agent-42
amcap env set WEATHER_API_KEY=... --user agent-42
amcap env list --user agent-42
amcap env delete WEATHER_API_KEY --user agent-42
amcap uninstall org.example.weather --user agent-42
```

Install accepts `--version`, `--dry-run`, `--yes` or `--no-yes`,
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
amcap studio serve --user agent-42 --registry-url http://127.0.0.1:8765
amcap doctor
```

The MCP server uses stdio JSON-RPC. `doctor` reports Python, data directory,
executor, secret protector availability, and registry health without printing
stored secrets or publisher tokens.

`amcap studio serve` starts the local browser-based registry and authoring UI.
See [the Web Studio guide](web-studio-v1.md) for its features and security
boundaries.
