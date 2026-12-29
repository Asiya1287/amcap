# Capability discovery and local execution v1

`CapabilityDiscovery` combines the current user's installed capabilities with optional public registry search results. Local discovery is always available from the runtime database. Registry traffic occurs only when the caller passes `include_registry=True` and the discovery object has a registry URL.

```python
from capability_system import CapabilityDiscovery

discovery = CapabilityDiscovery(runtime, "https://registry.example.org")
online = discovery.discover("host-user-42", "weather")
offline = discovery.discover("host-user-42", "weather", include_registry=False)
```

Candidates are ranked by exact ID/name, ID/name prefix, name containment, description match, then whether they are already installed. Ties sort by capability ID. Registry search also indexes package tags. Local results include installed version and local provenance; matching registry results add publisher and latest registry version information. A registry failure leaves local candidates in the response and sets `registry_error`.

Skills Only capabilities are discovered and installed like tool capabilities.
Their skill files contain instructions for an agent to read and apply; they do
not declare callable entrypoints. Skills + Tools packages can provide the same
instructions alongside structured local tool calls.

## Local execution

`CapabilityRuntime.execute_tool(user_id, capability_id, tool_name, tool_input)` uses the installed package and current user permission grants in local runtime state. It does not create a registry client or make a network request to the registry. Discovery and execution are separate: a host can install a verified archive once, then run local calls with registry discovery disabled or with no registry URL configured.

Inputs are finite JSON data and are validated against the tool's supported inline schema. Results must also be finite JSON data. Structured values are limited to 16 MiB. Invalid arguments, undeclared tools, or non-JSON results fail as runtime errors.

Execution uses `SubprocessSandboxExecutor` by default for local MVP and development use. It launches a fresh Python process with `cwd` set to the per-user working directory, sends validated object inputs as keyword arguments to the declared function, and returns normalized JSON output. Its timeout is configurable with `SubprocessSandboxExecutor(timeout_seconds=...)`. The executor replaces the child environment with the plan's declared defaults and the current user's explicitly granted secrets. It does not merge in `os.environ`. Tool stdout is kept separate from the JSON protocol, and failed calls raise `ToolExecutionError` with bounded stdout and stderr details.

The runtime creates a private per-user, per-capability, per-version environment directory. The executor uses its installed Python interpreter when present (`Scripts/python.exe` on Windows, `bin/python` elsewhere); otherwise it uses the configured interpreter, defaulting to the current Python for development. The host's dependency installer should provision `runtime.dependencies` into that environment before use. Packages already installed there work offline. The runtime never downloads or resolves packages during a tool call.

`SubprocessSandboxExecutor` provides process isolation and environment sanitization, not an OS-enforced filesystem, network, or process sandbox. Hosts that need those boundaries should inject a stricter implementation of the pluggable `SandboxExecutor` protocol. The registry is never involved in local execution.
