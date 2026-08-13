from __future__ import annotations

import json
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.fixture
def sample_match() -> dict:
    return load_fixture("match.json")


@pytest.fixture
def unparsed_match() -> dict:
    return load_fixture("match_unparsed.json")


@pytest.fixture
def sample_player() -> dict:
    return load_fixture("player.json")
