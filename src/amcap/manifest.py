"""Load and validate capability manifests without importing capability code."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import jsonschema
import yaml
from yaml.constructor import ConstructorError

from amcap.schema import MANIFEST_SCHEMA

MAX_MANIFEST_BYTES = 1024 * 1024


class ManifestError(ValueError):
    """A manifest could not be safely loaded or failed schema validation."""


class _UniqueKeyLoader(yaml.SafeLoader):
    """Safe YAML loader that rejects duplicate mapping keys."""


def _construct_unique_mapping(
    loader: _UniqueKeyLoader, node: yaml.MappingNode, deep: bool = False
) -> dict[Any, Any]:
    loader.flatten_mapping(node)
    result: dict[Any, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        try:
            duplicate = key in result
        except TypeError as exc:
            raise ConstructorError("while constructing a mapping", node.start_mark,
                                   "unhashable mapping key", key_node.start_mark) from exc
        if duplicate:
            raise ConstructorError("while constructing a mapping", node.start_mark,
                                   f"duplicate key {key!r}", key_node.start_mark)
        result[key] = loader.construct_object(value_node, deep=deep)
    return result


_UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_unique_mapping
)


def load_manifest(path: Path) -> dict[str, Any]:
    """Read, parse, and validate one capability.yaml file."""
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ManifestError(f"Cannot read manifest {path}: {exc}") from exc
    if len(raw) > MAX_MANIFEST_BYTES:
        raise ManifestError(f"Manifest exceeds {MAX_MANIFEST_BYTES} bytes")
    try:
        document = yaml.load(raw, Loader=_UniqueKeyLoader)
    except (yaml.YAMLError, UnicodeDecodeError) as exc:
        raise ManifestError(f"Invalid YAML: {exc}") from exc
    if not isinstance(document, dict):
        raise ManifestError("Manifest must contain a YAML mapping")

    errors = sorted(
        jsonschema.Draft202012Validator(MANIFEST_SCHEMA).iter_errors(document),
        key=lambda error: tuple(str(part) for part in error.absolute_path),
    )
    if errors:
        details = []
        for error in errors:
            location = ".".join(str(part) for part in error.absolute_path) or "manifest"
            details.append(f"{location}: {error.message}")
        raise ManifestError("\n".join(details))

    declared_files = ["capability.yaml"]
    for skill in document.get("skills", []):
        declared_files.append(skill["path"])
    for tool in document.get("tools", []):
        declared_files.append(tool["path"])
    for test in document.get("tests", []):
        declared_files.append(test["path"])
    for item in declared_files:
        _safe_relative_path(item)
        if not (path.parent / item).is_file():
            raise ManifestError(f"Declared file does not exist: {item}")
    return document


def _safe_relative_path(value: str) -> str:
    """Return a normalized package-relative path or reject unsafe paths."""
    if not value or "\\" in value or value.startswith("/"):
        raise ManifestError(f"Unsafe package path: {value!r}")
    if re.match(r"^[A-Za-z]:", value) or value.startswith("//"):
        raise ManifestError(f"Unsafe package path: {value!r}")
    parts = value.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise ManifestError(f"Unsafe package path: {value!r}")
    return "/".join(parts)
