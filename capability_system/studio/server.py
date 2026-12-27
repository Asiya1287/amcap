"""Local Web Studio for registry browsing, authoring, secrets, and audits."""

from __future__ import annotations

import json
import tempfile
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, urlencode, urlsplit
from urllib.request import Request, urlopen

from ..archive import PackageError, pack_package
from ..registry import RegistryError
from ..runtime import CapabilityRuntime, RuntimePolicyError


_STUDIO_DIR = Path(__file__).parent
_MAX_BODY = 2 * 1024 * 1024


def _read_json(handler: SimpleHTTPRequestHandler) -> dict[str, Any]:
    raw_length = handler.headers.get("Content-Length", "0")
    if not raw_length.isdecimal() or int(raw_length) > _MAX_BODY:
        raise ValueError("request body is invalid or too large")
    value = json.loads(handler.rfile.read(int(raw_length)).decode("utf-8"))
    if not isinstance(value, dict):
        raise ValueError("request body must be a JSON object")
    return value


class StudioHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], registry_url: str, runtime: CapabilityRuntime, agent_url: str | None = None):
        self.registry_url = registry_url.rstrip("/")
        self.runtime = runtime
        self.agent_url = agent_url.rstrip("/") if agent_url else None
        self.publisher_token: str | None = None
        self.publisher: dict[str, Any] | None = None
        super().__init__(address, StudioRequestHandler)


