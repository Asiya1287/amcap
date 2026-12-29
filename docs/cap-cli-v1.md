# Command line tools

This repository exposes two command line interfaces with different jobs. Use
`amcap` for day-to-day author and operator workflows: publishing, discovery,
per-user installation, secrets, and the local MCP endpoint. Use
`python -m capability_system` for lower-level package/archive operations and
running the registry or reference MCP process. The commands are not aliases.

## `amcap` author and operator CLI

Install this project from the repository root to expose the `amcap` console
command:

```powershell
python -m pip install -e .
```

Every management and inspection command supports `--json` for machine-readable
output. Errors with `--json` are emitted as a JSON object with an `error` field.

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
amcap env default-set org.example.weather WEATHER_API_KEY=...
amcap env default-list org.example.weather
amcap env default-delete org.example.weather WEATHER_API_KEY
amcap uninstall org.example.weather
amcap upgrade org.example.weather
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
`environment.read` grant. `amcap env list` prints key names only. `env
default-set` stores an encrypted local fallback secret for that capability;
user values take precedence and neither value is published. On platforms
without a host secret protector, encrypted environment storage requires a
host-provided `SecretProtector` through the Python API.

## MCP and diagnostics

```powershell
amcap mcp serve --transport stdio --user agent-42
amcap mcp status --user agent-42
amcap doctor
```

The MCP server uses stdio JSON-RPC. `doctor` reports Python, data directory,
executor, secret protector availability, and registry health without printing
stored secrets or publisher tokens.

The Web Studio is a separate Vite frontend. Start the registry and agent APIs,
then run `cd web && npm install && npm run dev`; see
[the Web Studio guide](web-studio-v1.md) for configuration and security
boundaries.

## `capability-system` lower-level CLI

Publisher and agent operator are platform workflows, not separate account
types. A registry account is a publisher identity; its username is also the
default CLI user ID and the Web Studio Playground user ID.

Run these commands from the repository root (or an installed environment that
can import the package):

```powershell
python -m capability_system validate .\weather-lookup
python -m capability_system pack .\weather-lookup .\weather-lookup.cap
python -m capability_system unpack .\weather-lookup.cap .\weather-unpacked
python -m capability_system serve --database registry-data\registry.sqlite3 --storage registry-data --host 127.0.0.1 --port 8765
python -m capability_system mcp --root .cap_data --user agent-42 --mode manual
```

`validate` performs static package checks. `pack` validates and creates a safe
`.cap` archive; `unpack` safely extracts one into a new directory. `serve`
starts the HTTP registry service. `mcp` runs the local MCP server over stdio
with the selected user and Auto or Manual mode. These commands expose the
reference implementation primitives; they do not provide `amcap`'s publisher
session, user defaults, or operator-friendly command flow.
