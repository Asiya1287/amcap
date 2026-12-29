"""Command-line interface for capability package validation and archives."""

from __future__ import annotations

import argparse
import os
import sys

from .archive import PackageError, extract_package, pack_package
from .registry import Registry, RegistryError
from .registry_http import RegistryHTTPServer
from .runtime import CapabilityRuntime
from .manager import CapabilityManager
from .mcp_server import LocalMCPServer
from .validator import validate_package


def _port(value: str) -> int:
    try:
        port = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("port must be an integer") from exc
    if not 0 <= port <= 65535:
        raise argparse.ArgumentTypeError("port must be between 0 and 65535")
    return port


def main() -> int:
    parser = argparse.ArgumentParser(prog="capability-system")
    commands = parser.add_subparsers(dest="command", required=True)
    validate_parser = commands.add_parser("validate", help="statically validate a package directory")
    validate_parser.add_argument("package_dir")
    pack_parser = commands.add_parser("pack", help="validate and pack a directory as a .cap ZIP")
    pack_parser.add_argument("package_dir")
    pack_parser.add_argument("archive_path")
    unpack_parser = commands.add_parser("unpack", help="safely extract a .cap ZIP into a new directory")
    unpack_parser.add_argument("archive_path")
    unpack_parser.add_argument("destination_dir")
    serve_parser = commands.add_parser("serve", help="run the capability registry HTTP service")
    serve_parser.add_argument("--database", default=os.environ.get("CAP_REGISTRY_DATABASE") or "registry-data/registry.sqlite3")
    serve_parser.add_argument("--storage", default=os.environ.get("CAP_REGISTRY_STORAGE") or "registry-data")
    serve_parser.add_argument("--host", default=os.environ.get("CAP_REGISTRY_HOST") or "127.0.0.1")
    serve_parser.add_argument("--port", type=_port, default=os.environ.get("CAP_REGISTRY_PORT") or "8765")
    mcp_parser = commands.add_parser("mcp", help="run the local capability manager MCP server over stdio")
    mcp_parser.add_argument("--root", default="capability-data")
    mcp_parser.add_argument("--user", required=True)
    mcp_parser.add_argument("--mode", choices=("auto", "manual"), default="manual")
    mcp_parser.add_argument("--registry-url")
    args = parser.parse_args()

    try:
        if args.command == "validate":
            issues = validate_package(args.package_dir)
            if issues:
                for issue in issues:
                    print(issue, file=sys.stderr)
                return 1
            print("package is valid")
        elif args.command == "pack":
            result = pack_package(args.package_dir, args.archive_path)
            print(result)
        elif args.command == "unpack":
            result = extract_package(args.archive_path, args.destination_dir)
            print(result)
        elif args.command == "mcp":
            runtime = CapabilityRuntime(args.root)
            manager = CapabilityManager(
                runtime, args.user, mode=args.mode, registry_url=args.registry_url
            )
            LocalMCPServer(manager).serve()
        else:
            registry = Registry(args.database, args.storage)
            server = RegistryHTTPServer((args.host, args.port), registry)
            print(f"capability registry listening on http://{args.host}:{args.port}")
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                return 0
            finally:
                server.server_close()
    except (PackageError, RegistryError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