class StudioRequestHandler(SimpleHTTPRequestHandler):
    server: StudioHTTPServer

    def __init__(self, *args: Any, **kwargs: Any):
        super().__init__(*args, directory=str(_STUDIO_DIR), **kwargs)

    def log_message(self, format_string: str, *args: Any) -> None:
        # Avoid recording query text or request payloads that may contain data.
        super().log_message(format_string, *args)

    def _json(self, status: int, value: Any) -> None:
        body = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _registry(self, path: str, *, method: str = "GET", body: bytes | None = None, auth: bool = False, content_type: str = "application/json") -> tuple[int, bytes, dict[str, str]]:
        headers = {"Accept": "application/json"}
        if body is not None:
            headers["Content-Type"] = content_type
        if auth:
            if not self.server.publisher_token:
                raise ValueError("sign in to the registry first")
            headers["Authorization"] = "Bearer " + self.server.publisher_token
        request = Request(self.server.registry_url + path, data=body, headers=headers, method=method)
        try:
            with urlopen(request, timeout=20) as response:
                return response.status, response.read(5 * 1024 * 1024 + 1), dict(response.headers.items())
        except HTTPError as exc:
            payload = exc.read(1024 * 1024)
            try:
                message = json.loads(payload.decode("utf-8")).get("error", {}).get("message", str(exc))
            except Exception:
                message = str(exc)
            raise ValueError(str(message)) from exc
        except (URLError, OSError) as exc:
            raise ValueError(f"registry request failed: {exc}") from exc

    def do_GET(self) -> None:
        parsed = urlsplit(self.path)
        query = parse_qs(parsed.query)
        if parsed.path.startswith("/api/"):
            try:
                if parsed.path == "/api/session":
                    publisher = self.server.publisher if self.server.publisher_token else None
                    user_id = publisher.get("username") if publisher else None
                    logged_in = isinstance(user_id, str) and bool(user_id)
                    self._json(200, {"logged_in": logged_in, "user_id": user_id if logged_in else None})
                elif parsed.path == "/api/config":
                    self._json(200, {"registry_url": self.server.registry_url, "agent_url": self.server.agent_url})
                elif parsed.path == "/api/capabilities":
                    _, payload, _ = self._registry("/v1/capabilities?" + parsed.query)
                    self._json(200, json.loads(payload.decode("utf-8")))
                elif parsed.path.startswith("/api/capabilities/"):
                    capability_id = parsed.path.removeprefix("/api/capabilities/")
                    _, payload, _ = self._registry("/v1/capabilities/" + quote(capability_id, safe=""))
                    self._json(200, json.loads(payload.decode("utf-8")))
                elif parsed.path == "/api/audit":
                    _, payload, _ = self._registry("/v1/audit?limit=100", auth=True)
                    self._json(200, json.loads(payload.decode("utf-8")))
                elif parsed.path == "/api/env":
                    user_id = self._session_user_id(query.get("user_id", [""])[0])
                    self._json(200, {"user_id": user_id, "keys": self.server.runtime.list_user_environment(user_id)})
                else:
                    self._json(404, {"error": "not found"})
            except (ValueError, RuntimePolicyError, UnicodeError, json.JSONDecodeError) as exc:
                self._json(400, {"error": str(exc)})
            return
        if parsed.path == "/":
            self.path = "/index.html"
        super().do_GET()

    def do_POST(self) -> None:
        path = urlsplit(self.path).path
        try:
            body = _read_json(self)
            if path == "/api/register":
                _, payload, _ = self._registry("/v1/publishers/register", method="POST", body=json.dumps(body).encode())
                self._json(201, json.loads(payload.decode("utf-8")))
            elif path == "/api/login":
                _, payload, _ = self._registry("/v1/sessions", method="POST", body=json.dumps(body).encode())
                result = json.loads(payload.decode("utf-8"))
                self.server.publisher_token = result["access_token"]
                self.server.publisher = result["publisher"]
                self._json(200, {"publisher": result["publisher"], "logged_in": True, "user_id": result["publisher"]["username"]})
            elif path == "/api/logout":
                try:
                    if self.server.publisher_token:
                        self._registry("/v1/sessions/revoke", method="POST", body=b"", auth=True)
                finally:
                    self.server.publisher_token = None
                    self.server.publisher = None
                self._json(200, {"logged_out": True})
            elif path == "/api/publish":
                archive = self._build_archive(body)
                try:
                    with archive.open("rb") as stream:
                        payload = stream.read()
                    manifest = body["manifest"]
                    capability_id = quote(manifest["id"], safe="")
                    _, result, _ = self._registry(
                        f"/v1/capabilities/{capability_id}/versions",
                        method="POST",
                        body=payload,
                        auth=True,
                        content_type="application/vnd.capability+zip",
                    )
                    self._json(201, json.loads(result.decode("utf-8")))
                finally:
                    archive.unlink(missing_ok=True)
            elif path == "/api/env":
                user_id = self._session_user_id(body.get("user_id", ""))
                self.server.runtime.set_user_environment(user_id, body["key"], body["value"])
                self._json(200, {"key": body["key"], "stored": True})
            else:
                self._json(404, {"error": "not found"})
        except (ValueError, RuntimePolicyError, PackageError, RegistryError, OSError, KeyError, TypeError, UnicodeError, json.JSONDecodeError) as exc:
            self._json(400, {"error": str(exc)})

    def do_DELETE(self) -> None:
        path = urlsplit(self.path).path
        if path.startswith("/api/env/"):
            key = path.removeprefix("/api/env/")
            try:
                query = parse_qs(urlsplit(self.path).query)
                user_id = self._session_user_id(query.get("user_id", [""])[0])
                self.server.runtime.delete_user_environment(user_id, key)
                self._json(200, {"key": key, "deleted": True})
            except (RuntimePolicyError, ValueError) as exc:
                self._json(400, {"error": str(exc)})
            return
        self._json(404, {"error": "not found"})

    def _session_user_id(self, value: Any) -> str:
        if not self.server.publisher_token or not self.server.publisher:
            raise ValueError("sign in to manage per-user secrets")
        session_user = self.server.publisher.get("username")
        if not isinstance(session_user, str) or not session_user:
            raise ValueError("signed-in publisher has no user ID")
        if value != session_user:
            raise ValueError("secret access is limited to the signed-in publisher user ID")
        return session_user

    def _build_archive(self, body: dict[str, Any]) -> Path:
        manifest = body.get("manifest")
        files = body.get("files")
        if not isinstance(manifest, dict) or not isinstance(files, dict):
            raise ValueError("publish requires a manifest object and files object")
        with tempfile.TemporaryDirectory(prefix="studio-publish-", dir=self.server.runtime.staging_dir) as temporary:
            root = Path(temporary) / "package"
            root.mkdir()
            (root / "capability.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
            for name, content in files.items():
                if not isinstance(name, str) or not isinstance(content, str):
                    raise ValueError("package file names and contents must be strings")
                relative = PurePosixPath(name)
                if relative.is_absolute() or any(part in {"", ".", ".."} for part in relative.parts) or "\\" in name or ":" in name or name.startswith("//"):
                    raise ValueError(f"unsafe package path: {name!r}")
                target = root.joinpath(*relative.parts)
                if not target.resolve().is_relative_to(root.resolve()):
                    raise ValueError(f"unsafe package path: {name!r}")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
            with tempfile.NamedTemporaryFile(prefix="studio-package-", suffix=".cap", dir=self.server.runtime.staging_dir, delete=False) as handle:
                archive = Path(handle.name)
            archive.unlink()
            return pack_package(root, archive)


def serve_studio(host: str, port: int, registry_url: str, runtime: CapabilityRuntime, agent_url: str | None = None) -> None:
    server = StudioHTTPServer((host, port), registry_url, runtime, agent_url)
    try:
        server.serve_forever()
    finally:
        server.server_close()
