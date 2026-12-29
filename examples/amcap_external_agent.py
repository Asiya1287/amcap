"""Small host-side example for integrating an external agent with AMCAP."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
from pathlib import Path
from typing import Any

from capability_system import (
    CapabilityManager,
    CapabilityManagerError,
    CapabilityRuntime,
    RuntimePolicyError,
    requested_permissions,
)


def _permission_approver(manifest: dict[str, Any] | None) -> tuple[str, ...]:
    scopes = requested_permissions(manifest or {})
    if not scopes:
        return ()
    print("Capability requests these permissions:")
    for scope in scopes:
        print(f"  {scope}")
    if not sys.stdin.isatty():
        print("No interactive approval is available; granting no permissions.")
        return ()
    answer = input("Grant these requested permissions? [y/N] ").strip().casefold()
    return tuple(scopes) if answer in {"y", "yes"} else ()


def _latest_active_version(manager: CapabilityManager, capability_id: str) -> str | None:
    details = manager.inspect(capability_id)
    registry = details.get("registry")
    versions = registry.get("versions", []) if isinstance(registry, dict) else []
    return next(
        (
            item["version"]
            for item in versions
            if isinstance(item, dict)
            and item.get("status") == "active"
            and isinstance(item.get("version"), str)
        ),
        None,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user-id", required=True, help="stable ID from your authenticated host session")
    parser.add_argument("--query", required=True, help="search phrase or capability ID")
    parser.add_argument("--capability-id", help="select this ID instead of the highest-ranked candidate")
    parser.add_argument("--tool", help="tool name; defaults to the package's first declared tool")
    parser.add_argument("--input-json", default="{}", help="JSON object passed to the tool")
    parser.add_argument("--mode", choices=("auto", "manual"), default="auto")
    parser.add_argument("--archive", help="install a local .cap archive (required for an uninstalled Manual Mode package)")
    parser.add_argument("--registry-url", default=os.environ.get("CAP_REGISTRY_URL", "http://127.0.0.1:8765"))
    parser.add_argument("--data-dir", default=os.environ.get("CAP_DATA_DIR", ".cap_data"))
    parser.add_argument("--secret-name", help="prompt for and store one encrypted per-user environment value")
    parser.add_argument("--upgrade", action="store_true", help="offer to upgrade an existing install to the latest active version")
    args = parser.parse_args(argv)

    try:
        tool_input = json.loads(args.input_json)
        if not isinstance(tool_input, dict):
            raise ValueError("--input-json must contain a JSON object")

        data_dir = Path(args.data_dir).expanduser()
        if not data_dir.is_absolute():
            data_dir = Path.cwd() / data_dir
        runtime = CapabilityRuntime(data_dir / "runtime")
        manager = CapabilityManager(
            runtime,
            args.user_id,
            mode=args.mode,
            registry_url=args.registry_url if args.mode == "auto" else None,
            permission_approver=_permission_approver if args.mode == "auto" else None,
        )

        discovery = manager.discover(args.query)
        candidates = discovery.get("items", [])
        for item in candidates:
            print(
                f"{item['id']}  {item.get('installed_version') or 'not installed'}"
                f"  {item.get('name', '')}"
            )
        capability_id = args.capability_id or (candidates[0]["id"] if candidates else None)
        if not capability_id:
            detail = f"; registry error: {discovery['registry_error']}" if discovery.get("registry_error") else ""
            raise CapabilityManagerError(f"No capability matched {args.query!r}{detail}")

        installed = next(
            (item for item in runtime.list_installed(args.user_id) if item["id"] == capability_id),
            None,
        )
        if args.mode == "manual" and installed is None:
            if args.archive:
                result = manager.install(capability_id, archive_path=args.archive)
                print(f"Installed local archive {capability_id}@{result['version']}.")
            else:
                raise CapabilityManagerError(
                    f"{capability_id} is not installed for {args.user_id}; provide --archive or install it first"
                )
        if installed is None:
            if args.mode == "auto":
                result = manager.install(capability_id, archive_path=args.archive) if args.archive else manager.install(capability_id)
                print(f"Installed {capability_id}@{result['version']}.")
        elif args.upgrade and args.mode == "auto":
            latest = _latest_active_version(manager, capability_id)
            if latest and latest != installed["version"]:
                print(f"Installed version: {installed['version']}; latest active version: {latest}.")
                if not sys.stdin.isatty():
                    print("No interactive approval is available; keeping the installed version.")
                    answer = "n"
                else:
                    answer = input("Review and install this version? [y/N] ").strip().casefold()
                if answer in {"y", "yes"}:
                    result = manager.install(
                        capability_id,
                        version=latest,
                        acknowledge_escalation=True,
                    )
                    print(f"Installed {capability_id}@{result['version']}.")
            elif latest:
                print(f"{capability_id}@{latest} is already current.")
        elif args.upgrade:
            print("Upgrade checks need Auto Mode; Manual Mode remains offline.")

        installed = runtime.inspect_installed(args.user_id, capability_id)
        if args.secret_name:
            secret_value = getpass.getpass(f"Value for {args.secret_name}: ")
            runtime.set_user_environment(args.user_id, args.secret_name, secret_value)
            del secret_value
            print(f"Stored {args.secret_name}; the value will not be displayed.")

        tools = installed["manifest"].get("tools", [])
        if not tools:
            raise CapabilityManagerError(
                f"{capability_id} has skill instructions but no callable tools. "
                "Use an agent host that reads its installed skill files; the AMCAP Agent API supports Skills Only tasks."
            )
        tool_name = args.tool or tools[0]["name"]
        result = manager.execute(capability_id, tool_name, tool_input)
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        return 0
    except (CapabilityManagerError, RuntimePolicyError, ValueError, OSError) as exc:
        print(f"AMCAP integration error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
