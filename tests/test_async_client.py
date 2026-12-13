"""AsyncSocialMCP: the same API, awaited. Covers what differs from the sync client's code paths."""

from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from socialmcp import (
    APIConnectionError,
    APIError,
    APITimeoutError,
    AsyncSocialMCP,
    NotFoundError,
    RateLimitError,
    SocialMCPError,
    UnprocessableEntityError,
    __version__,
)
from socialmcp.types import Article

from .fake_server import DROP, HANG, FakeApi, Reply, Seen, post, upload_link


async def test_sends_the_api_key_and_client_headers(api: FakeApi, asocial: AsyncSocialMCP) -> None:
    api.on("GET", "/api/v1/me", Reply(body={"user": {"id": "u1"}}))
    assert (await asocial.me()).user.id == "u1"
    h = api.seen[0].headers
    assert h["authorization"] == "Bearer smcp_test"
    assert h["x-socialmcp-client"] == f"python/{__version__}"


def test_explains_a_missing_api_key() -> None:
    with pytest.raises(SocialMCPError, match="SOCIALMCP_API_KEY"):
        AsyncSocialMCP()


async def test_calls_every_endpoint(api: FakeApi, asocial: AsyncSocialMCP) -> None:
    api.on("GET", "/api/v1/networks", Reply(body={"networks": [{"id": "x"}]}))
    api.on("GET", "/api/v1/settings", Reply(body={"timezone": "UTC"}))
    api.on("PATCH", "/api/v1/settings", Reply(body={"timezone": "UTC"}))
    api.on("GET", "/api/v1/accounts", Reply(body={"accounts": [{"id": "acc_1"}]}))
    api.on("PATCH", "/api/v1/accounts/acc_1", Reply(body={"id": "acc_1"}))
    api.on("POST", "/api/v1/accounts/connect", Reply(body={"url": "https://c", "expiresAt": "z"}))
    api.on("PUT", "/api/v1/posting-times", Reply(body={"accounts": [], "moved": 0, "kept": 2}))
    api.on("GET", "/api/v1/posting-times/open", Reply(body={"open": []}))
    api.on("GET", "/api/v1/posting-times/next", Reply(body={"next": []}))
    api.on("POST", "/api/v1/login-links", Reply(body={"url": "https://l", "expiresAt": "z"}))
    api.on("POST", "/api/v1/posts", Reply(201, post()))
    api.on("GET", "/api/v1/posts/pst_1", Reply(body=post()))
    api.on("PATCH", "/api/v1/posts/pst_1", Reply(body=post()))
    api.on("POST", "/api/v1/posts/pst_1/cancel", Reply(body=post(status="canceled")))
    api.on("POST", "/api/v1/posts/pst_1/retry", Reply(body=post()))
    api.on("DELETE", "/api/v1/posts/pst_1", Reply(body={"deleted": True, "deletedFrom": [], "stillLive": []}))
    api.on("POST", "/api/v1/media", Reply(201, {"id": "med_1", "mime": "image/png", "size": 1, "alt": None}))
    api.on("POST", "/api/v1/uploads", Reply(201, {"id": "upl_1"}))

    await asocial.networks.list()
    await asocial.settings.get()
    await asocial.settings.update(approval_mode="ask_first", default_networks=["x"])
    await asocial.accounts.list()
    await asocial.accounts.update("acc_1", x_long_posts="off")
    await asocial.accounts.connect("bluesky")
    assert (await asocial.posting_times.set(times=[])).kept == 2
    await asocial.posting_times.open(from_="2030-01-01T00:00:00Z", to=datetime(2030, 1, 8, tzinfo=timezone.utc))
    await asocial.posting_times.next(accounts=["acc_1"])
    await asocial.login_links.create()
    await asocial.posts.create(
        text="Hi", posting_time=datetime(2030, 1, 2, 9, tzinfo=timezone.utc), idempotency_key="k"
    )
    await asocial.posts.get("pst_1")
    await asocial.posts.update("pst_1", posting_time="next")
    assert (await asocial.posts.cancel("pst_1")).status == "canceled"
    await asocial.posts.retry("pst_1")
    deleted = await asocial.posts.delete("pst_1")
    assert deleted.deleted and deleted.still_live == []
    await asocial.media.create(url="https://example.com/a.png")
    await asocial.uploads.create(size=1)

    calls = [f"{s.method} {s.path}" + (f"?{s.raw_query}" if s.raw_query else "") for s in api.seen]
    assert calls == [
        "GET /api/v1/networks",
        "GET /api/v1/settings",
        "PATCH /api/v1/settings",
        "GET /api/v1/accounts",
        "PATCH /api/v1/accounts/acc_1",
        "POST /api/v1/accounts/connect",
        "PUT /api/v1/posting-times",
        "GET /api/v1/posting-times/open?from=2030-01-01T00%3A00%3A00Z&to=2030-01-08T00%3A00%3A00.000Z",
        "GET /api/v1/posting-times/next?accounts=acc_1",
        "POST /api/v1/login-links",
        "POST /api/v1/posts",
        "GET /api/v1/posts/pst_1",
        "PATCH /api/v1/posts/pst_1",
        "POST /api/v1/posts/pst_1/cancel",
        "POST /api/v1/posts/pst_1/retry",
        "DELETE /api/v1/posts/pst_1",
        "POST /api/v1/media",
        "POST /api/v1/uploads",
    ]
    bodies = [s.json for s in api.seen]
    assert bodies[2] == {"approvalMode": "ask_first", "defaultNetworks": ["x"]}
    assert bodies[4] == {"xLongPosts": "off"}
    assert bodies[6] == {"times": []}
    assert bodies[9] == {}
    assert bodies[10] == {"text": "Hi", "postingTime": "2030-01-02T09:00:00.000Z", "idempotencyKey": "k"}
    assert bodies[12] == {"postingTime": "next"}
    assert bodies[16] == {"url": "https://example.com/a.png"}


