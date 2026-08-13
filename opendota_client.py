"""Async OpenDota API wrapper. All HTTP to OpenDota goes through this module."""

from __future__ import annotations

import logging
import os
from typing import Any

import httpx

log = logging.getLogger(__name__)

BASE_URL = "https://api.opendota.com/api"
DEFAULT_TIMEOUT = 10.0


class OpenDotaError(Exception):
    """Raised when an OpenDota request fails (non-404)."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        is_rate_limited: bool = False,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.is_rate_limited = is_rate_limited


class OpenDotaClient:
    def __init__(
        self,
        *,
        api_key: str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._api_key = api_key or os.getenv("OPENDOTA_API_KEY") or None
        self._owns_client = http_client is None
        self._http = http_client or httpx.AsyncClient(timeout=timeout)

    async def close(self) -> None:
        if self._owns_client:
            await self._http.aclose()

    def _params(self, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        params: dict[str, Any] = dict(extra or {})
        if self._api_key:
            params["api_key"] = self._api_key
        return params

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        url = f"{BASE_URL}{path}"
        try:
            response = await self._http.get(url, params=self._params(params))
        except httpx.TimeoutException as exc:
            log.warning('{"event":"opendota_timeout","path":"%s"}', path)
            raise OpenDotaError(f"OpenDota timed out for {path}") from exc
        except httpx.HTTPError as exc:
            log.warning('{"event":"opendota_http_error","path":"%s","error":"%s"}', path, exc)
            raise OpenDotaError(f"OpenDota request failed for {path}") from exc

        if response.status_code == 404:
            return None
        if response.status_code == 429:
            log.warning('{"event":"opendota_rate_limited","path":"%s","status":429}', path)
            raise OpenDotaError(
                "OpenDota rate limit (429)",
                status_code=429,
                is_rate_limited=True,
            )
        if response.status_code >= 400:
            log.warning(
                '{"event":"opendota_error","path":"%s","status":%s}',
                path,
                response.status_code,
            )
            raise OpenDotaError(
                f"OpenDota returned HTTP {response.status_code} for {path}",
                status_code=response.status_code,
            )
        return response.json()

    async def get_player(self, account_id: int) -> dict[str, Any] | None:
        data = await self._get(f"/players/{account_id}")
        if not isinstance(data, dict):
            return None
        # Unknown IDs often 200 with a null/missing profile instead of 404.
        if not data.get("profile"):
            return None
        return data

    async def get_player_matches(
        self,
        account_id: int,
        *,
        limit: int = 1,
    ) -> list[dict[str, Any]] | None:
        data = await self._get(
            f"/players/{account_id}/matches",
            params={"limit": limit},
        )
        if data is None:
            return None
        if not isinstance(data, list):
            return []
        return data

    async def get_match(self, match_id: int) -> dict[str, Any] | None:
        data = await self._get(f"/matches/{match_id}")
        return data if isinstance(data, dict) else None

    async def get_player_wl(self, account_id: int) -> dict[str, Any] | None:
        data = await self._get(f"/players/{account_id}/wl")
        return data if isinstance(data, dict) else None

    async def get_player_heroes(self, account_id: int) -> list[dict[str, Any]] | None:
        data = await self._get(f"/players/{account_id}/heroes")
        if data is None:
            return None
        if not isinstance(data, list):
            return []
        return data

    async def get_heroes(self) -> list[dict[str, Any]]:
        data = await self._get("/heroes")
        if not isinstance(data, list):
            raise OpenDotaError("OpenDota /heroes returned an unexpected payload")
        return data

    async def get_hero_stats(self) -> list[dict[str, Any]]:
        data = await self._get("/heroStats")
        if not isinstance(data, list):
            raise OpenDotaError("OpenDota /heroStats returned an unexpected payload")
        return data
