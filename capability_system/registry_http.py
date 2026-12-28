"""Small framework-free HTTP API for the capability registry."""

from __future__ import annotations

import base64
import json
import shutil
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, unquote, urlsplit

from .registry import Registry, RegistryError


_MAX_JSON_BYTES = 1024 * 1024
_MAX_ARCHIVE_BYTES = 300 * 1024 * 1024
_ARCHIVE_MEDIA_TYPES = {"application/zip", "application/vnd.capability+zip", "application/octet-stream"}


def _unique_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    value: dict[str, Any] = {}
    for key, item in pairs:
        if key in value:
            raise ValueError(f"duplicate JSON key {key!r}")
        value[key] = item
    return value


class RegistryHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], registry: Registry):
        self.registry = registry
        super().__init__(address, RegistryRequestHandler)


class RegistryRequestHandler(BaseHTTPRequestHandler):
    server: RegistryHTTPServer
    protocol_version = "HTTP/1.1"

    def end_headers(self) -> None:
        origin = self.headers.get("Origin")
        if origin and (origin.startswith("http://localhost:") or origin.startswith("http://127.0.0.1:")):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type, Accept")
        super().end_headers()

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        self._run(self._get)

    def do_POST(self) -> None:
        self._run(self._post)

    def _run(self, action: Callable[[], None]) -> None:
        try:
            action()
        except RegistryError as exc:
            self._json(exc.status, {"error": {"code": exc.code, "message": str(exc)}})
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception as exc:
            self.log_error("registry request failed: %s", exc)
            if not self.wfile.closed:
                try:
                    self._json(500, {"error": {"code": "internal_error", "message": "registry request failed"}})
                except (BrokenPipeError, ConnectionResetError, OSError):
                    self.close_connection = True

    def _json(self, status: int, value: Any) -> None:
        body = json.dumps(value, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _no_content(self) -> None:
        self.send_response(204)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _body_length(self, maximum: int) -> int:
        if self.headers.get("Transfer-Encoding"):
            self.close_connection = True
            raise RegistryError(400, "unsupported_transfer_encoding", "chunked request bodies are not supported")
        if len(self.headers.get_all("Content-Length", [])) > 1:
            self.close_connection = True
            raise RegistryError(400, "invalid_content_length", "Content-Length must appear once")
        value = self.headers.get("Content-Length")
        if value is None:
            self.close_connection = True
            raise RegistryError(411, "length_required", "Content-Length is required")
        if not value.isascii() or not value.isdecimal():
            self.close_connection = True
            raise RegistryError(400, "invalid_content_length", "Content-Length is invalid")
        try:
            length = int(value, 10)
        except ValueError as exc:
            self.close_connection = True
            raise RegistryError(400, "invalid_content_length", "Content-Length is invalid") from exc
        if length < 0:
            self.close_connection = True
            raise RegistryError(400, "invalid_content_length", "Content-Length is invalid")
        if length > maximum:
            self.close_connection = True
            raise RegistryError(413, "body_too_large", "request body exceeds the allowed size")
        return length

    def _read_bytes(self, length: int) -> bytes:
        chunks: list[bytes] = []
        remaining = length
        while remaining:
            chunk = self.rfile.read(min(1024 * 1024, remaining))
            if not chunk:
                self.close_connection = True
                raise RegistryError(400, "incomplete_body", "request body ended before Content-Length bytes arrived")
            chunks.append(chunk)
            remaining -= len(chunk)
        return b"".join(chunks)

    def _read_json(self) -> dict[str, Any]:
        content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            self.close_connection = True
            raise RegistryError(415, "unsupported_media_type", "request body must use application/json")
        length = self._body_length(_MAX_JSON_BYTES)
        try:
            value = json.loads(self._read_bytes(length).decode("utf-8"), object_pairs_hook=_unique_json_keys)
        except (UnicodeError, json.JSONDecodeError, ValueError, RecursionError) as exc:
            raise RegistryError(400, "invalid_json", "request body must be valid UTF-8 JSON") from exc
        if not isinstance(value, dict):
            raise RegistryError(400, "invalid_json", "request body must be a JSON object")
        return value

    def _read_archive_to_file(self, destination: Path) -> None:
        content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if content_type not in _ARCHIVE_MEDIA_TYPES:
            self.close_connection = True
            raise RegistryError(415, "unsupported_media_type", "package body must be a ZIP archive")
        length = self._body_length(_MAX_ARCHIVE_BYTES)
        remaining = length
        if length == 0:
            raise RegistryError(400, "empty_archive", "package archive is empty")
        with destination.open("xb") as output:
            while remaining:
                chunk = self.rfile.read(min(1024 * 1024, remaining))
                if not chunk:
                    self.close_connection = True
                    raise RegistryError(400, "incomplete_body", "request body ended before Content-Length bytes arrived")
                output.write(chunk)
                remaining -= len(chunk)
            output.flush()

    def _segments(self) -> list[str]:
        path = urlsplit(self.path).path
        if "//" in path:
            return []
        segments = [unquote(segment) for segment in path.strip("/").split("/") if segment]
        if any(any(ord(character) < 32 or ord(character) == 127 for character in segment) for segment in segments):
            raise RegistryError(400, "invalid_path", "path contains a control character")
        return segments

    def _query(self) -> dict[str, str]:
        try:
            parsed = parse_qs(urlsplit(self.path).query, keep_blank_values=True, max_num_fields=20)
        except ValueError as exc:
            raise RegistryError(400, "invalid_query", "too many query parameters") from exc
        result: dict[str, str] = {}
        for key, values in parsed.items():
            if len(values) != 1:
                raise RegistryError(400, "invalid_query", f"query parameter {key!r} must appear once")
            result[key] = values[0]
        return result

    def _auth(self) -> tuple[dict[str, Any], str]:
        header = self.headers.get("Authorization", "")
        parts = header.split()
        if len(parts) != 2 or parts[0].casefold() != "bearer":
            self.close_connection = True
            raise RegistryError(401, "unauthorized", "a bearer token is required")
        try:
            return self.server.registry.authenticate(parts[1]), parts[1]
        except RegistryError:
            self.close_connection = True
            raise

    @staticmethod
    def _integer_query(query: dict[str, str], name: str, default: int) -> int:
        value = query.get(name)
        if value is None:
            return default
        try:
            return int(value, 10)
        except ValueError as exc:
            raise RegistryError(400, "invalid_pagination", f"{name} must be an integer") from exc

    def _get(self) -> None:
        segments = self._segments()
        query = self._query()
        registry = self.server.registry
        if segments == ["v1", "health"]:
            self._json(200, {"status": "ok"})
            return
        if segments == ["v1", "capabilities"]:
            self._json(
                200,
                registry.search(
                    query=query.get("q", ""),
                    publisher=query.get("publisher", ""),
                    limit=self._integer_query(query, "limit", 25),
                    offset=self._integer_query(query, "offset", 0),
                ),
            )
            return
        if len(segments) == 3 and segments[0:2] == ["v1", "capabilities"]:
            self._json(
                200,
                registry.inspect_capability(
                    segments[2],
                    limit=self._integer_query(query, "limit", 50),
                    offset=self._integer_query(query, "offset", 0),
                ),
            )
            return
        if len(segments) == 5 and segments[0:2] == ["v1", "capabilities"] and segments[3] == "versions":
            self._json(200, registry.inspect_version(segments[2], segments[4]))
            return
        if len(segments) == 6 and segments[0:2] == ["v1", "capabilities"] and segments[3] == "versions" and segments[5] == "download":
            archive_path, metadata = registry.get_download(segments[2], segments[4])
            self._send_archive(archive_path, segments[2], segments[4], metadata)
            return
        if segments == ["v1", "audit"]:
            publisher, _ = self._auth()
            self._json(
                200,
                registry.audit_events(
                    publisher["id"],
                    capability_id=query.get("capability_id", ""),
                    limit=self._integer_query(query, "limit", 50),
                    offset=self._integer_query(query, "offset", 0),
                ),
            )
            return
        raise RegistryError(404, "not_found", "endpoint was not found")

    def _send_archive(self, path: Path, capability_id: str, version: str, metadata: dict[str, Any]) -> None:
        filename = f"{capability_id}-{version}.cap"
        self.send_response(200)
        self.send_header("Content-Type", "application/vnd.capability+zip")
        self.send_header("Content-Length", str(metadata["size"]))
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("ETag", f'"sha256:{metadata["sha256"]}"')
        digest_value = base64.b64encode(bytes.fromhex(metadata["sha256"])).decode("ascii")
        self.send_header("Digest", f"sha-256={digest_value}")
        self.send_header("X-Content-SHA256", metadata["sha256"])
        self.send_header("X-Capability-Version-Status", metadata["status"])
        self.send_header("Cache-Control", "public, max-age=300, immutable")
        self.end_headers()
        try:
            with path.open("rb") as stream:
                shutil.copyfileobj(stream, self.wfile, length=1024 * 1024)
        except (BrokenPipeError, ConnectionResetError, OSError):
            self.close_connection = True

    def _post(self) -> None:
        segments = self._segments()
        registry = self.server.registry
        if segments == ["v1", "publishers", "register"]:
            body = self._read_json()
            result = registry.register_publisher(body.get("username"), body.get("password"), body.get("display_name"))
            self._json(201, {"publisher": result})
            return
        if segments == ["v1", "sessions"]:
            body = self._read_json()
            result = registry.login(body.get("username"), body.get("password"))
            self._json(200, result)
            return
        if segments == ["v1", "sessions", "revoke"]:
            publisher, token = self._auth()
            lengths = self.headers.get_all("Content-Length", [])
            if self.headers.get("Transfer-Encoding") or len(lengths) > 1 or any(length != "0" for length in lengths):
                self.close_connection = True
                raise RegistryError(400, "unexpected_body", "session revoke does not accept a request body")
            registry.logout(publisher["id"], token)
            self._no_content()
            return
        if len(segments) == 4 and segments[0:2] == ["v1", "capabilities"] and segments[3] == "versions":
            publisher, _ = self._auth()
            with tempfile.TemporaryDirectory(prefix="http-upload-", dir=registry.staging_dir) as temporary_directory:
                archive_path = Path(temporary_directory) / "upload.cap"
                self._read_archive_to_file(archive_path)
                result = registry.publish(publisher["id"], segments[2], archive_path)
            self._json(201, result)
            return
        if len(segments) == 6 and segments[0:2] == ["v1", "capabilities"] and segments[3] == "versions" and segments[5] in {"deprecate", "yank"}:
            publisher, _ = self._auth()
            body = self._read_json()
            result = registry.change_version_status(
                publisher["id"], segments[2], segments[4], "deprecated" if segments[5] == "deprecate" else "yanked", body.get("reason")
            )
            self._json(200, result)
            return
        self.close_connection = True
        raise RegistryError(404, "not_found", "endpoint was not found")

    def log_message(self, format_string: str, *args: Any) -> None:
        super().log_message(format_string, *args)

