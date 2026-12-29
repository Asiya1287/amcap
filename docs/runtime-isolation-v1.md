# Per-user runtime isolation v1

`CapabilityRuntime` installs validated packages under a host user key and builds a least-privilege execution plan for each tool call. It keeps one current version per user and capability while preserving each installed version as an immutable directory.

```python
from capability_system import CapabilityRuntime

runtime = CapabilityRuntime("runtime-data")
result = runtime.install_archive(
    "host-user-42",
    "weather-1.2.0.cap",
    approved_permissions=[
        "network.connect:api.example.org",
        "environment.read:EXAMPLE_API_KEY",
    ],
)
```

The stable user ID comes from the host's authenticated user session. The runtime hashes it before using it in database rows or storage paths. Installed package files and working directories are stored below separate user roots. On POSIX, the runtime root and user directories are restricted to mode `0700` and the SQLite database to `0600`. On Windows, the host must place the runtime root under an ACL that only the service identity can access.

## Permission grants and upgrades

Package requests are converted to scopes such as `filesystem.read:data/**`, `network.connect:api.example.org`, and `environment.read:EXAMPLE_API_KEY`. A new install receives no grants by default. The host passes the user's explicit approved scopes in `approved_permissions`; a grant cannot be broader than the package request. Partial grants are allowed, and operations outside the granted/requested intersection remain denied.

For upgrades, `install_archive` compares the new request with the current installed version. A broader filesystem scope, new network host, new executable, or new environment name raises `PermissionEscalation` with the added scopes. The host can show those scopes to the user and retry with `acknowledge_escalation=True`. This acknowledgment does not grant access by itself; the host must also include the user's approved scopes. `set_permission_grants` replaces the current grants and can revoke them later.

`can_access(user_id, capability_id, operation_scope)` checks an individual operation against both the installed package request and the user's grant. The sandbox executor receives the full effective scope list and must enforce it for file, network, and process operations at the operating-system boundary.

## Environment values and secrets

The execution environment starts empty. The runtime never copies `os.environ` or any host process environment into a capability plan. It adds only environment names that are both requested in the current manifest and covered by that user's grants. Public package defaults are converted to environment strings; `null` means omit the variable. A stored user secret with the same name overrides the package default. `set_local_default_secret` provides a separate encrypted host-local fallback for a capability, and the user secret overrides that value too. Local default secrets are never included in a package archive.

User secrets are stored per hashed user ID, capability ID, and environment name. `set_secret` only accepts names declared by the installed package and granted to that user. Local defaults are stored separately by capability and environment name. On Windows, the default protector uses DPAPI with additional entropy tied to the user/capability/name tuple. Other platforms must provide a `SecretProtector` that supplies authenticated encryption. The runtime database stores ciphertext, never plaintext secrets.

Names used by the process runtime, Python startup, and dynamic library loaders (such as `PATH`, `PYTHONPATH`, `LD_PRELOAD`, and `DYLD_*`) are rejected by package validation and by the runtime policy. This prevents a package default or user secret from replacing interpreter or host launch settings.

## Execution boundary

`prepare_execution` returns an `ExecutionPlan` with the package path, per-user working and environment directories, tool schema, Python requirement, pip dependency list, effective permission scopes, and a read-only mapping containing only that capability's allowed defaults and user secrets. `execute_tool` forwards the plan to the default `SubprocessSandboxExecutor` or a host-injected `SandboxExecutor`.

The default `SubprocessSandboxExecutor` is for local MVP and development use. It uses the plan's exact environment and a per-user working directory, applies an execution timeout, and selects the capability's installed venv interpreter when available. It does not enforce filesystem, network, or process scopes at the OS boundary. Hosts that require those controls should inject a stricter `SandboxExecutor`. Dependency provisioning belongs to the host and must use the isolated environment for that user/capability/version without passing user secrets to pip or build hooks.