async def test_an_empty_accounts_list_for_posting_slots_is_sent_not_widened_to_every_account(
    api: FakeApi, asocial: AsyncSocialMCP
) -> None:
    api.on("PUT", "/api/v1/posting-times", Reply(422, {"error": {"code": "invalid_request", "message": "Too few"}}))
    with pytest.raises(UnprocessableEntityError):
        await asocial.posting_times.set(times=[], accounts=[])
    assert api.seen[0].json == {"times": [], "accounts": []}


async def test_publishes_an_x_article_and_edits_it_by_its_part(api: FakeApi, asocial: AsyncSocialMCP) -> None:
    text = "# Why\n\nIt was **slow**."
    article = {"title": "How we cut our build time in half", "cover": "med_cover"}
    api.on("POST", "/api/v1/posts", Reply(201, post(kind="article", parts=[{"text": text, "article": article}])))
    api.on(
        "PATCH",
        "/api/v1/posts/pst_1",
        Reply(body=post(kind="article", parts=[{"text": "Shorter.", "article": {"title": "A new title"}}])),
    )

    created = await asocial.posts.create(
        article={"title": "How we cut our build time in half", "cover": "med_cover"},
        text=text,
        networks=["x"],
        idempotency_key="k",
    )
    assert api.seen[0].json == {"text": text, "article": article, "networks": ["x"], "idempotencyKey": "k"}
    assert created.kind == "article"
    assert created.parts[0].article is not None and created.parts[0].article.cover == "med_cover"

    # A cover that isn't set is left out, on the post and on a part.
    await asocial.posts.create(text="Body", article=Article(title="No cover"), idempotency_key="k")
    assert api.seen[1].json == {"text": "Body", "article": {"title": "No cover"}, "idempotencyKey": "k"}
    edited = await asocial.posts.update("pst_1", parts=[{"text": "Shorter.", "article": {"title": "A new title"}}])
    assert api.seen[2].json == {"parts": [{"text": "Shorter.", "article": {"title": "A new title"}}]}
    assert edited.parts[0].article == Article(title="A new title")


@pytest.mark.parametrize("field", ["networks", "accounts"])
async def test_an_empty_networks_or_accounts_list_is_sent_not_widened_to_the_defaults(
    api: FakeApi, asocial: AsyncSocialMCP, field: str
) -> None:
    api.on("POST", "/api/v1/posts", Reply(422, {"error": {"code": "invalid_request", "message": "Too few"}}))
    with pytest.raises(UnprocessableEntityError):
        await asocial.posts.create(text="Hi", idempotency_key="k", **{field: []})  # type: ignore[arg-type]
    assert api.seen[0].json == {"text": "Hi", field: [], "idempotencyKey": "k"}


async def test_list_all_is_an_async_iterator_that_follows_next_cursor(api: FakeApi, asocial: AsyncSocialMCP) -> None:
    def pages(s: Seen) -> Reply:
        if s.query.get("cursor") == "c2":
            return Reply(body={"posts": [post(id="c")], "nextCursor": None})
        return Reply(body={"posts": [post(id="a"), post(id="b")], "nextCursor": "c2"})

    api.on("GET", "/api/v1/posts", pages)
    ids = [p.id async for p in asocial.posts.list_all(from_="2030-01-01T00:00:00Z", status="scheduled")]
    assert ids == ["a", "b", "c"]
    assert [s.query.get("cursor") for s in api.seen] == [None, "c2"]
    assert api.seen[0].query == {"from": "2030-01-01T00:00:00Z", "status": "scheduled"}


