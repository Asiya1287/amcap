"""Local and registry capability discovery with stable candidate ranking."""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from .runtime import CapabilityRuntime, RuntimePolicyError


class DiscoveryError(Exception):
    """A registry discovery or inspection request failed."""


class CapabilityDiscovery:
    """Merge a user's local installs with optional public registry results.

    Local discovery uses only ``CapabilityRuntime`` state. Registry requests
    happen only when ``include_registry=True`` and a registry URL is configured.
    """

    def __init__(self, runtime: CapabilityRuntime, registry_url: str | None = None, *, timeout: float = 5.0):
        self.runtime = runtime
        self.registry_url = registry_url.rstrip("/") if registry_url else None
        self.timeout = timeout

    @staticmethod
    def _score(query: str, item: dict[str, Any]) -> int:
        if not query:
            return 0
        normalized = query.casefold().strip()
        capability_id = str(item.get("id", "")).casefold()
        name = str(item.get("name", "")).casefold()
        description = str(item.get("description", "")).casefold()
        if capability_id == normalized:
            return 1000
        if name == normalized:
            return 950
        if capability_id.startswith(normalized):
            return 800
        if name.startswith(normalized):
            return 750
        if normalized in name:
            return 600
        if normalized in capability_id:
            return 500
        if normalized in description:
            return 300
        terms = [term for term in re.split(r"\W+", normalized) if term]
        if terms and all(term in f"{name} {description}" for term in terms):
            return 180
        return 0

    def _registry_search(self, query: str, limit: int) -> list[dict[str, Any]]:
        if self.registry_url is None:
            return []
        params = urlencode({"q": query, "limit": min(max(limit, 1), 100)})
        url = f"{self.registry_url}/v1/capabilities?{params}"
        request = Request(url, headers={"Accept": "application/json"}, method="GET")
        try:
            with urlopen(request, timeout=self.timeout) as response:
                content_length = response.headers.get("Content-Length")
                if content_length and int(content_length) > 5 * 1024 * 1024:
                    raise DiscoveryError("registry search response exceeds 5 MiB")
                payload = response.read(5 * 1024 * 1024 + 1)
            if len(payload) > 5 * 1024 * 1024:
                raise DiscoveryError("registry search response exceeds 5 MiB")
            decoded = json.loads(payload.decode("utf-8"))
        except DiscoveryError:
            raise
        except (HTTPError, URLError, OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
            raise DiscoveryError(f"registry search failed: {exc}") from exc
        items = decoded.get("items") if isinstance(decoded, dict) else None
        if not isinstance(items, list):
            raise DiscoveryError("registry returned an invalid search response")
        return [item for item in items if isinstance(item, dict)]

    def discover(
        self,
        user_id: str,
        query: str = "",
        *,
        include_registry: bool = True,
        limit: int = 25,
    ) -> dict[str, Any]:
        if len(query) > 200 or not 1 <= limit <= 100:
            raise DiscoveryError("query must be at most 200 characters and limit must be 1 to 100")
        merged: dict[str, dict[str, Any]] = {}
        for local in self.runtime.list_installed(user_id):
            score = self._score(query, local)
            if query and score == 0:
                continue
            merged[local["id"]] = {
                "id": local["id"],
                "name": local["name"],
                "description": local["description"],
                "license": local["license"],
                "installed": True,
                "installed_version": local["version"],
                "latest_version": local["version"],
                "sources": ["local"],
                "score": score + 250,
            }

        registry_error: str | None = None
        if include_registry and self.registry_url:
            try:
                for remote in self._registry_search(query, limit):
                    capability_id = remote.get("id")
                    if not isinstance(capability_id, str):
                        continue
                    candidate = merged.get(capability_id)
                    if candidate is None:
                        candidate = {
                            "id": capability_id,
                            "name": remote.get("name", ""),
                            "description": remote.get("description", ""),
                            "license": remote.get("license", ""),
                            "installed": False,
                            "installed_version": None,
                            "latest_version": remote.get("latest_version"),
                            "sources": ["registry"],
                            "score": self._score(query, remote),
                        }
                        merged[capability_id] = candidate
                    else:
                        candidate["sources"].append("registry")
                        candidate["latest_version"] = remote.get("latest_version") or candidate["latest_version"]
                        candidate["score"] = max(candidate["score"], self._score(query, remote)) + 25
                    candidate["publisher"] = remote.get("publisher")
                    candidate["registry_status"] = remote.get("status")
            except DiscoveryError as exc:
                registry_error = str(exc)

        candidates = sorted(merged.values(), key=lambda item: (-item["score"], item["id"]))[:limit]
        return {"items": candidates, "registry_error": registry_error, "registry_queried": bool(include_registry and self.registry_url)}

    def inspect(self, user_id: str, capability_id: str, *, include_registry: bool = True) -> dict[str, Any]:
        try:
            local = self.runtime.inspect_installed(user_id, capability_id)
        except RuntimePolicyError:
            local = None
        if not include_registry or self.registry_url is None:
            if local is None:
                raise DiscoveryError("capability is not installed locally and registry discovery is disabled")
            return {"local": local, "registry": None}

        url = f"{self.registry_url}/v1/capabilities/{quote(capability_id, safe='')}"
        request = Request(url, headers={"Accept": "application/json"}, method="GET")
        try:
            with urlopen(request, timeout=self.timeout) as response:
                payload = response.read(5 * 1024 * 1024 + 1)
            if len(payload) > 5 * 1024 * 1024:
                raise DiscoveryError("registry inspection response exceeds 5 MiB")
            remote = json.loads(payload.decode("utf-8"))
        except DiscoveryError:
            raise
        except (HTTPError, URLError, OSError, UnicodeError, json.JSONDecodeError) as exc:
            if local is not None:
                return {"local": local, "registry": None, "registry_error": str(exc)}
            raise DiscoveryError(f"registry inspection failed: {exc}") from exc
        return {"local": local, "registry": remote}
