"""Runs against a real SocialMCP API when SOCIALMCP_TEST_API_KEY is set (and SOCIALMCP_TEST_BASE_URL, e.g.
http://localhost:8787/api/v1). Schedules posts 30+ days out and removes them: nothing goes live.
"""

from __future__ import annotations

import base64
import os
from datetime import datetime, timedelta, timezone
from typing import Iterator

import pytest

from socialmcp import AsyncSocialMCP, ConflictError, NotFoundError, SocialMCP

KEY = os.environ.get("SOCIALMCP_TEST_API_KEY")
BASE_URL = os.environ.get("SOCIALMCP_TEST_BASE_URL")
PREFIX = "SDK python live test"

pytestmark = pytest.mark.skipif(not KEY, reason="SOCIALMCP_TEST_API_KEY is not set")

# A 1×1 PNG.
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


@pytest.fixture
def live() -> Iterator[SocialMCP]:
    with SocialMCP(api_key=KEY, base_url=BASE_URL) as client:
        yield client


def _clear_leftovers(social: SocialMCP) -> None:
    """Remove what an earlier, interrupted run left behind."""
    for p in social.posts.list_all(status=["scheduled", "canceled"]):
        if p.parts and p.parts[0].text.startswith(PREFIX):
            social.posts.delete(p.id)


def test_schedules_finds_edits_cancels_and_deletes_a_post(live: SocialMCP) -> None:
    me = live.me()
    assert me.user.id
    assert me.plan.plan.id
    assert len(live.networks.list()) > 0
    accounts = live.accounts.list()
    assert accounts, "the test user needs a connected account"
    account = accounts[0]
    _clear_leftovers(live)

    when = (datetime.now(timezone.utc) + timedelta(days=30)).replace(second=0, microsecond=0)
    created = live.posts.create(text=f"{PREFIX} (never published)", accounts=[account.id], scheduled_at=when)
    ids = [created.id]
    try:
        assert created.status == "scheduled"
        assert created.created_via == "api"
        assert created.scheduled_at == when
        assert created.targets[0].account_id == account.id

        # The same idempotency key returns the same post (an hour later: one account's posts need space between them).
        later = when + timedelta(hours=1)
        key = f"py-live-{created.id}"
        again = live.posts.create(text=f"{PREFIX} 2", accounts=[account.id], scheduled_at=later, idempotency_key=key)
        ids.append(again.id)
        repeat = live.posts.create(text=f"{PREFIX} 2", accounts=[account.id], scheduled_at=later, idempotency_key=key)
        assert repeat.id == again.id

        # A change shows up when listing what changed since just before it, least recently changed first.
        just_before = datetime.now(timezone.utc) - timedelta(seconds=2)
        edited = live.posts.update(created.id, text=f"{PREFIX}, edited")
        assert edited.parts[0].text == f"{PREFIX}, edited"
        assert edited.updated_at >= just_before
        changed = list(live.posts.list_all(updated_since=just_before, limit=1))
        assert created.id in [p.id for p in changed]
        assert [p.updated_at for p in changed] == sorted(p.updated_at for p in changed)

        found = [p.id for p in live.posts.list_all(from_=when - timedelta(days=1), to=when + timedelta(days=1))]
        assert created.id in found and again.id in found

        assert live.posts.cancel(created.id).status == "canceled"
    finally:
        for post_id in ids:
            live.posts.delete(post_id)
    with pytest.raises(NotFoundError):
        live.posts.get(created.id)


async def test_async_client_schedules_and_deletes_a_post() -> None:
    async with AsyncSocialMCP(api_key=KEY, base_url=BASE_URL) as social:
        accounts = await social.accounts.list()
        when = (datetime.now(timezone.utc) + timedelta(days=32)).replace(second=0, microsecond=0)
        created = await social.posts.create(text=f"{PREFIX} async", accounts=[accounts[0].id], scheduled_at=when)
        try:
            assert created.scheduled_at == when
            found = [p.id async for p in social.posts.list_all(status="scheduled", limit=1)]
            assert created.id in found
        finally:
            deleted = await social.posts.delete(created.id)
        assert deleted.deleted is True
        with pytest.raises(NotFoundError):
            await social.posts.get(created.id)


def test_uploads_an_image_directly_and_starts_an_upload_link(live: SocialMCP) -> None:
    direct = live.media.upload(PNG, filename="dot.png", alt="A dot")
    assert (direct.mime, direct.alt) == ("image/png", "A dot")
    up = live.uploads.create(size=len(PNG))
    assert up.parts == 1
    assert up.upload_url.startswith("http")


def test_sends_a_file_in_parts_through_the_upload_link(live: SocialMCP) -> None:
    # Sent as a video would be (create → parts with no key → complete); the API reads the real type.
    media = live.media.upload(PNG, filename="dot.png", content_type="video/mp4", alt="A dot, in parts")
    assert (media.mime, media.size, media.alt) == ("image/png", len(PNG), "A dot, in parts")


def test_reads_settings_and_posting_slots(live: SocialMCP) -> None:
    settings = live.settings.get()
    assert settings.timezone
    account = live.accounts.list()[0]
    now = datetime.now(timezone.utc)
    assert isinstance(live.posting_times.open(from_=now, to=now + timedelta(days=7)), list)
    if account.posting_times:
        assert isinstance(live.posting_times.next(accounts=[account.id]), list)
    else:
        # No posting slots yet: a real typed error, with the stable code and details.
        with pytest.raises(ConflictError) as info:
            live.posting_times.next(accounts=[account.id])
        assert info.value.code == "no_posting_times"
        assert info.value.details == {"accounts": [account.id]}