async def test_typed_errors(api: FakeApi, asocial: AsyncSocialMCP) -> None:
    api.on(
        "POST",
        "/api/v1/posts",
        Reply(422, {"error": {"code": "too_long", "message": "Too long", "details": {"network": "x"}}}),
    )
    api.on("GET", "/api/v1/posts/nope", Reply(404, raw=b"<html>gone</html>", content_type="text/html"))
    with pytest.raises(UnprocessableEntityError) as info:
        await asocial.posts.create(text="x" * 300)
    assert (info.value.code, info.value.details) == ("too_long", {"network": "x"})
    with pytest.raises(NotFoundError) as nf:
        await asocial.posts.get("nope")
    assert nf.value.code == "unknown" and nf.value.message == "<html>gone</html>"


async def test_a_success_whose_body_is_not_json_raises_a_socialmcp_error(api: FakeApi, asocial: AsyncSocialMCP) -> None:
    api.on("GET", "/api/v1/settings", Reply(200, raw=b"<html>Welcome to the proxy</html>", content_type="text/html"))
    with pytest.raises(SocialMCPError, match=r"answered 200 with something that isn't JSON: <html>Welcome") as info:
        await asocial.settings.get()
    assert not isinstance(info.value, APIError)


async def test_a_single_string_where_a_list_is_expected_is_refused_not_split_into_characters(
    api: FakeApi, asocial: AsyncSocialMCP
) -> None:
    with pytest.raises(TypeError, match=r"accounts=\['acc_1'\]"):
        await asocial.posts.create(text="Hi", accounts="acc_1")
    with pytest.raises(TypeError, match=r"networks=\['x'\]"):
        await asocial.posts.create(text="Hi", networks="x")  # type: ignore[arg-type]
    with pytest.raises(TypeError, match=r"accounts=\['acc_1'\]"):
        await asocial.posting_times.set(times=[], accounts="acc_1")
    with pytest.raises(TypeError, match=r"accounts=\['acc_1'\]"):
        await asocial.posting_times.next(accounts="acc_1")
    with pytest.raises(TypeError, match=r"default_networks=\['x'\]"):
        await asocial.settings.update(default_networks="x")  # type: ignore[arg-type]
    assert api.seen == []


async def test_retries_with_the_same_idempotency_key_and_never_retries_429(
    api: FakeApi, asocial: AsyncSocialMCP
) -> None:
    api.on(
        "POST",
        "/api/v1/posts",
        Reply(504, {"error": {"code": "timeout", "message": "Slow"}}, {"Retry-After": "0"}),
        times=1,
    )
    api.on("POST", "/api/v1/posts", Reply(201, post()))
    await asocial.posts.create(text="Hi")
    assert len(api.seen) == 2
    assert api.seen[0].json["idempotencyKey"] == api.seen[1].json["idempotencyKey"]

    api.seen.clear()
    api.on("GET", "/api/v1/me", Reply(429, {"error": {"code": "daily_limit", "message": "Limit"}}))
    with pytest.raises(RateLimitError):
        await asocial.me()
    assert len(api.seen) == 1


async def test_connection_errors_and_timeouts(api: FakeApi, asocial: AsyncSocialMCP) -> None:
    api.on("GET", "/api/v1/me", DROP)
    api.on("GET", "/api/v1/settings", HANG)
    with pytest.raises(APIConnectionError):
        await asocial.me(max_retries=1)
    assert len(api.seen) == 2
    with pytest.raises(APITimeoutError):
        await asocial.settings.get(timeout=0.1, max_retries=0)


async def test_uploads_an_image_as_multipart(api: FakeApi, asocial: AsyncSocialMCP) -> None:
    api.on("POST", "/api/v1/media", Reply(201, {"id": "med_img", "mime": "image/jpeg", "size": 3, "alt": "Cat"}))
    media = await asocial.media.upload(b"\xff\xd8\xff", filename="cat.jpg", alt="Cat")
    assert media.id == "med_img"
    text = api.seen[0].body.decode("latin1")
    assert 'filename="cat.jpg"' in text and "Content-Type: image/jpeg" in text and "Cat" in text


