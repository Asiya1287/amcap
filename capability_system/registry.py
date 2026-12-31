"""Persistent registry logic for verified capability package archives.

This module treats package contents as data. It validates manifests and archive
structure, stores the original ZIP bytes, and never imports or runs package code.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import sqlite3
import stat
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .archive import ArchiveLimits, PackageError, extract_package


_USERNAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{2,63}$")
_CAPABILITY_ID_RE = re.compile(r"^[a-z0-9]+(?:[.-][a-z0-9]+)*$")
_VERSION_RE = re.compile(
    r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$"
)
_PASSWORD_ITERATIONS = 600_000
_SESSION_LIFETIME_SECONDS = 30 * 24 * 60 * 60
_MAX_ARCHIVE_BYTES = 300 * 1024 * 1024


class RegistryError(Exception):
    """An expected registry failure with an HTTP status and stable error code."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code


def _now() -> int:
    return int(time.time())


def _iso(timestamp: int) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(timestamp))


def _password_digest(password: str, salt: bytes) -> bytes:
    try:
        password_bytes = password.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError("password contains invalid Unicode") from exc
    return hashlib.pbkdf2_hmac("sha256", password_bytes, salt, _PASSWORD_ITERATIONS, dklen=32)


def _sha256_file(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        while True:
            chunk = stream.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def _regular_file_without_link(path: Path) -> bool:
    try:
        file_stat = path.lstat()
    except OSError:
        return False
    return (
        stat.S_ISREG(file_stat.st_mode)
        and not stat.S_ISLNK(file_stat.st_mode)
        and not bool(getattr(file_stat, "st_file_attributes", 0) & 0x400)
    )


def _json_dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


class Registry:
    """SQLite metadata and content-addressed package archive store."""

    def __init__(
        self,
        database_path: str | os.PathLike[str],
        storage_dir: str | os.PathLike[str],
        *,
        archive_limits: ArchiveLimits = ArchiveLimits(),
    ):
        self.database_path = Path(database_path).absolute()
        self.storage_dir = Path(storage_dir).absolute()
        self.objects_dir = self.storage_dir / "objects"
        self.staging_dir = self.storage_dir / "staging"
        self.archive_limits = archive_limits
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self.objects_dir.mkdir(parents=True, exist_ok=True)
        self.staging_dir.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=30, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 30000")
        return connection

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _initialize(self) -> None:
        connection = self._connect()
        try:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS publishers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL,
                    username_norm TEXT NOT NULL UNIQUE,
                    display_name TEXT NOT NULL,
                    password_salt BLOB NOT NULL,
                    password_hash BLOB NOT NULL,
                    created_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash BLOB PRIMARY KEY,
                    publisher_id INTEGER NOT NULL REFERENCES publishers(id),
                    created_at INTEGER NOT NULL,
                    expires_at INTEGER NOT NULL,
                    revoked_at INTEGER
                );
                CREATE INDEX IF NOT EXISTS sessions_publisher_idx ON sessions(publisher_id);
                CREATE TABLE IF NOT EXISTS capabilities (
                    id TEXT PRIMARY KEY,
                    owner_id INTEGER NOT NULL REFERENCES publishers(id),
                    created_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS versions (
                    capability_id TEXT NOT NULL REFERENCES capabilities(id),
                    version TEXT NOT NULL,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL,
                    license TEXT NOT NULL,
                    archive_sha256 TEXT NOT NULL,
                    archive_size INTEGER NOT NULL,
                    manifest_json TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('active', 'deprecated', 'yanked')),
                    status_reason TEXT,
                    published_at INTEGER NOT NULL,
                    published_by INTEGER NOT NULL REFERENCES publishers(id),
                    PRIMARY KEY(capability_id, version)
                );
                CREATE INDEX IF NOT EXISTS versions_status_idx ON versions(status, published_at);
                CREATE INDEX IF NOT EXISTS versions_digest_idx ON versions(archive_sha256);
                CREATE TABLE IF NOT EXISTS audit_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    occurred_at INTEGER NOT NULL,
                    actor_id INTEGER REFERENCES publishers(id),
                    action TEXT NOT NULL,
                    capability_id TEXT,
                    version TEXT,
                    details_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS audit_actor_idx ON audit_events(actor_id, id DESC);
                CREATE INDEX IF NOT EXISTS audit_capability_idx ON audit_events(capability_id, id DESC);
                """
            )
        finally:
            connection.close()

    def _audit(
        self,
        connection: sqlite3.Connection,
        actor_id: int | None,
        action: str,
        capability_id: str | None = None,
        version: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        connection.execute(
            "INSERT INTO audit_events(occurred_at, actor_id, action, capability_id, version, details_json) VALUES (?, ?, ?, ?, ?, ?)",
            (_now(), actor_id, action, capability_id, version, _json_dump(details or {})),
        )

    def register_publisher(self, username: str, password: str, display_name: str) -> dict[str, Any]:
        if not isinstance(username, str) or not _USERNAME_RE.fullmatch(username):
            raise RegistryError(400, "invalid_username", "username must be 3 to 64 ASCII letters, digits, dots, underscores, or hyphens")
        if not isinstance(password, str) or not 12 <= len(password) <= 1024:
            raise RegistryError(400, "invalid_password", "password must be at least 12 characters")
        try:
            if len(password.encode("utf-8")) > 4096:
                raise RegistryError(400, "invalid_password", "password must be at most 4096 UTF-8 bytes")
        except UnicodeEncodeError as exc:
            raise RegistryError(400, "invalid_password", "password contains invalid Unicode") from exc
        if not isinstance(display_name, str) or not display_name.strip() or len(display_name) > 120:
            raise RegistryError(400, "invalid_display_name", "display_name must be 1 to 120 characters")
        try:
            display_name.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise RegistryError(400, "invalid_display_name", "display_name contains invalid Unicode") from exc
        normalized = username.casefold()
        salt = secrets.token_bytes(16)
        password_hash = _password_digest(password, salt)
        created_at = _now()
        try:
            with self._transaction() as connection:
                cursor = connection.execute(
                    "INSERT INTO publishers(username, username_norm, display_name, password_salt, password_hash, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (username, normalized, display_name.strip(), salt, password_hash, created_at),
                )
                publisher_id = int(cursor.lastrowid)
                self._audit(connection, publisher_id, "publisher.registered", details={"username": username})
        except sqlite3.IntegrityError as exc:
            raise RegistryError(409, "username_taken", "publisher username is already registered") from exc
        return {"id": publisher_id, "username": username, "display_name": display_name.strip(), "created_at": _iso(created_at)}

    def login(self, username: str, password: str) -> dict[str, Any]:
        if not isinstance(username, str) or len(username) > 64 or not isinstance(password, str) or len(password) > 1024:
            raise RegistryError(401, "invalid_credentials", "username or password is incorrect")
        try:
            username.encode("utf-8")
        except UnicodeEncodeError:
            raise RegistryError(401, "invalid_credentials", "username or password is incorrect") from None
        connection = self._connect()
        try:
            publisher = connection.execute(
                "SELECT id, username, display_name, password_salt, password_hash FROM publishers WHERE username_norm = ?",
                (username.casefold(),),
            ).fetchone()
        finally:
            connection.close()
        salt = bytes(publisher["password_salt"]) if publisher else b"\0" * 16
        expected = bytes(publisher["password_hash"]) if publisher else b"\0" * 32
        try:
            actual = _password_digest(password, salt)
        except ValueError:
            raise RegistryError(401, "invalid_credentials", "username or password is incorrect") from None
        if publisher is None or not secrets.compare_digest(actual, expected):
            raise RegistryError(401, "invalid_credentials", "username or password is incorrect")

        token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(token.encode("ascii")).digest()
        now = _now()
        expires = now + _SESSION_LIFETIME_SECONDS
        publisher_id = int(publisher["id"])
        with self._transaction() as transaction:
            transaction.execute(
                "INSERT INTO sessions(token_hash, publisher_id, created_at, expires_at, revoked_at) VALUES (?, ?, ?, ?, NULL)",
                (token_hash, publisher_id, now, expires),
            )
            self._audit(transaction, publisher_id, "publisher.login")
        return {
            "access_token": token,
            "token_type": "Bearer",
            "expires_at": _iso(expires),
            "publisher": {
                "id": publisher_id,
                "username": publisher["username"],
                "display_name": publisher["display_name"],
            },
        }

    def authenticate(self, token: str) -> dict[str, Any]:
        if not token or len(token) > 256:
            raise RegistryError(401, "unauthorized", "a valid bearer token is required")
        token_hash = hashlib.sha256(token.encode("utf-8")).digest()
        connection = self._connect()
        try:
            row = connection.execute(
                "SELECT p.id, p.username, p.display_name, s.expires_at FROM sessions s JOIN publishers p ON p.id = s.publisher_id WHERE s.token_hash = ? AND s.revoked_at IS NULL",
                (token_hash,),
            ).fetchone()
        finally:
            connection.close()
        if row is None or int(row["expires_at"]) <= _now():
            raise RegistryError(401, "unauthorized", "a valid bearer token is required")
        return {"id": int(row["id"]), "username": row["username"], "display_name": row["display_name"]}

    def logout(self, publisher_id: int, token: str) -> None:
        token_hash = hashlib.sha256(token.encode("utf-8")).digest()
        with self._transaction() as connection:
            connection.execute(
                "UPDATE sessions SET revoked_at = ? WHERE token_hash = ? AND publisher_id = ? AND revoked_at IS NULL",
                (_now(), token_hash, publisher_id),
            )
            self._audit(connection, publisher_id, "publisher.logout")

    def _object_path(self, digest: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise RegistryError(500, "storage_integrity_error", "archive digest in registry is invalid")
        return self.objects_dir / digest[:2] / f"{digest}.cap"

    def _ensure_object(self, source: Path, digest: str, size: int) -> None:
        destination = self._object_path(digest)
        destination.parent.mkdir(parents=True, exist_ok=True)
        if _regular_file_without_link(destination):
            current_digest, current_size = _sha256_file(destination)
            if current_digest == digest and current_size == size:
                return
        temporary_name: str | None = None
        try:
            with tempfile.NamedTemporaryFile(prefix=".upload-", suffix=".tmp", dir=destination.parent, delete=False) as output:
                temporary_name = output.name
                with source.open("rb") as input_stream:
                    shutil.copyfileobj(input_stream, output, length=1024 * 1024)
                output.flush()
                os.fsync(output.fileno())
            copied_digest, copied_size = _sha256_file(Path(temporary_name))
            if copied_digest != digest or copied_size != size:
                raise RegistryError(500, "storage_integrity_error", "stored archive did not match its verified digest")
            os.replace(temporary_name, destination)
            temporary_name = None
        finally:
            if temporary_name is not None:
                try:
                    Path(temporary_name).unlink()
                except OSError:
                    pass

    def publish(self, publisher_id: int, capability_id: str, archive_path: str | os.PathLike[str]) -> dict[str, Any]:
        if not isinstance(capability_id, str) or not _CAPABILITY_ID_RE.fullmatch(capability_id):
            raise RegistryError(400, "invalid_capability_id", "capability id is invalid")
        uploaded_archive = Path(archive_path)
        if not _regular_file_without_link(uploaded_archive):
            raise RegistryError(400, "invalid_package", "package archive must be a regular file")
        if uploaded_archive.stat().st_size > _MAX_ARCHIVE_BYTES:
            raise RegistryError(413, "package_too_large", "package archive exceeds 300 MiB")
        try:
            digest, size = _sha256_file(uploaded_archive)
            if size > _MAX_ARCHIVE_BYTES:
                raise RegistryError(413, "package_too_large", "package archive exceeds 300 MiB")
            with tempfile.TemporaryDirectory(prefix="verify-", dir=self.staging_dir) as temporary_directory:
                extracted = Path(temporary_directory) / "package"
                extract_package(uploaded_archive, extracted, limits=self.archive_limits)
                manifest = json.loads((extracted / "capability.json").read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError, PackageError) as exc:
            raise RegistryError(400, "invalid_package", f"package archive could not be verified: {exc}") from exc

        if manifest.get("id") != capability_id:
            raise RegistryError(400, "capability_id_mismatch", "route capability id does not match the package manifest")
        version = manifest.get("version")
        if not isinstance(version, str) or not _VERSION_RE.fullmatch(version):
            raise RegistryError(400, "invalid_version", "package manifest version is invalid")

        connection = self._connect()
        try:
            owner = connection.execute("SELECT owner_id FROM capabilities WHERE id = ?", (capability_id,)).fetchone()
            if owner is not None and int(owner["owner_id"]) != publisher_id:
                raise RegistryError(403, "not_capability_owner", "only the capability owner can publish versions")
            existing = connection.execute(
                "SELECT 1 FROM versions WHERE capability_id = ? AND version = ?",
                (capability_id, version),
            ).fetchone()
            if existing is not None:
                raise RegistryError(409, "version_exists", "capability version is immutable and already exists")
        finally:
            connection.close()

        self._ensure_object(uploaded_archive, digest, size)
        published_at = _now()

        try:
            with self._transaction() as connection:
                owner = connection.execute("SELECT owner_id FROM capabilities WHERE id = ?", (capability_id,)).fetchone()
                if owner is None:
                    connection.execute(
                        "INSERT INTO capabilities(id, owner_id, created_at) VALUES (?, ?, ?)",
                        (capability_id, publisher_id, published_at),
                    )
                elif int(owner["owner_id"]) != publisher_id:
                    raise RegistryError(403, "not_capability_owner", "only the capability owner can publish versions")
                connection.execute(
                    "INSERT INTO versions(capability_id, version, name, description, license, archive_sha256, archive_size, manifest_json, status, status_reason, published_at, published_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', NULL, ?, ?)",
                    (
                        capability_id,
                        version,
                        manifest["name"],
                        manifest["description"],
                        manifest["license"],
                        digest,
                        size,
                        _json_dump(manifest),
                        published_at,
                        publisher_id,
                    ),
                )
                self._audit(
                    connection,
                    publisher_id,
                    "version.published",
                    capability_id,
                    version,
                    {"sha256": digest, "size": size},
                )
        except sqlite3.IntegrityError as exc:
            raise RegistryError(409, "version_exists", "capability version is immutable and already exists") from exc

        return {
            "capability_id": capability_id,
            "version": version,
            "sha256": digest,
            "size": size,
            "status": "active",
            "published_at": _iso(published_at),
        }

    def search(self, query: str = "", publisher: str = "", limit: int = 25, offset: int = 0) -> dict[str, Any]:
        if len(query) > 200 or len(publisher) > 64:
            raise RegistryError(400, "invalid_search", "search values are too long")
        if not 1 <= limit <= 100 or offset < 0 or offset > 1_000_000:
            raise RegistryError(400, "invalid_pagination", "limit must be 1 to 100 and offset must be 0 to 1000000")
        pattern = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where: list[str] = []
        parameters: list[Any] = []
        if query:
            where.append("(c.id LIKE ? ESCAPE '\\' OR v.name LIKE ? ESCAPE '\\' OR v.description LIKE ? ESCAPE '\\' OR v.manifest_json LIKE ? ESCAPE '\\')")
            parameters.extend((pattern, pattern, pattern, pattern))
        if publisher:
            where.append("p.username_norm = ?")
            parameters.append(publisher.casefold())
        predicate = " AND ".join(where) if where else "1 = 1"
        sql = f"""
            SELECT c.id AS capability_id, p.username AS publisher, v.version, v.name, v.description,
                   v.license, v.status, v.published_at, v.manifest_json
            FROM capabilities c
            JOIN publishers p ON p.id = c.owner_id
            JOIN versions v ON v.capability_id = c.id AND v.version = (
                SELECT v2.version FROM versions v2
                WHERE v2.capability_id = c.id AND v2.status <> 'yanked'
                ORDER BY v2.published_at DESC, v2.rowid DESC LIMIT 1
            )
            WHERE {predicate}
            ORDER BY c.id
            LIMIT ? OFFSET ?
        """
        connection = self._connect()
        try:
            rows = connection.execute(sql, (*parameters, limit, offset)).fetchall()
        finally:
            connection.close()
        return {
            "items": [
                {
                    "id": row["capability_id"],
                    "publisher": row["publisher"],
                    "latest_version": row["version"],
                    "name": row["name"],
                    "description": row["description"],
                    "license": row["license"],
                    "status": row["status"],
                    "published_at": _iso(int(row["published_at"])),
                    "capability_type": "tools" if json.loads(row["manifest_json"]).get("tools") else "skills",
                    "tags": json.loads(row["manifest_json"]).get("tags", []),
                }
                for row in rows
            ],
            "limit": limit,
            "offset": offset,
        }

    def inspect_capability(self, capability_id: str, limit: int = 50, offset: int = 0) -> dict[str, Any]:
        if not 1 <= limit <= 100 or offset < 0 or offset > 1_000_000:
            raise RegistryError(400, "invalid_pagination", "limit must be 1 to 100 and offset must be 0 to 1000000")
        connection = self._connect()
        try:
            capability = connection.execute(
                "SELECT c.id, p.username AS publisher, c.created_at FROM capabilities c JOIN publishers p ON p.id = c.owner_id WHERE c.id = ?",
                (capability_id,),
            ).fetchone()
            if capability is None:
                raise RegistryError(404, "not_found", "capability was not found")
            versions = connection.execute(
                "SELECT version, name, description, license, archive_sha256, archive_size, status, status_reason, published_at, manifest_json FROM versions WHERE capability_id = ? ORDER BY published_at DESC, rowid DESC LIMIT ? OFFSET ?",
                (capability_id, limit, offset),
            ).fetchall()
            version_count = connection.execute(
                "SELECT COUNT(*) FROM versions WHERE capability_id = ?",
                (capability_id,),
            ).fetchone()[0]
        finally:
            connection.close()
        return {
            "id": capability["id"],
            "publisher": capability["publisher"],
            "created_at": _iso(int(capability["created_at"])),
            "versions": [self._version_dict(row, include_manifest=False) for row in versions],
            "version_count": int(version_count),
            "limit": limit,
            "offset": offset,
        }

    @staticmethod
    def _version_dict(row: sqlite3.Row, *, include_manifest: bool) -> dict[str, Any]:
        result = {
            "version": row["version"],
            "name": row["name"],
            "description": row["description"],
            "license": row["license"],
            "sha256": row["archive_sha256"],
            "size": int(row["archive_size"]),
            "status": row["status"],
            "status_reason": row["status_reason"],
            "published_at": _iso(int(row["published_at"])),
        }
        if include_manifest:
            result["manifest"] = json.loads(row["manifest_json"])
        return result

    def inspect_version(self, capability_id: str, version: str) -> dict[str, Any]:
        connection = self._connect()
        try:
            row = connection.execute(
                "SELECT version, name, description, license, archive_sha256, archive_size, status, status_reason, published_at, manifest_json FROM versions WHERE capability_id = ? AND version = ?",
                (capability_id, version),
            ).fetchone()
        finally:
            connection.close()
        if row is None:
            raise RegistryError(404, "not_found", "capability version was not found")
        return self._version_dict(row, include_manifest=True)

    def get_download(self, capability_id: str, version: str) -> tuple[Path, dict[str, Any]]:
        connection = self._connect()
        try:
            row = connection.execute(
                "SELECT archive_sha256, archive_size, status FROM versions WHERE capability_id = ? AND version = ?",
                (capability_id, version),
            ).fetchone()
        finally:
            connection.close()
        if row is None:
            raise RegistryError(404, "not_found", "capability version was not found")
        digest = row["archive_sha256"]
        path = self._object_path(digest)
        if not _regular_file_without_link(path):
            self.record_system_audit("archive.integrity_failure", capability_id, version, {"reason": "missing_or_unsafe_object"})
            raise RegistryError(500, "archive_unavailable", "verified package archive is unavailable")
        try:
            actual_digest, actual_size = _sha256_file(path)
        except OSError as exc:
            self.record_system_audit("archive.integrity_failure", capability_id, version, {"reason": "missing_object"})
            raise RegistryError(500, "archive_unavailable", "verified package archive is unavailable") from exc
        if actual_digest != digest or actual_size != int(row["archive_size"]):
            self.record_system_audit("archive.integrity_failure", capability_id, version, {"reason": "digest_mismatch"})
            raise RegistryError(500, "archive_integrity_failure", "stored package archive failed its digest check")
        metadata = {"sha256": digest, "size": actual_size, "status": row["status"]}
        self.record_system_audit("archive.downloaded", capability_id, version, {"sha256": digest, "size": actual_size})
        return path, metadata

    def change_version_status(
        self,
        publisher_id: int,
        capability_id: str,
        version: str,
        status: str,
        reason: str,
    ) -> dict[str, Any]:
        if status not in {"deprecated", "yanked"}:
            raise RegistryError(400, "invalid_status", "requested version status is invalid")
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 500:
            raise RegistryError(400, "invalid_reason", "reason must be 1 to 500 characters")
        try:
            reason.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise RegistryError(400, "invalid_reason", "reason contains invalid Unicode") from exc
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT c.owner_id, v.status FROM capabilities c JOIN versions v ON v.capability_id = c.id WHERE c.id = ? AND v.version = ?",
                (capability_id, version),
            ).fetchone()
            if row is None:
                raise RegistryError(404, "not_found", "capability version was not found")
            if int(row["owner_id"]) != publisher_id:
                raise RegistryError(403, "not_capability_owner", "only the capability owner can change version status")
            current = row["status"]
            if current == "yanked":
                raise RegistryError(409, "version_yanked", "a yanked version cannot be changed")
            if current == status:
                raise RegistryError(409, "status_unchanged", f"version is already {status}")
            connection.execute(
                "UPDATE versions SET status = ?, status_reason = ? WHERE capability_id = ? AND version = ?",
                (status, reason.strip(), capability_id, version),
            )
            self._audit(
                connection,
                publisher_id,
                f"version.{status}",
                capability_id,
                version,
                {"reason": reason.strip()},
            )
        return {"capability_id": capability_id, "version": version, "status": status, "reason": reason.strip()}

    def audit_events(self, publisher_id: int, capability_id: str = "", limit: int = 50, offset: int = 0) -> dict[str, Any]:
        if not 1 <= limit <= 100 or offset < 0 or offset > 1_000_000:
            raise RegistryError(400, "invalid_pagination", "limit must be 1 to 100 and offset must be 0 to 1000000")
        connection = self._connect()
        try:
            if capability_id:
                owner = connection.execute("SELECT owner_id FROM capabilities WHERE id = ?", (capability_id,)).fetchone()
                if owner is None:
                    raise RegistryError(404, "not_found", "capability was not found")
                if int(owner["owner_id"]) != publisher_id:
                    raise RegistryError(403, "not_capability_owner", "only the capability owner can inspect its audit events")
                rows = connection.execute(
                    "SELECT id, occurred_at, actor_id, action, capability_id, version, details_json FROM audit_events WHERE capability_id = ? ORDER BY id DESC LIMIT ? OFFSET ?",
                    (capability_id, limit, offset),
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT id, occurred_at, actor_id, action, capability_id, version, details_json FROM audit_events WHERE actor_id = ? ORDER BY id DESC LIMIT ? OFFSET ?",
                    (publisher_id, limit, offset),
                ).fetchall()
        finally:
            connection.close()
        return {
            "items": [
                {
                    "id": int(row["id"]),
                    "occurred_at": _iso(int(row["occurred_at"])),
                    "actor_id": row["actor_id"],
                    "action": row["action"],
                    "capability_id": row["capability_id"],
                    "version": row["version"],
                    "details": json.loads(row["details_json"]),
                }
                for row in rows
            ],
            "limit": limit,
            "offset": offset,
        }

    def record_system_audit(
        self,
        action: str,
        capability_id: str | None = None,
        version: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        with self._transaction() as connection:
            self._audit(connection, None, action, capability_id, version, details)
