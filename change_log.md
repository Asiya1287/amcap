# Change log

Project changes are recorded here in reverse chronological order.

## 2026-12-25 — Local runtime foundation

- Added `CapabilityManager` with OS-user local state, explicit SHA-256 trust approval, safe archive installation, listing, and uninstall.
- Added CLI `trust`, `install`, `list`, and `uninstall` commands for locally available archives. Registry download, upgrade, and rollback still require the registry phase.
- Added runtime lifecycle and digest-check tests.

## 2026-12-25 — Platform-wide trust setting

- Replaced arbitrary registry URL trust with one per-user setting to trust all releases from the configured central AMCAP platform in auto mode, with a revoke option.
- Local `list` displays capability ID, version, and SHA-256 digest.
- Added tests for platform-wide trust opt-in and revocation.

## 2026-12-25

- Added local CLI commands for capability initialization, manifest display, local listing, declared pytest execution, and trusted local tool execution.
- Added clear unavailable responses for registry-dependent CLI commands until the registry API exists.
- Added `development.md` with setup, current architecture, CLI usage, testing, trust notes, and contribution guidance.
