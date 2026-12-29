# Capability Registry Service v1

The reference registry stores verified `.cap` archives and searchable metadata. It does not install dependencies, import capability modules, invoke tools, or run package code. Its only package inspection path is safe archive extraction plus the static validator. Registry validation checks package structure and syntax; the Studio's rule-based security scan is a separate browser workflow and is not run by the registry.

Run the service with:

```powershell
python -m capability_system serve --database registry-data\registry.sqlite3 --storage registry-data --host 127.0.0.1 --port 8765
```

The service uses SQLite for publisher accounts, sessions, version metadata, and audit events. Archive bytes live in `storage/objects/<first-two-hex>/<sha256>.cap`. The archive upload limit is 300 MiB; the package extractor applies the entry, expanded-size, and compression-ratio limits in the package format spec.

## API

All routes use `/v1`. JSON responses are UTF-8. Authenticated requests send `Authorization: Bearer <access_token>`. Login tokens expire after 30 days; `POST /v1/sessions/revoke` revokes the current token.

| Method and path | Auth | Behavior |
| --- | --- | --- |
| `POST /v1/publishers/register` | no | JSON `{ "username", "password", "display_name" }`; creates a publisher. Usernames are case insensitive and unique. Passwords require 12 or more characters. |
| `POST /v1/sessions` | no | JSON `{ "username", "password" }`; returns a bearer token. |
| `POST /v1/sessions/revoke` | yes | Revokes the current bearer token. |
| `GET /v1/capabilities?q=&publisher=&limit=&offset=` | no | Searches capability IDs, names, descriptions, and tags. Yanked versions are omitted from search results. |
| `GET /v1/capabilities/{id}?limit=&offset=` | no | Inspects a capability and a page of published versions, including yanked versions. |
| `GET /v1/capabilities/{id}/versions/{version}` | no | Returns version metadata and the complete validated manifest. |
| `POST /v1/capabilities/{id}/versions` | yes | Uploads the raw ZIP body with `application/vnd.capability+zip`, `application/zip`, or `application/octet-stream`. The package manifest supplies the version. |
| `GET /v1/capabilities/{id}/versions/{version}/download` | no | Downloads the original verified ZIP. The response includes SHA-256 `ETag` and `Digest` headers and the version status. |
| `POST /v1/capabilities/{id}/versions/{version}/deprecate` | yes | JSON `{ "reason": "..." }`; marks a version deprecated. |
| `POST /v1/capabilities/{id}/versions/{version}/yank` | yes | JSON `{ "reason": "..." }`; removes a version from search while preserving direct inspection and download. Yanking is permanent. |
| `GET /v1/audit?capability_id=&limit=&offset=` | yes | Lists the publisher's audit events, or events for a capability they own. |
| `GET /v1/health` | no | Returns `{ "status": "ok" }`. |

The first publisher to publish a capability ID becomes its owner. Only that publisher can publish later versions or change version status. A `(capability ID, version)` pair can be published once; its manifest and archive digest are immutable. Capability ownership is based on first claim in this reference service; domain or organization ownership verification is outside v1.

The server enables CORS for local `http://localhost:<port>` and
`http://127.0.0.1:<port>` browser origins so the Vite Studio can call it
directly. CORS is not authentication. Publisher writes still require a bearer
token.

## Verification and audit

On upload, the service bounds the body size, safely extracts into a temporary directory, and runs package static validation. It checks the manifest ID against the route, computes the SHA-256 digest of the original archive, then stores the original ZIP under its digest. No package code is executed.

On download, the service re-hashes the stored archive and checks its recorded size before sending it. A missing or changed object fails closed and records an integrity failure event. Audit events cover publisher registration and login/logout, version publication, status changes, and downloads. Passwords and bearer tokens are never stored in audit records; only hashes of session tokens are stored.

## Deployment notes

The built-in HTTP server is intended as a small reference service. Put it behind HTTPS before exposing it outside a trusted local network, and apply request rate limits at the front proxy. It has no built-in email verification, publisher namespace proof, administrator role, password recovery, or rate limiting. Registry permissions describe package requests; they do not grant runtime access because the registry never runs capabilities.
