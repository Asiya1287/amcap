# Capability Package Format

This repository contains a framework-independent v1 capability package format and a small Python reference validator/archiver. A package is a directory rooted at `capability.json`; a distributable `.cap` file is a ZIP archive of that directory.

## Commands

```powershell
python -m capability_system validate path\to\capability
python -m capability_system pack path\to\capability output.cap
python -m capability_system unpack input.cap extracted-capability
python -m capability_system serve --database registry-data\registry.sqlite3 --storage registry-data
```

`validate` never imports or executes files from a capability. It checks the manifest, referenced files, tool input schemas, permission declarations, dependency strings, and Python tool syntax/declarations. `pack` and `unpack` reject symlinks and unsafe paths. Extraction refuses to overwrite an existing destination.

See [the v1 format specification](docs/package-format-v1.md) for the normative layout, fields, security rules, and complete example.
The centralized HTTP registry API and deployment model are documented in [the registry service spec](docs/registry-service-v1.md).
Per-user installation, permission grants, upgrade escalation checks, and secret-safe execution plans are documented in [the runtime isolation spec](docs/runtime-isolation-v1.md).
Candidate discovery and offline structured tool execution are documented in [the discovery and execution spec](docs/discovery-and-execution-v1.md).
Unified Auto/Manual local management, MCP, and LangChain/LangGraph integration are documented in [the local manager spec](docs/local-manager-v1.md).
The repository has two distinct command-line tools: `amcap` is the author and
operator CLI, while `python -m capability_system` exposes lower-level
`validate`, `pack`, `unpack`, `serve`, and `mcp` commands. See the
[CLI guide](docs/cap-cli-v1.md) for when to use each one.
Runnable examples are in [samples](samples/), and the local Web Studio is described in [the Studio spec](docs/web-studio-v1.md).

