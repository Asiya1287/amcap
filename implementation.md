# AMCAP implementation plan

**Status — revised plan.** The approved trusted-code model replaces the original sandbox requirement. Permissions are advisory for native Python code.

AMCAP has two deployment boundaries. The centrally hosted registry and Studio distribute public, immutable releases. The user's machine builds, tests, installs and executes them. The CLI, Studio and Python integrations all call the same local runtime.

## 1. Proposed architecture

| Component | Stack | Responsibility |
| --- | --- | --- |
| Shared package library | Python 3.12, safe YAML loader, JSON Schema 2020-12 | One manifest schema, archive validator and error format for clients and server |
| Registry | FastAPI, SQLAlchemy, Alembic, MySQL, persistent artifact directory | Accounts, ownership, public search, release metadata, validated archives and downloads |
| Local runtime | Installable Python library, SQLite, private directories, OS credential store | User identity, policy, dependencies, installations, execution and history |
| Local runner | Native Python subprocess, no Docker, virtual environment or OS sandbox | Trusted code only, with timeouts and structured inputs and results |
| CLI and hosted Studio | Typer, React, TypeScript, Vite | Developer and user workflows through the SDK and a paired local connection |
| Playground agent | Local LangGraph with ChatGroq from langchain-groq | Groq inference and local tool selection, approval and execution |

Use one repository with shared Python modules, a separate registry service and one web app. Keep server and agent dependencies out of the base SDK. Start with one registry instance, MySQL-backed search and native development commands. Use `@trailhq/trail-code` for repository context during development.

```text
Hosted React Studio ── HTTPS ── Registry API ── MySQL + public archives
       │                            ▲
       │ paired browser session     │ HTTPS for registry operations
       ▼                            │
Local bridge ──────────────── CapabilityManager ── SQLite + local packages
       │                            ▲        └── native Python tools
       └── LangGraph ── Groq        └── CLI and Python agents
```

**Hosted Studio.** Serve the UI and registry API over HTTPS. Browsing, registration, login and editing work without a local runtime. For testing, building, publishing and the agent playground, start `amcap connect` locally. Pair the browser using a one-time code, explicit local consent and a short-lived registry proof for the same account. Bind the bridge only to loopback. Verify host, exact Studio origin, session and user on each call. Expire sessions on disconnect, logout or timeout. No generic shell or arbitrary path endpoint.

Keep trust decisions in the local client. Show the package digest before approving a public release or running an edited draft. The hosted site cannot approve its own code. If pairing or browser local-network access fails, show reconnection steps and allow export for the CLI. Test pairing early on supported browsers. The registry has no tool execution endpoint.

## 2. Package and release lifecycle

1. **Author.** Scaffold `capability.yaml`, skill documents, Python tools, optional workflows and test fixtures. Include a schema version, namespaced ID, semantic version, description, tags, properties, configuration, required user inputs, secret names, permissions and dependencies. Tools declare entry points and JSON input/output schemas. Start with ordered workflow steps and explicit input mappings.
2. **Validate.** Check schema, unique identifiers, file references, workflow links, dependency constraints and test definitions without importing package code. Reject unsafe YAML, duplicate keys and excessive input sizes. Report the file and field for each error.
3. **Resolve.** Resolve `dependencies.python_packages` and transitive dependencies for each supported Python and OS target, ignoring packages already installed on the host. Lock wheel versions and SHA-256 hashes from an approved index. Reject arbitrary URLs, installer flags and unsupported distributions with actionable errors. Pin referenced capabilities by version and digest, detect cycles and evaluate their permissions separately.
4. **Build and test.** Build a deterministic ZIP from declared files, locks and a file checksum manifest. Run trusted tests locally against those exact bytes with locked dependencies and mock secrets. Standalone `test`, `build` and `publish` share the same preparation steps. The CLI and Studio require passing tests for the artifact being published.
5. **Publish.** Authenticate the publisher and check namespace ownership. The server independently validates metadata, archive contents and checksums, computes the archive SHA-256 and stores the release under an immutable ID and version. Treat client test results as publisher reports. Reject conflicting uploads, make identical retries safe and clean up failed uploads.
6. **Distribute.** Search by text, tags and tool names. Return versions, requirements, permissions and digests before download. Owners can yank a release to exclude it from new installs. Installed copies retain offline functionality. Report yanks on explicit online checks.

**Archive rules** apply during packaging, upload and installation. Reject absolute, drive-qualified and UNC paths, traversal using either separator, symlinks, special entries, ambiguous names, duplicate or case-colliding paths and undeclared files. Limit entry count, compressed and expanded sizes. Extract only into a fresh private directory with containment checks. Verify the registry digest before extraction and every payload hash before activation.

## 3. Local security and lifecycle

| Stage | Required behavior |
| --- | --- |
| Establish identity | Bind one verified AMCAP account to the OS login. Resolve `user_id` from this protected profile. Reject mismatched accounts and caller-supplied overrides. Keep local access available offline without refreshing a registry token. |
| Authorize | Require local trust in the exact release and its locked dependencies. Deny filesystem, network and secret requests through AMCAP by default. Intersect declarations with local policy and user grants. Bind grants to user, artifact and scope. Recheck before each run. |
| Install | Lock per user and capability, download to staging and verify. Fetch matching wheels, check hashes and install with pip into the release's own dependency directory using `--target`, `--no-index`, `--no-deps` and a complete hash lock. Leave global Python packages unchanged. Activate atomically after readiness checks. Preserve the previous version on failure. |
| Load and run | Read verified local metadata and skills. Return callable wrappers. Validate arguments, launch a normal Python child with only the required import paths and a minimal environment, validate results and record a redacted outcome. Keep tool imports out of the agent, CLI and web processes. |
| Finish or recover | Track pending approval, running, succeeded, failed, cancelled and timed-out tasks. Check ownership on every read, start, retry and cancellation. Stop managed processes and clean temporary files on exit. Reconcile interrupted jobs at startup. |
| Maintain | Verify integrity, upgrade through staging, roll back to a verified version or uninstall. Block removal during active runs or while dependents require the release. Revoke removed grants, clear unused dependencies and offer explicit per-user history and secret deletion. |

