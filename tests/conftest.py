"""Shared fixtures. No test may touch the network or require an API key."""

from __future__ import annotations

import socket
from pathlib import Path

import pytest

from product_generator.mock import FakeOpenAIClient
from product_generator.models import ProductData
from product_generator.openai_client import OpenAIClient

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


class NetworkAccessAttempted(RuntimeError):
    """Raised when code under test tries to open a socket."""


@pytest.fixture(autouse=True)
def block_network(monkeypatch):
    """Fail loudly if any test attempts a real network connection."""

    def guard(*args, **kwargs):
        raise NetworkAccessAttempted("network access is not allowed in tests")

    monkeypatch.setattr(socket.socket, "connect", guard)
    monkeypatch.setattr(socket.socket, "connect_ex", guard)
    monkeypatch.setattr(socket, "create_connection", guard)


@pytest.fixture(autouse=True)
def no_api_key(monkeypatch):
    """Guarantee no real credential is visible to the tests."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)


@pytest.fixture
def sample_image():
    from PIL import Image

    return Image.new("RGB", (12, 16), (10, 20, 30))


@pytest.fixture
def product_dict(sample_image):
    return {
        "id": 15970,
        "productDisplayName": "Turtle Check Men Navy Blue Shirt",
        "masterCategory": "Apparel",
        "baseColour": "Navy Blue",
        "season": "Fall",
        "usage": "Casual",
        "image": sample_image,
    }


@pytest.fixture
def product(product_dict):
    return ProductData.model_validate(product_dict)


@pytest.fixture
def fake_transport():
    return FakeOpenAIClient()


@pytest.fixture
def client(fake_transport):
    """A client wired to the offline fake, with sleeping and jitter neutralised."""
    return OpenAIClient(
        client=fake_transport,
        sleep=lambda _seconds: None,
        clock=_FakeClock(),
        jitter=lambda: 1.0,
    )


class _FakeClock:
    """Monotonic clock that advances 0.25s per read, for deterministic latency."""

    def __init__(self) -> None:
        self._now = 0.0

    def __call__(self) -> float:
        value = self._now
        self._now += 0.25
        return value


@pytest.fixture
def valid_listing_payload():
    from product_generator.mock import _DESCRIPTION_BODY, _FEATURES, _KEYWORDS

    return {
        "title": "Turtle Check Men Navy Blue Shirt",
        "description": _DESCRIPTION_BODY,
        "features": list(_FEATURES),
        "keywords": ", ".join(_KEYWORDS),
    }
