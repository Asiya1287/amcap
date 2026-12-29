# Capability Package Format v1

## Goals and boundaries

The format describes installable, independently discoverable capabilities for agent hosts. It does not prescribe an agent framework, tool transport, dependency installer, or sandbox implementation. Hosts must enforce the declared permissions when running code. A manifest is a request for access, not a grant.

The package root contains one UTF-8 JSON file named `capability.json`, any referenced skill instruction files, and tool implementation files. A distributable package uses a `.cap` extension and the ZIP file format. All archive member names use `/` separators.

```text
weather/
├── capability.json
├── skills/
│   └── forecast.md
└── src/
    └── weather.py
```

Unknown top-level manifest keys are errors in v1. Strings are Unicode. Paths are relative to the package root, must be canonical POSIX paths, and may not contain `.` or `..` segments, backslashes, drive prefixes, or absolute roots.

## Manifest fields

| Field | Required | Meaning |
| --- | --- | --- |
| `format_version` | yes | Exactly `1.0`. |
| `id` | yes | Stable reverse-DNS-like identifier, lowercase ASCII, such as `org.example.weather`. |
| `name` | yes | Human-readable capability name. |
| `version` | yes | Semantic version `MAJOR.MINOR.PATCH`, with optional prerelease/build suffixes. |
| `description` | yes | Short description. |
| `license` | yes | SPDX identifier or `LicenseRef-*`. |
| `tags` | no | Unique lowercase discovery labels, such as `date-time` or `project-planning`. |
| `skills` | yes | List of instruction documents, each with `name`, `description`, and `path`. An empty list is valid. |
| `tools` | yes | List of callable tool declarations. An empty list is valid. |
| `runtime` | yes | Python version range and pip dependency requirements. |
| `permissions` | yes | Explicit least-privilege access request. Empty lists request no access. |
| `environment_defaults` | yes | Default environment values for declared environment names. Defaults must not contain credentials. |
| `end_user_requirements` | yes | Setup, account, credential, or other requirements that a host should explain to the end user. |

There is no separate `type` field in the manifest. Web Studio's **Skills Only** choice writes skill entries and no tools; **Skills + Tools** writes skill entries and callable tools. In both Studio modes, skills are instruction text, not executable code. Discovery uses the manifest's IDs, name, description, tags, and tool metadata.

### Skills

Each skill has a unique lowercase `name`, nonempty `description`, and `path` to a UTF-8 Markdown document. Skills contain agent-facing instructions, not executable setup hooks. The host decides how to expose skill text to an agent.

### Callable tools

Each tool has a unique lowercase `name`, nonempty `description`, a Python `implementation`, and an `input_schema` using the inline JSON Schema v1 subset below. An implementation is written as `relative/python/file.py:top_level_function`. The source must parse and declare that function at module top level. Validation does not import the module, resolve dependencies, or inspect runtime behavior.

Tool schemas use JSON Schema 2020-12 semantics for these keywords: `$schema`, `title`, `description`, `type`, `properties`, `required`, `additionalProperties`, `items`, `enum`, `const`, `default`, `minimum`, `maximum`, `exclusiveMinimum`, `exclusiveMaximum`, `minLength`, `maxLength`, `pattern`, `minItems`, `maxItems`, `uniqueItems`, `minProperties`, and `maxProperties`. Supported types are `object`, `array`, `string`, `number`, `integer`, `boolean`, and `null`. Schemas are inline; `$ref` and unknown keywords are rejected so validation stays local and predictable. A tool schema should normally have `type: object` at its root.

### Runtime and pip dependencies

`runtime.python` is a version constraint string (for example `>=3.11,<4`). `runtime.dependencies` is a list of pip requirement strings in the v1 static subset: package names, optional extras, and version specifiers/ranges. Direct URLs, local paths, pip options, and environment markers are not allowed. This prevents a manifest from smuggling installer flags or network locations into a host. Dependencies are declarations only; validation never installs them.

### Permission requests

All permission scopes are package-relative or exact-name allowlists. Omitted items mean no access.

```json
"permissions": {
  "filesystem": {"read": ["data/**"], "write": ["data/cache/**"]},
  "network": {"connect": ["api.example.org"]},
  "process": {"execute": ["git"]},
  "environment": {"read": ["EXAMPLE_API_KEY"]}
}
```

