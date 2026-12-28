from __future__ import annotations

from typing import Any, Literal

import httpx


class JellyfinClient:
    """Minimal Jellyfin API client for library refresh, remote metadata search, and health checks."""

    def __init__(self, url: str, api_key: str, timeout: float = 15.0) -> None:
        self.url = url.strip().strip('"').strip("'").rstrip("/")
        self.api_key = api_key.strip().strip('"').strip("'")
        self.timeout = timeout

    @property
    def is_configured(self) -> bool:
        return bool(self.url and self.api_key)

    def _headers(self) -> dict[str, str]:
        return {
            "X-Emby-Token": self.api_key,
            "Authorization": f'MediaBrowser Token="{self.api_key}"',
        }

    def trigger_refresh(self) -> tuple[bool, str]:
        """Request a Jellyfin library scan via POST /Library/Refresh."""
        if not self.is_configured:
            return False, "Skipped (JELLYFIN_API_KEY not configured)"

        try:
            with httpx.Client(timeout=httpx.Timeout(self.timeout, connect=5.0)) as client:
                resp = client.post(f"{self.url}/Library/Refresh", headers=self._headers())
                resp.raise_for_status()
            return True, "Triggered Jellyfin library refresh"
        except Exception as exc:
            return False, f"Jellyfin refresh failed: {exc}"

    def remote_search(
        self, title: str, media_type: Literal["movie", "show"]
    ) -> list[dict[str, Any]]:
        """Query Jellyfin's built-in metadata providers via /Items/RemoteSearch/{Movie|Series}."""
        if not self.is_configured:
            return []
        endpoint = "Series" if media_type == "show" else "Movie"
        payload = {"SearchInfo": {"Name": title}, "IncludeDisabledProviders": False}
        try:
            with httpx.Client(timeout=httpx.Timeout(self.timeout, connect=5.0)) as client:
                resp = client.post(
                    f"{self.url}/Items/RemoteSearch/{endpoint}",
                    headers=self._headers(),
                    json=payload,
                )
                resp.raise_for_status()
                data = resp.json()
                return data if isinstance(data, list) else []
        except Exception:
            return []

    def health_check(self) -> tuple[bool, str]:
        """Check whether the Jellyfin server responds to /System/Info/Public."""
        if not self.url:
            return False, "Not configured"
        try:
            with httpx.Client(timeout=httpx.Timeout(10.0, connect=5.0)) as client:
                resp = client.get(f"{self.url}/System/Info/Public")
                resp.raise_for_status()
                info = resp.json()
                name = info.get("ServerName", "Jellyfin")
                version = info.get("Version", "unknown")
                key_status = "API key set" if self.api_key else "API key missing (refresh disabled)"
                return True, f"{name} v{version} ({key_status})"
        except Exception as exc:
            return False, f"Unreachable ({exc})"