async def test_streams_a_video_from_disk_in_parts(api: FakeApi, asocial: AsyncSocialMCP, tmp_path: Path) -> None:
    size = 200_000
    part_size = 100_000
    data = bytes(i % 253 for i in range(size))
    file = tmp_path / "demo.mp4"
    file.write_bytes(data)
    api.on(
        "POST",
        "/api/v1/uploads",
        Reply(
            201,
            {
                "id": "upl_1",
                "mediaId": "med_vid",
                "size": size,
                "partSize": part_size,
                "parts": 2,
                "uploadUrl": f"{api.origin}/u/upl_1",
                "expiresAt": "z",
            },
        ),
    )
    failed: list[bool] = []

    def part(s: Seen) -> Reply | str:
        if s.path.endswith("/1") and not failed:
            failed.append(True)
            return DROP
        return Reply(body={})

    api.on("PUT", re.compile(r"^/u/upl_1/parts/\d$"), part)
    api.on("POST", "/u/upl_1/complete", Reply(body={"id": "med_vid", "mime": "video/mp4", "size": size, "alt": "Demo"}))

    media = await asocial.media.upload(file, alt="Demo")
    assert media.id == "med_vid"
    parts = [s for s in api.seen if s.method == "PUT"]
    assert [p.path for p in parts] == ["/u/upl_1/parts/1", "/u/upl_1/parts/1", "/u/upl_1/parts/2"]
    assert all("authorization" not in p.headers for p in parts)
    assert parts[1].body + parts[2].body == data
    assert "authorization" not in api.seen[-1].headers


async def test_the_timeout_covers_the_whole_response_body(api: FakeApi, asocial: AsyncSocialMCP) -> None:
    # Each byte arrives well within the timeout, but the whole body takes about 4 s.
    api.on("GET", "/api/v1/me", Reply(body={"user": {"id": "u1"}, "pad": "x" * 60}, drip=0.05))
    started = time.monotonic()
    with pytest.raises(APITimeoutError):
        await asocial.me(timeout=0.5, max_retries=0)
    assert time.monotonic() - started < 1.5


async def test_an_answer_missing_a_required_list_raises_a_socialmcp_error(
    api: FakeApi, asocial: AsyncSocialMCP
) -> None:
    api.on("GET", "/api/v1/networks", Reply(body={}))
    api.on("GET", "/api/v1/posts", Reply(body={"nextCursor": None}))
    with pytest.raises(SocialMCPError, match="no networks list"):
        await asocial.networks.list()
    with pytest.raises(SocialMCPError, match="no posts list"):
        await asocial.posts.list()
    assert len(api.seen) == 2


async def test_uploads_refuse_empty_files_and_links_that_do_not_fit(api: FakeApi, asocial: AsyncSocialMCP) -> None:
    with pytest.raises(SocialMCPError, match="is empty"):
        await asocial.media.upload(b"", filename="clip.mp4")
    assert api.seen == []
    # A generic content type falls back to the .mov extension: a video, so it asks for an upload link.
    api.on("POST", "/api/v1/uploads", Reply(201, upload_link(api.origin, 4, 2, 1)))
    with pytest.raises(SocialMCPError, match="doesn't fit this file"):
        await asocial.media.upload(b"\0\0\0\0", filename="clip.mov", content_type="binary/octet-stream")
    assert [s.path for s in api.seen] == ["/api/v1/uploads"]


async def test_video_parts_get_ten_minutes_unless_the_upload_has_its_own_timeout(api: FakeApi) -> None:
    api.on("POST", "/api/v1/uploads", Reply(201, upload_link(api.origin, 4, 4, 1)))

    def slow(_s: Seen) -> Reply:
        time.sleep(0.6)  # longer than the client's timeout
        return Reply(body={})

    api.on("PUT", "/u/upl_9/parts/1", slow)
    api.on("POST", "/u/upl_9/complete", Reply(body={"id": "med_vid", "mime": "video/mp4", "size": 4}))
    async with AsyncSocialMCP(api_key="k", base_url=api.url, timeout=0.3, max_retries=0) as quick:
        assert (await quick.media.upload(b"\0\0\0\0", filename="clip.mp4")).id == "med_vid"
        with pytest.raises(APITimeoutError):
            await quick.media.upload(b"\0\0\0\0", filename="clip.mp4", timeout=0.3)


async def test_list_all_passes_updated_since_on_and_stops_on_an_empty_cursor(
    api: FakeApi, asocial: AsyncSocialMCP
) -> None:
    def pages(s: Seen) -> Reply:
        if "cursor" not in s.query:
            return Reply(body={"posts": [post(id="a")], "nextCursor": "c2"})
        return Reply(body={"posts": [post(id="b")], "nextCursor": ""})

    api.on("GET", "/api/v1/posts", pages)
    since = datetime(2030, 1, 1, 9, 30, tzinfo=timezone.utc)
    posts = [p async for p in asocial.posts.list_all(updated_since=since)]
    assert [p.id for p in posts] == ["a", "b"]
    assert posts[0].updated_at == datetime(2029, 12, 1, 9, 0, tzinfo=timezone.utc)
    assert [s.query for s in api.seen] == [
        {"updatedSince": "2030-01-01T09:30:00.000Z"},
        {"updatedSince": "2030-01-01T09:30:00.000Z", "cursor": "c2"},
    ]
