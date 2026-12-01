from __future__ import annotations

from typing import AsyncIterator, Iterator

import pytest

from socialmcp import AsyncSocialMCP, SocialMCP

from .fake_server import FakeApi


@pytest.fixture
def api() -> Iterator[FakeApi]:
    server = FakeApi()
    yield server
    server.close()


@pytest.fixture
def social(api: FakeApi) -> Iterator[SocialMCP]:
    with SocialMCP(api_key="smcp_test", base_url=api.url, max_retries=2) as client:
        yield client


@pytest.fixture
async def asocial(api: FakeApi) -> AsyncIterator[AsyncSocialMCP]:
    async with AsyncSocialMCP(api_key="smcp_test", base_url=api.url, max_retries=2) as client:
        yield client


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    # Unit tests never read a real key or base URL from the environment.
    monkeypatch.delenv("SOCIALMCP_API_KEY", raising=False)
    monkeypatch.delenv("SOCIALMCP_BASE_URL", raising=False)