**User boundary.** Scope installations, caches, tasks, workspaces, approvals, settings and secret references by `user_id`. Enforce ownership in storage queries and restrict local data to the OS login. Logging into another account in Studio gives no access to the existing local profile.

**Trust boundary.** Public availability and valid checksums do not establish trust. Ordinary Python runs with the OS user's rights. Code, including tests and wheels, can directly use files, the network and credentials accessible to that account. AMCAP can restrict its own APIs and what it passes to tools. It cannot enforce a system-wide deny policy or contain malicious code. A subprocess provides error handling and cancellation only. Never auto-trust search results, model output or a newer release.

**Workflows and secrets.** The runtime validates each step's inputs, checks its permissions and runs it as a child of the user's task. Stop on failure or cancellation. Require explicit retry for steps with side effects. Let users set, replace and revoke secret values in the OS credential store. Keep values out of manifests, prompts, logs and task history.

**Offline guarantee.** After installation, CLI and SDK listing, loading, inspecting requirements and local execution use only local state. Disable implicit registry checks and dependency downloads. Missing or corrupt resources produce a local repair error. Hosted Studio, Groq inference and tools that depend on remote services require connectivity.

## 4. Interfaces

- **Registry API** under `/v1` with OpenAPI documentation. Provide registration, login, logout, token revocation, account lookup, search, package details, versions, publish, download, yank, health and readiness. Store users, hashed credentials, sessions, packages, owners, releases and artifact references. Use TLS, rate limits, upload quotas and authorization checks. Back up metadata and artifacts together and test restoration.
- **CLI** supports `register`, `login`, `logout`, `init`, `validate`, `test`, `build`, `publish`, `search`, `show`, `install`, `list`, `verify`, `run`, `upgrade`, `rollback` and `uninstall`. Include approvals, secrets, history and separate local and registry status checks. Provide stable exit codes and JSON output.
- **Manual SDK** exposes `CapabilityManager` with explicit `install`, `list_installed`, `load_skills`, `load_tools`, `get_user_requirements` and `execute`. Return structured errors and missing configuration or secret names without secret values.
- **Auto SDK** matches task text or structured requirements against installed capabilities first. Search online when needed and allowed using capability names, tags or approved search terms. Never send raw tasks to the registry. Request clarification on ambiguous matches. Automatically install and execute trusted releases with preapproved permissions. Pause for explicit local approval of each new digest before first execution, including dependencies. Return pending approvals or missing inputs to the caller.
- **Integrations** start with plain Python callables and JSON schemas. Demonstrate CrewAI and LangGraph integration and expose the same authorized tools through a local MCP stdio adapter. Keep framework dependencies optional.
- **Studio** provides registration and login, catalog and version comparison, a capability editor with validation, test results and publishing, and a playground for task discovery, approvals, execution, cancellation and personal history. Show offline, empty, loading, denied and error states.
- **Playground** runs LangGraph locally. Use the user's locally configured Groq API key and a configurable tool-calling model. Disclose which prompts, tool schemas and selected results go to Groq. Route all proposed actions through `CapabilityManager`. Treat skill text and results as untrusted input. Limit iterations, handle provider errors and support cancellation. Never send stored credentials to the model.

## 5. Delivery order and acceptance checks

| Phase | Deliverable | Exit check |
| --- | --- | --- |
| 1 | Schema, sample capability, archive library and validation CLI | Valid fixture round-trips. Malformed manifests, traversal, links, oversized archives and tampering fail. |
| 2 | Local runner, dependency resolver, manual SDK and CLI | Test, build and install a capability with a package absent from the host. Restart offline and run it with no registry or index. Verify trust checks, denied AMCAP requests and timeouts. |
| 3 | MySQL registry, accounts, distribution and bridge prototype | Register, publish, search, install on another machine and yank. Prove the server never imports uploaded code. Test ownership, retries, browser pairing, replay and wrong-origin requests. |
| 4 | Auto mode, approvals, lifecycle operations and integrations | Test discovery, ambiguity, first-use approval, automatic reuse, revocation, upgrades, rollback, uninstall and cross-user access attempts. Exercise LangGraph with mocked Groq responses and an opt-in live smoke test. |
| 5 | Hosted Studio and release readiness | Run browser tests for authoring through playground execution. Test account mismatch, disconnect, cancellation and provider failure. Repeat offline checks, restore a backup and document setup, risks and troubleshooting. |

Run unit, integration and end-to-end tests as each phase lands. Exercise Windows and Linux natively. A release must pass offline, user-scoping, dependency, trust and malicious-archive tests.

## 6. Scope and remaining design choices

The first release supports public packages, owner-only publishing, one account per OS login, Python tools, sequential workflows and wheel dependencies. Source builds, branching workflows and other languages are outside this release.

The proposed connection uses a paired local bridge for hosted Studio and a user-provided Groq key for local LangGraph orchestration. These choices keep execution and key management on the user's machine.

References include [Python audit-hook limits](https://docs.python.org/3/library/sys.html#sys.addaudithook), [pip secure installs](https://pip.pypa.io/en/stable/topics/secure-installs/) and [LangChain chat model integrations](https://docs.langchain.com/oss/python/integrations/chat).
