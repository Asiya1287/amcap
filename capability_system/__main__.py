"""Command-line interface for capability package validation and archives."""

from __future__ import annotations

import argparse
import sys

from .archive import PackageError, extract_package, pack_package
from .registry import Registry, RegistryError
from .registry_http import RegistryHTTPServer
from .validator import validate_package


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
    serve_parser.add_argument("--database", default="registry-data/registry.sqlite3")
    serve_parser.add_argument("--storage", default="registry-data")
    serve_parser.add_argument("--host", default="127.0.0.1")
    serve_parser.add_argument("--port", type=int, default=8765)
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