Filesystem patterns are canonical relative paths. `*` is allowed only as the final `/**` suffix to cover descendants. Network entries are exact DNS hostnames (no wildcard, URL, port, or scheme). Process entries are executable basenames. Environment entries are uppercase application variable names; runtime-reserved names such as `PATH`, `HOME`, `SYSTEMROOT`, `TEMP`, `PYTHONPATH`, `LD_PRELOAD`, and `DYLD_*` are rejected. Hosts should grant only the requested access they can enforce and should isolate each capability's filesystem and process scope.

### Environment defaults and end-user requirements

`environment_defaults` maps environment variable names to string, number, boolean, or null values. Every name must also appear in `permissions.environment.read`. Do not place secrets in defaults.

Published package contents are downloadable from the Registry, so never put a real credential in `environment_defaults`. For local encrypted fallback secrets, use Web Studio's **Capability default secrets** or `amcap env default-set`; those values stay in the host runtime and are not packaged or published. A per-user secret overrides a local default with the same name.

An `end_user_requirements` item has `id`, `description`, `kind`, `required`, and optionally `env`. `kind` is one of `configuration`, `credential`, `account`, `hardware`, or `consent`. Credential requirements must name an environment variable with `env`; that variable must be in the environment read permission list. Hosts should collect credentials through their own secure secret flow and avoid writing them into package files or archives.

## Complete example

```json
{
  "format_version": "1.0",
  "id": "org.example.weather",
  "name": "Weather Lookup",
  "version": "1.2.0",
  "description": "Looks up current weather for a named place.",
  "license": "MIT",
  "skills": [
    {
      "name": "weather-lookup",
      "description": "Guidance for choosing a place and presenting weather results.",
      "path": "skills/forecast.md"
    }
  ],
  "tools": [
    {
      "name": "current_weather",
      "description": "Return current weather for a place.",
      "implementation": "src/weather.py:current_weather",
      "input_schema": {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "properties": {
          "place": {"type": "string", "description": "City or place name.", "minLength": 1},
          "units": {"type": "string", "enum": ["metric", "imperial"], "default": "metric"}
        },
        "required": ["place"],
        "additionalProperties": false
      }
    }
  ],
  "runtime": {
    "python": ">=3.11,<4",
    "dependencies": ["httpx>=0.27,<1"]
  },
  "permissions": {
    "filesystem": {"read": [], "write": []},
    "network": {"connect": ["api.example.org"]},
    "process": {"execute": []},
    "environment": {"read": ["EXAMPLE_API_KEY", "WEATHER_UNITS"]}
  },
  "environment_defaults": {"WEATHER_UNITS": "metric"},
  "end_user_requirements": [
    {
      "id": "api-key",
      "description": "An API key for api.example.org.",
      "kind": "credential",
      "required": true,
      "env": "EXAMPLE_API_KEY"
    }
  ]
}
```

## Static validation rules

Validators must reject malformed JSON (including duplicate object keys), unsupported manifest keys, invalid identifiers/versions, duplicate skill or tool names, missing references, invalid tool schema structures, unsafe paths, invalid dependency strings, and permission values outside the declared allowlists. Python tool files may be parsed with a syntax parser and checked for a top-level function declaration. Package code, setup hooks, and dependencies must never be executed during validation.

Web Studio adds a separate rule-based security scan before publishing. Its high and critical findings block the Studio publish flow, but the scan cannot prove that instructions or code are safe. `amcap test` runs package tests and static validation; it is not the Web Studio security scan. The Registry also performs package validation but does not run packages or the Studio scan.

## Archive safety

A `.cap` archive contains regular files and optional directory entries only. Packagers reject symlinks and special files. Extractors reject absolute paths, drive/UNC paths, traversal segments, backslashes, duplicate/case-colliding names, symlinks, special file types, encrypted members, and archives over configured entry/size limits. Extraction does not honor stored permissions or create links, and it must not overwrite an existing destination.

The reference archiver defaults to at most 4,096 entries, 64 MiB per file, 256 MiB total expanded size, and a 1,000:1 compression ratio per member. Hosts may choose stricter limits.
