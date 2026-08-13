from __future__ import annotations

import pytest

from opendota_client import BASE_URL, OpenDotaClient, OpenDotaError


@pytest.mark.asyncio
async def test_get_player_ok(httpx_mock, sample_player: dict) -> None:
    httpx_mock.add_response(url=f"{BASE_URL}/players/123456789", json=sample_player)
    client = OpenDotaClient()
    try:
        data = await client.get_player(123456789)
    finally:
        await client.close()
    assert data is not None
    assert data["profile"]["personaname"] == "TestPlayer"


@pytest.mark.asyncio
async def test_get_player_404(httpx_mock) -> None:
    httpx_mock.add_response(url=f"{BASE_URL}/players/1", status_code=404)
    client = OpenDotaClient()
    try:
        data = await client.get_player(1)
    finally:
        await client.close()
    assert data is None


@pytest.mark.asyncio
async def test_get_player_empty_profile(httpx_mock) -> None:
    httpx_mock.add_response(url=f"{BASE_URL}/players/1", json={"profile": None, "rank_tier": None})
    client = OpenDotaClient()
    try:
        data = await client.get_player(1)
    finally:
        await client.close()
    assert data is None


@pytest.mark.asyncio
async def test_rate_limited(httpx_mock) -> None:
    httpx_mock.add_response(url=f"{BASE_URL}/players/1/matches?limit=1", status_code=429)
    client = OpenDotaClient()
    try:
        with pytest.raises(OpenDotaError) as exc:
            await client.get_player_matches(1, limit=1)
    finally:
        await client.close()
    assert exc.value.is_rate_limited is True
    assert exc.value.status_code == 429
