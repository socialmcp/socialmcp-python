from __future__ import annotations

import re
import time
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path
from typing import Any

import pytest

from socialmcp import (
    APIConnectionError,
    APIError,
    APITimeoutError,
    AuthenticationError,
    InternalServerError,
    NotFoundError,
    RateLimitError,
    SocialMCP,
    SocialMCPError,
    UnprocessableEntityError,
    __version__,
)
from socialmcp.types import Article, CreatedPost, Part, Post

from .fake_server import DROP, HANG, FakeApi, Reply, Seen, post, target, upload_link

# ─── Client ──────────────────────────────────────────────────────────────────────────────────────


def test_sends_the_api_key_and_client_headers(api: FakeApi, social: SocialMCP) -> None:
    api.on("GET", "/api/v1/me", Reply(body={"user": {"id": "u1"}}))
    me = social.me()
    assert me.user.id == "u1"
    h = api.seen[0].headers
    assert h["authorization"] == "Bearer smcp_test"
    assert h["accept"] == "application/json"
    assert h["user-agent"] == f"socialmcp-python/{__version__}"
    assert h["x-socialmcp-client"] == f"python/{__version__}"


def test_reads_the_key_and_base_url_from_the_environment(api: FakeApi, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOCIALMCP_API_KEY", "smcp_env")
    monkeypatch.setenv("SOCIALMCP_BASE_URL", api.url + "/")
    api.on("GET", "/api/v1/settings", Reply(body={"timezone": "UTC"}))
    with SocialMCP() as social:
        assert social.settings.get().timezone == "UTC"
    assert api.seen[0].headers["authorization"] == "Bearer smcp_env"


def test_explains_a_missing_api_key() -> None:
    with pytest.raises(SocialMCPError, match=r"SOCIALMCP_API_KEY.*section=developers"):
        SocialMCP()


def test_default_headers_and_with_options(api: FakeApi, social: SocialMCP) -> None:
    api.on("GET", "/api/v1/me", HANG)
    with SocialMCP(api_key="k", base_url=api.url, default_headers={"X-Team": "growth"}) as custom:
        quick = custom.with_options(timeout=0.1, max_retries=0)
        with pytest.raises(APITimeoutError):
            quick.me()
        assert custom.timeout == 60.0
    assert api.seen[0].headers["x-team"] == "growth"
    assert len(api.seen) == 1


# ─── Resources ───────────────────────────────────────────────────────────────────────────────────


def test_calls_every_endpoint_with_the_right_method_path_query_and_body(api: FakeApi, social: SocialMCP) -> None:
    api.on(
        "GET",
        "/api/v1/networks",
        Reply(body={"networks": [{"id": "x", "name": "X", "characterLimit": 280, "threads": True, "maxImages": 4}]}),
    )
    api.on("PATCH", "/api/v1/settings", Reply(body={"timezone": "Europe/Paris"}))
    api.on("GET", "/api/v1/accounts", Reply(body={"accounts": [{"id": "acc_1"}]}))
    api.on("PATCH", "/api/v1/accounts/acc_1", Reply(body={"id": "acc_1"}))
    api.on(
        "POST", "/api/v1/accounts/connect", Reply(body={"url": "https://c", "expiresAt": "2030-01-01T00:10:00.000Z"})
    )
    api.on("PUT", "/api/v1/posting-times", Reply(body={"accounts": [], "moved": 1, "kept": 0}))
    api.on(
        "GET",
        "/api/v1/posting-times/open",
        Reply(body={"open": [{"at": "2030-01-02T09:00:00.000Z", "accountIds": []}]}),
    )
    api.on(
        "GET",
        "/api/v1/posting-times/next",
        Reply(body={"next": [{"at": "2030-01-03T09:00:00.000Z", "accountIds": ["acc_1"]}]}),
    )
    api.on("POST", "/api/v1/login-links", Reply(body={"url": "https://l", "expiresAt": "2030-01-01T00:10:00.000Z"}))
    api.on("GET", "/api/v1/posts/pst_1", Reply(body=post()))
    api.on("PATCH", "/api/v1/posts/pst_1", Reply(body=post()))
    api.on("DELETE", "/api/v1/posts/pst_1", Reply(body={"deleted": True, "deletedFrom": [], "stillLive": []}))
    api.on("POST", "/api/v1/posts/pst_1/cancel", Reply(body=post(status="canceled")))
    api.on("POST", "/api/v1/posts/pst_1/retry", Reply(body=post()))
    api.on("POST", "/api/v1/media", Reply(201, {"id": "med_1", "mime": "image/png", "size": 1, "alt": "A cat"}))
    api.on("POST", "/api/v1/uploads", Reply(201, {"id": "upl_1"}))

    networks = social.networks.list()
    assert networks[0].character_limit == 280 and networks[0].max_images == 4
    social.settings.update(timezone="Europe/Paris", late_policy="2h", default_networks=None)
    assert [a.id for a in social.accounts.list()] == ["acc_1"]
    social.accounts.update("acc_1", x_long_posts="on")
    link = social.accounts.connect("linkedin")
    assert link.expires_at == datetime(2030, 1, 1, 0, 10, tzinfo=timezone.utc)
    assert social.posting_times.set(times=[{"time": "09:00", "days": ["mon"]}], accounts=["acc_1"]).moved == 1
    slots = social.posting_times.open(from_=datetime(2030, 1, 1, tzinfo=timezone.utc), to="2030-01-08T00:00:00Z")
    assert len(slots) == 1
    nxt = social.posting_times.next(accounts=["acc_1", "acc_2"], units=3)
    assert nxt[0].account_ids == ["acc_1"]
    social.login_links.create(path="/app/settings")
    social.posts.get("pst_1")
    social.posts.update("pst_1", text="new", scheduled_at=datetime(2030, 2, 1, 10, 0, tzinfo=timezone.utc))
    social.posts.delete("pst_1", from_networks=True)
    assert social.posts.cancel("pst_1").status == "canceled"
    social.posts.retry("pst_1")
    assert social.media.create(url="https://example.com/a.png", alt="A cat").alt == "A cat"
    social.uploads.create(size=10, alt="Clip")

    calls = [f"{s.method} {s.path}" + (f"?{s.raw_query}" if s.raw_query else "") for s in api.seen]
    assert calls == [
        "GET /api/v1/networks",
        "PATCH /api/v1/settings",
        "GET /api/v1/accounts",
        "PATCH /api/v1/accounts/acc_1",
        "POST /api/v1/accounts/connect",
        "PUT /api/v1/posting-times",
        "GET /api/v1/posting-times/open?from=2030-01-01T00%3A00%3A00.000Z&to=2030-01-08T00%3A00%3A00Z",
        "GET /api/v1/posting-times/next?accounts=acc_1%2Cacc_2&units=3",
        "POST /api/v1/login-links",
        "GET /api/v1/posts/pst_1",
        "PATCH /api/v1/posts/pst_1",
        "DELETE /api/v1/posts/pst_1?fromNetworks=true",
        "POST /api/v1/posts/pst_1/cancel",
        "POST /api/v1/posts/pst_1/retry",
        "POST /api/v1/media",
        "POST /api/v1/uploads",
    ]
    bodies = [s.json for s in api.seen]
    assert bodies[1] == {"timezone": "Europe/Paris", "latePolicy": "2h", "defaultNetworks": None}
    assert bodies[3] == {"xLongPosts": "on"}
    assert bodies[4] == {"network": "linkedin"}
    assert bodies[5] == {"times": [{"time": "09:00", "days": ["mon"]}], "accounts": ["acc_1"]}
    assert bodies[8] == {"path": "/app/settings"}
    assert bodies[10] == {"text": "new", "scheduledAt": "2030-02-01T10:00:00.000Z"}
    assert bodies[14] == {"url": "https://example.com/a.png", "alt": "A cat"}
    assert bodies[15] == {"size": 10, "alt": "Clip"}
    assert api.seen[12].body == b""


def test_converts_snake_case_arguments_to_camel_case(api: FakeApi, social: SocialMCP) -> None:
    api.on("POST", "/api/v1/posts", Reply(201, post()))
    tiktok = {
        "privacy": "SELF_ONLY",
        "allow_comment": True,
        "allow_duet": False,
        "allow_stitch": False,
        "own_brand": False,
        "branded_content": False,
        "ai_generated": True,
        "consent": True,
    }
    social.posts.create(
        parts=[{"text": "1/2", "media_ids": ["med_1"]}, {"text": "2/2"}],
        accounts=["acc_tik_tok_1"],
        overrides={"linkedin": [{"text": "One post", "media_ids": ["med_2"]}]},
        tiktok={"acc_tik_tok_1": tiktok},
        idempotency_key="k1",
    )
    assert api.seen[0].json == {
        "parts": [{"text": "1/2", "mediaIds": ["med_1"]}, {"text": "2/2"}],
        "accounts": ["acc_tik_tok_1"],
        "overrides": {"linkedin": [{"text": "One post", "mediaIds": ["med_2"]}]},
        "tiktok": {
            # Account ids keep their underscores; option names become camelCase.
            "acc_tik_tok_1": {
                "privacy": "SELF_ONLY",
                "allowComment": True,
                "allowDuet": False,
                "allowStitch": False,
                "ownBrand": False,
                "brandedContent": False,
                "aiGenerated": True,
                "consent": True,
            }
        },
        "idempotencyKey": "k1",
    }


def test_publishes_an_x_article_with_its_title_and_cover_beside_the_markdown_text(
    api: FakeApi, social: SocialMCP
) -> None:
    text = "# Why\n\nIt was **slow**."
    article = {"title": "How we cut our build time in half", "cover": "med_cover"}
    api.on(
        "POST",
        "/api/v1/posts",
        Reply(201, post(kind="article", parts=[{"text": text, "article": article, "mediaIds": ["med_cover"]}])),
    )
    api.on(
        "PATCH",
        "/api/v1/posts/pst_1",
        Reply(
            body=post(
                kind="article",
                parts=[{"text": "Shorter.", "article": {"title": "A new title"}}],
                targets=[target(parts=[{"text": "Shorter.", "article": {"title": "A new title"}}])],
            )
        ),
    )

    created = social.posts.create(
        article={"title": "How we cut our build time in half", "cover": "med_cover"},
        text=text,
        networks=["x"],
        idempotency_key="k",
    )
    assert api.seen[0].json == {"text": text, "article": article, "networks": ["x"], "idempotencyKey": "k"}
    assert created.kind == "article"
    assert created.parts[0].article == Article(title="How we cut our build time in half", cover="med_cover")
    assert created.parts[0].media_ids == ["med_cover"]

    edited = social.posts.update("pst_1", parts=[{"text": "Shorter.", "article": {"title": "A new title"}}])
    assert api.seen[1].json == {"parts": [{"text": "Shorter.", "article": {"title": "A new title"}}]}
    assert edited.parts[0].article is not None
    assert edited.parts[0].article.title == "A new title" and edited.parts[0].article.cover is None
    on_x = edited.targets[0].parts[0].article
    assert on_x is not None and on_x.title == "A new title"


def test_an_article_without_a_cover_is_sent_without_one_however_it_is_passed(api: FakeApi, social: SocialMCP) -> None:
    api.on("POST", "/api/v1/posts", Reply(201, post()))
    api.on("PATCH", "/api/v1/posts/pst_1", Reply(body=post()))
    no_cover = {"title": "No cover"}

    # The models that come back in responses can be sent again; a cover of None is the same as none.
    social.posts.create(text="Body", article=Article(title="No cover"), idempotency_key="k")
    social.posts.create(text="Body", article={"title": "No cover", "cover": None}, idempotency_key="k")
    social.posts.create(
        parts=[{"text": "Body", "article": Article(title="No cover")}],
        overrides={"x": [Part(text="Body", article=Article(title="No cover"))]},
        idempotency_key="k",
    )
    social.posts.update("pst_1", overrides={"x": [{"text": "Body", "article": {"title": "No cover", "cover": None}}]})

    assert [s.json for s in api.seen] == [
        {"text": "Body", "article": no_cover, "idempotencyKey": "k"},
        {"text": "Body", "article": no_cover, "idempotencyKey": "k"},
        {
            "parts": [{"text": "Body", "article": no_cover}],
            "overrides": {"x": [{"text": "Body", "article": no_cover}]},
            "idempotencyKey": "k",
        },
        {"overrides": {"x": [{"text": "Body", "article": no_cover}]}},
    ]


def test_networks_and_accounts_say_what_takes_articles_and_documents(api: FakeApi, social: SocialMCP) -> None:
    network = {"name": "N", "characterLimit": 280, "threads": True, "maxImages": 4}
    api.on(
        "GET",
        "/api/v1/networks",
        Reply(
            body={
                "networks": [
                    {**network, "id": "x", "documents": False, "articles": True},
                    {**network, "id": "linkedin", "documents": True, "articles": False},
                    {**network, "id": "bluesky"},  # a server from before Articles
                ]
            }
        ),
    )
    account = {"network": "x", "status": "active", "connectedAt": "2030-01-01T00:00:00.000Z"}
    x = {"subscription": "Premium", "longPosts": "auto", "allowsLongPosts": True}
    api.on(
        "GET",
        "/api/v1/accounts",
        Reply(
            body={
                "accounts": [
                    {**account, "id": "acc_1", "x": {**x, "allowsArticles": True}},
                    {**account, "id": "acc_2", "x": x},  # a server from before Articles
                ]
            }
        ),
    )

    networks = social.networks.list()
    assert [(n.id, n.articles, n.documents) for n in networks] == [
        ("x", True, False),
        ("linkedin", False, True),
        ("bluesky", False, False),
    ]
    accounts = social.accounts.list()
    assert [a.x is not None and a.x.allows_articles for a in accounts] == [True, False]


def test_turns_responses_into_snake_case_models_and_keeps_unknown_fields(api: FakeApi, social: SocialMCP) -> None:
    api.on(
        "GET",
        "/api/v1/posts/pst_1",
        Reply(body=post(kind="thread", targets=[target(newThing={"a": 1})], futureField="kept", status="queued_later")),
    )
    p = social.posts.get("pst_1")
    assert isinstance(p, Post)
    assert p.scheduled_at == datetime(2030, 1, 1, 9, 0, tzinfo=timezone.utc)
    assert p.created_via == "api"
    assert p.status == "queued_later"  # a status added to the API later doesn't break parsing
    t = p.targets[0]
    assert (t.account_id, t.parts_published, t.parts[0].media_ids) == ("acc_1", 1, ["med_1"])
    assert t.published_at == datetime(2030, 1, 1, 9, 0, 2, tzinfo=timezone.utc)
    assert p.model_extra == {"futureField": "kept"}
    assert t.model_extra == {"newThing": {"a": 1}}
    assert p.to_dict()["futureField"] == "kept"
    assert p.to_dict()["scheduledAt"].startswith("2030-01-01T09:00:00")


def test_creates_a_post_with_a_generated_idempotency_key_and_iso_dates(api: FakeApi, social: SocialMCP) -> None:
    api.on("POST", "/api/v1/posts", Reply(201, post(alsoCreated=[post(id="pst_2")])))
    created = social.posts.create(
        text="Shipped", networks=["x"], scheduled_at=datetime(2030, 1, 1, 10, 0, tzinfo=timezone(timedelta(hours=1)))
    )
    assert isinstance(created, CreatedPost)
    assert created.also_created is not None and created.also_created[0].id == "pst_2"
    body = api.seen[0].json
    assert {k: body[k] for k in ("text", "networks", "scheduledAt")} == {
        "text": "Shipped",
        "networks": ["x"],
        "scheduledAt": "2030-01-01T09:00:00.000Z",
    }
    assert re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[0-9a-f]{4}-[0-9a-f]{12}", body["idempotencyKey"])


def test_naive_datetimes_are_utc(api: FakeApi, social: SocialMCP) -> None:
    api.on("POST", "/api/v1/posts", Reply(201, post()))
    social.posts.create(text="Hi", scheduled_at=datetime(2030, 1, 1, 9, 30, 15, 123456))
    assert api.seen[0].json["scheduledAt"] == "2030-01-01T09:30:15.123Z"


def test_camel_case_keys_in_parts_and_tiktok_options_are_sent_unchanged(api: FakeApi, social: SocialMCP) -> None:
    # "camelCase works too" (types.py). Before pydantic 2.8, its to_camel turned mediaIds into mediaids.
    api.on("POST", "/api/v1/posts", Reply(201, post()))
    tiktok = {"privacy": "SELF_ONLY", "allowComment": True, "aiGenerated": False, "consent": True}
    social.posts.create(
        parts=[{"text": "1/1", "mediaIds": ["med_1"]}],
        overrides={"linkedin": [{"text": "One post", "mediaIds": ["med_2"]}]},
        tiktok={"acc_1": tiktok},
        idempotency_key="k1",
    )
    body = api.seen[0].json
    assert body["parts"] == [{"text": "1/1", "mediaIds": ["med_1"]}]
    assert body["overrides"] == {"linkedin": [{"text": "One post", "mediaIds": ["med_2"]}]}
    assert body["tiktok"] == {"acc_1": tiktok}


def test_an_empty_accounts_list_for_posting_slots_is_sent_not_widened_to_every_account(
    api: FakeApi, social: SocialMCP
) -> None:
    api.on("PUT", "/api/v1/posting-times", Reply(422, {"error": {"code": "invalid_request", "message": "Too few"}}))
    with pytest.raises(UnprocessableEntityError):
        social.posting_times.set(times=[], accounts=[])
    assert api.seen[0].json == {"times": [], "accounts": []}


@pytest.mark.parametrize("field", ["networks", "accounts"])
def test_an_empty_networks_or_accounts_list_is_sent_not_widened_to_the_defaults(
    api: FakeApi, social: SocialMCP, field: str
) -> None:
    api.on("POST", "/api/v1/posts", Reply(422, {"error": {"code": "invalid_request", "message": "Too few"}}))
    with pytest.raises(UnprocessableEntityError):
        social.posts.create(text="Hi", idempotency_key="k", **{field: ()})  # type: ignore[arg-type]
    assert api.seen[0].json == {"text": "Hi", field: [], "idempotencyKey": "k"}


def test_keeps_a_given_idempotency_key_and_passes_posting_time_next(api: FakeApi, social: SocialMCP) -> None:
    api.on("POST", "/api/v1/posts", Reply(201, post()))
    social.posts.create(text="Hi", posting_time="next", idempotency_key="mine")
    assert api.seen[0].json == {"text": "Hi", "postingTime": "next", "idempotencyKey": "mine"}


def test_lists_one_page_and_list_all_follows_next_cursor(api: FakeApi, social: SocialMCP) -> None:
    def pages(s: Seen) -> Reply:
        if "cursor" not in s.query:
            return Reply(body={"posts": [post(id="a"), post(id="b")], "nextCursor": "c2"})
        return Reply(body={"posts": [post(id="c")], "nextCursor": None})

    api.on("GET", "/api/v1/posts", pages)
    page = social.posts.list(status="scheduled", limit=50)
    assert [p.id for p in page.posts] == ["a", "b"] and page.next_cursor == "c2"
    api.seen.clear()

    ids = [p.id for p in social.posts.list_all(status=["failed", "missed"], limit=2)]
    assert ids == ["a", "b", "c"]
    assert [s.raw_query for s in api.seen] == [
        "status=failed%2Cmissed&limit=2",
        "status=failed%2Cmissed&limit=2&cursor=c2",
    ]


# ─── Errors ──────────────────────────────────────────────────────────────────────────────────────


def test_turns_error_bodies_into_typed_errors(api: FakeApi, social: SocialMCP) -> None:
    api.on(
        "POST",
        "/api/v1/posts",
        Reply(
            422,
            {
                "error": {
                    "code": "too_long",
                    "message": "Too long for X (312/280).",
                    "details": {"network": "x", "length": 312},
                }
            },
            {"X-Request-Id": "req_1"},
        ),
    )
    with pytest.raises(UnprocessableEntityError) as info:
        social.posts.create(text="x" * 312)
    err = info.value
    assert isinstance(err, APIError)
    assert (err.status, err.code, err.message, err.details) == (
        422,
        "too_long",
        "Too long for X (312/280).",
        {"network": "x", "length": 312},
    )
    assert str(err) == "Too long for X (312/280)."
    assert err.headers["x-request-id"] == "req_1"
    assert len(api.seen) == 1


def test_maps_statuses_to_classes_and_copes_with_a_body_that_is_not_json(api: FakeApi, social: SocialMCP) -> None:
    api.on("GET", "/api/v1/me", Reply(401, {"error": {"code": "invalid_api_key", "message": "Bad key"}}))
    api.on("GET", "/api/v1/posts/nope", Reply(404, raw=b"Not here", content_type="text/plain"))
    api.on("GET", "/api/v1/posts/teapot", Reply(418, {"error": {"code": "teapot", "message": "Short and stout"}}))
    with pytest.raises(AuthenticationError):
        social.me()
    with pytest.raises(NotFoundError) as info:
        social.posts.get("nope")
    assert (info.value.code, info.value.message) == ("unknown", "Not here")
    with pytest.raises(APIError) as other:
        social.posts.get("teapot")
    assert type(other.value) is APIError and other.value.code == "teapot"


@pytest.mark.parametrize("raw", [b"<html>Welcome to the proxy</html>", b"\xff\xfe not utf-8"])
def test_a_success_whose_body_is_not_json_raises_a_socialmcp_error(api: FakeApi, social: SocialMCP, raw: bytes) -> None:
    api.on("GET", "/api/v1/settings", Reply(200, raw=raw, content_type="text/html"))
    with pytest.raises(SocialMCPError, match=r"answered 200 with something that isn't JSON") as info:
        social.settings.get()
    assert not isinstance(info.value, APIError)
    assert "proxy" in str(info.value) or "not utf-8" in str(info.value)
    assert len(api.seen) == 1


@pytest.mark.parametrize(
    "call",
    [
        lambda s: s.posts.create(text="Hi", accounts="acc_1"),
        lambda s: s.posts.create(text="Hi", networks="x"),
        lambda s: s.posting_times.set(times=[], accounts="acc_1"),
        lambda s: s.posting_times.next(accounts="acc_1"),
        lambda s: s.settings.update(default_networks="x"),
    ],
    ids=["posts.create accounts", "posts.create networks", "posting_times.set", "posting_times.next", "settings"],
)
def test_a_single_string_where_a_list_is_expected_is_refused_not_split_into_characters(
    api: FakeApi, social: SocialMCP, call: Any
) -> None:
    with pytest.raises(TypeError, match=r"takes a list, e\.g\. \w+=\['(acc_1|x)'\]"):
        call(social)
    assert api.seen == []


# ─── Retries─────────────────────────────────────────────────────────────────────────────────────


def test_retries_503_and_honours_retry_after_sending_the_same_idempotency_key(api: FakeApi, social: SocialMCP) -> None:
    api.on(
        "POST",
        "/api/v1/posts",
        Reply(503, {"error": {"code": "busy", "message": "Busy"}}, {"Retry-After": "0"}),
        times=1,
    )
    api.on("POST", "/api/v1/posts", Reply(201, post()))
    started = time.monotonic()
    social.posts.create(text="Hi")
    assert time.monotonic() - started < 0.4
    assert len(api.seen) == 2
    assert api.seen[0].json["idempotencyKey"] == api.seen[1].json["idempotencyKey"]


def test_honours_retry_after_as_an_http_date(api: FakeApi, social: SocialMCP) -> None:
    past = format_datetime(datetime.now(timezone.utc) - timedelta(seconds=30), usegmt=True)
    api.on(
        "GET",
        "/api/v1/me",
        Reply(502, {"error": {"code": "bad_gateway", "message": "x"}}, {"Retry-After": past}),
        times=1,
    )
    api.on("GET", "/api/v1/me", Reply(body={"user": {"id": "u1"}}))
    started = time.monotonic()
    assert social.me().user.id == "u1"
    assert time.monotonic() - started < 0.4


@pytest.mark.parametrize("value", ["NaN", "inf"])
def test_a_retry_after_that_is_not_a_number_falls_back_to_backoff(api: FakeApi, social: SocialMCP, value: str) -> None:
    api.on(
        "GET", "/api/v1/me", Reply(503, {"error": {"code": "busy", "message": "x"}}, {"Retry-After": value}), times=1
    )
    api.on("GET", "/api/v1/me", Reply(body={"user": {"id": "u1"}}))
    started = time.monotonic()
    assert social.me().user.id == "u1"
    assert time.monotonic() - started < 2  # the first backoff (about 0.5 s), not a crash or 60 s
    assert len(api.seen) == 2


def test_gives_up_after_max_retries_with_the_last_error(api: FakeApi, social: SocialMCP) -> None:
    api.on("GET", "/api/v1/me", Reply(500, {"error": {"code": "internal", "message": "Oops"}}, {"Retry-After": "0"}))
    with pytest.raises(InternalServerError):
        social.me()
    assert len(api.seen) == 3


@pytest.mark.parametrize(("status", "error"), [(429, RateLimitError), (422, UnprocessableEntityError)])
def test_never_retries_posting_limits_or_invalid_requests(
    api: FakeApi, social: SocialMCP, status: int, error: type[APIError]
) -> None:
    api.on("POST", "/api/v1/posts", Reply(status, {"error": {"code": "daily_limit", "message": "Limit"}}))
    with pytest.raises(error):
        social.posts.create(text="Hi")
    assert len(api.seen) == 1


def test_retries_a_dropped_connection_then_reports_it(api: FakeApi, social: SocialMCP) -> None:
    api.on("GET", "/api/v1/me", lambda _s: DROP)
    with pytest.raises(APIConnectionError) as info:
        social.me(max_retries=1)
    assert not isinstance(info.value, APITimeoutError)
    assert len(api.seen) == 2


def test_times_out(api: FakeApi, social: SocialMCP) -> None:
    api.on("GET", "/api/v1/me", HANG)
    with pytest.raises(APITimeoutError):
        social.me(timeout=0.1, max_retries=0)


# ─── media.upload ────────────────────────────────────────────────────────────────────────────────


def test_sends_an_image_as_multipart_with_alt_text(api: FakeApi, social: SocialMCP, tmp_path: Path) -> None:
    api.on("POST", "/api/v1/media", Reply(201, {"id": "med_img", "mime": "image/png", "size": 4, "alt": "Logo"}))
    file = tmp_path / "logo.png"
    file.write_bytes(b"\x89PNG")
    media = social.media.upload(file, alt="Logo")
    assert media.id == "med_img"
    s = api.seen[0]
    assert s.headers["content-type"].startswith("multipart/form-data; boundary=")
    assert s.headers["authorization"] == "Bearer smcp_test"
    text = s.body.decode("latin1")
    assert 'name="file"; filename="logo.png"' in text
    assert "Content-Type: image/png" in text
    assert 'name="alt"' in text and "Logo" in text
    assert "\x89PNG" in text


def test_sends_a_video_in_parts_to_the_upload_link_without_the_api_key(api: FakeApi, social: SocialMCP) -> None:
    size = 25
    api.on(
        "POST",
        "/api/v1/uploads",
        Reply(
            201,
            {
                "id": "upl_1",
                "mediaId": "med_vid",
                "size": size,
                "partSize": 10,
                "parts": 3,
                "uploadUrl": f"{api.origin}/u/upl_1",
                "expiresAt": "2030-01-02T00:00:00.000Z",
            },
        ),
    )
    failed_once: list[bool] = []

    def part(s: Seen) -> Reply:
        if s.path.endswith("/2") and not failed_once:
            failed_once.append(True)
            return Reply(503, {"error": {"code": "busy", "message": "Busy"}}, {"Retry-After": "0"})
        return Reply(body={"ok": True})

    api.on("PUT", re.compile(r"^/u/upl_1/parts/\d$"), part)
    api.on(
        "POST",
        "/u/upl_1/complete",
        Reply(body={"id": "med_vid", "mime": "video/mp4", "size": size, "alt": "Demo", "durationSeconds": 3.5}),
    )

    data = bytes(range(size))
    media = social.media.upload(data, filename="demo.mp4", alt="Demo")
    assert (media.id, media.duration_seconds) == ("med_vid", 3.5)

    assert api.seen[0].json == {"size": size, "alt": "Demo"}
    parts = [s for s in api.seen if s.method == "PUT"]
    assert [p.path for p in parts] == ["/u/upl_1/parts/1", "/u/upl_1/parts/2", "/u/upl_1/parts/2", "/u/upl_1/parts/3"]
    for p in parts:
        assert "authorization" not in p.headers
        assert "x-socialmcp-client" not in p.headers
        assert p.headers["content-type"] == "application/octet-stream"
    assert [p.body for p in parts] == [data[0:10], data[10:20], data[10:20], data[20:25]]
    complete = api.seen[-1]
    assert complete.path == "/u/upl_1/complete"
    assert "authorization" not in complete.headers


def test_streams_a_video_from_disk_with_a_content_length(api: FakeApi, social: SocialMCP, tmp_path: Path) -> None:
    size = 300_000  # several read chunks per part
    part_size = 128 * 1024
    data = bytes(i % 251 for i in range(size))
    file = tmp_path / "clip.mov"
    file.write_bytes(data)
    api.on(
        "POST",
        "/api/v1/uploads",
        Reply(
            201,
            {
                "id": "upl_3",
                "mediaId": "med_mov",
                "size": size,
                "partSize": part_size,
                "parts": 3,
                "uploadUrl": f"{api.origin}/u/upl_3",
                "expiresAt": "z",
            },
        ),
    )
    api.on("PUT", re.compile(r"^/u/upl_3/parts/\d$"), Reply(body={}))
    api.on(
        "POST", "/u/upl_3/complete", Reply(body={"id": "med_mov", "mime": "video/quicktime", "size": size, "alt": None})
    )

    with open(file, "rb") as handle:
        assert social.media.upload(handle).id == "med_mov"
    parts = [s for s in api.seen if s.method == "PUT"]
    assert b"".join(p.body for p in parts) == data
    assert [p.headers["content-length"] for p in parts] == [str(part_size), str(part_size), str(size - 2 * part_size)]
    assert all("transfer-encoding" not in p.headers for p in parts)


def test_sends_an_image_over_5_mb_through_the_upload_link(api: FakeApi, social: SocialMCP, tmp_path: Path) -> None:
    def start(s: Seen) -> Reply:
        return Reply(
            201,
            {
                "id": "upl_2",
                "mediaId": "med_big",
                "size": s.json["size"],
                "partSize": 8 * 1024 * 1024,
                "parts": 1,
                "uploadUrl": f"{api.origin}/u/upl_2",
                "expiresAt": "z",
            },
        )

    api.on("POST", "/api/v1/uploads", start)
    api.on("PUT", "/u/upl_2/parts/1", Reply(body={}))
    api.on("POST", "/u/upl_2/complete", Reply(body={"id": "med_big", "mime": "image/png", "size": 1, "alt": None}))
    big = tmp_path / "big.png"
    big.write_bytes(b"\0" * (5 * 1024 * 1024 + 1))
    assert social.media.upload(str(big)).id == "med_big"
    assert len(next(s for s in api.seen if s.method == "PUT").body) == 5 * 1024 * 1024 + 1


# ─── Rules added after the first review ──────────────────────────────────────────────────────────


def test_the_api_key_and_upload_links_never_show(api: FakeApi, social: SocialMCP) -> None:
    link = {**upload_link(api.origin, 10, 10, 1), "uploadUrl": f"{api.origin}/u/upl_9.s3cr3t-signature"}
    api.on("POST", "/api/v1/uploads", Reply(201, link))
    upload = social.uploads.create(size=10)
    assert upload.upload_url == link["uploadUrl"]
    for shown in (repr(upload), str(upload)):
        assert "s3cr3t" not in shown
    for thing in (social, social.with_options(timeout=1), social.posts, social.media):
        assert "smcp_test" not in repr(thing) and "smcp_test" not in str(thing)

    api.on("GET", "/api/v1/me", Reply(401, {"error": {"code": "invalid_key", "message": "Bad key"}}))
    with pytest.raises(AuthenticationError) as info:
        social.me()
    assert "smcp_test" not in str(info.value) and "smcp_test" not in repr(info.value)


def test_the_sdks_own_headers_win_over_default_headers_in_any_case(api: FakeApi) -> None:
    api.on("GET", "/api/v1/me", Reply(body={"user": {"id": "u1"}}))
    defaults = {
        "authorization": "Bearer someone-else",
        "USER-AGENT": "my-app/1",
        "X-SocialMCP-Client": "fake/9",
        "X-Team": "growth",
    }
    with SocialMCP(api_key="k", base_url=api.url, default_headers=defaults) as custom:
        custom.me()
    h = api.seen[0].header_lists
    assert h["authorization"] == ["Bearer k"]
    assert h["user-agent"] == [f"socialmcp-python/{__version__}"]
    assert h["x-socialmcp-client"] == [f"python/{__version__}"]
    assert h["x-team"] == ["growth"]


@pytest.mark.parametrize(
    ("path", "body", "call"),
    [
        ("/api/v1/networks", {}, lambda s: s.networks.list()),
        ("/api/v1/accounts", {"accounts": None}, lambda s: s.accounts.list()),
        ("/api/v1/posting-times/open", {"slots": []}, lambda s: s.posting_times.open(from_="a", to="b")),
        ("/api/v1/posting-times/next", {"next": "soon"}, lambda s: s.posting_times.next(accounts=["acc_1"])),
        ("/api/v1/posts", {"nextCursor": None}, lambda s: s.posts.list()),
        ("/api/v1/posts", {"nextCursor": None}, lambda s: list(s.posts.list_all())),
        ("/api/v1/posts/pst_1", "a string", lambda s: s.posts.get("pst_1")),
        ("/api/v1/posts/pst_1", [1, 2], lambda s: s.posts.get("pst_1")),
    ],
)
def test_an_answer_missing_what_it_must_have_raises_a_socialmcp_error_not_retried(
    api: FakeApi, social: SocialMCP, path: str, body: Any, call: Any
) -> None:
    api.on("GET", path, Reply(body=body))
    with pytest.raises(SocialMCPError) as info:
        call(social)
    assert not isinstance(info.value, APIError)
    assert len(api.seen) == 1


def test_an_empty_success_body_where_a_list_is_needed_raises_a_socialmcp_error(api: FakeApi, social: SocialMCP) -> None:
    api.on("GET", "/api/v1/networks", Reply(200, raw=b""))
    with pytest.raises(SocialMCPError, match="no networks list"):
        social.networks.list()


def test_the_timeout_covers_the_whole_response_body(api: FakeApi, social: SocialMCP) -> None:
    # Each byte arrives well within the timeout, but the whole body takes about 4 s.
    api.on("GET", "/api/v1/me", Reply(body={"user": {"id": "u1"}, "pad": "x" * 60}, drip=0.05))
    started = time.monotonic()
    with pytest.raises(APITimeoutError):
        social.me(timeout=0.5, max_retries=0)
    assert time.monotonic() - started < 1.5


def test_refuses_an_empty_file_before_any_request(api: FakeApi, social: SocialMCP, tmp_path: Path) -> None:
    empty = tmp_path / "empty.mp4"
    empty.write_bytes(b"")
    with pytest.raises(SocialMCPError, match=r"empty\.mp4 is empty"):
        social.media.upload(empty)
    with pytest.raises(SocialMCPError, match="is empty"):
        social.media.upload(b"", filename="logo.png")
    assert api.seen == []


@pytest.mark.parametrize("content_type", ["application/octet-stream", "binary/octet-stream", ""])
def test_a_generic_content_type_falls_back_to_the_extension(api: FakeApi, social: SocialMCP, content_type: str) -> None:
    api.on("POST", "/api/v1/uploads", Reply(201, upload_link(api.origin, 4, 4, 1)))
    api.on("PUT", "/u/upl_9/parts/1", Reply(body={}))
    api.on("POST", "/u/upl_9/complete", Reply(body={"id": "med_vid", "mime": "video/mp4", "size": 4}))
    assert social.media.upload(b"\0\0\0\0", filename="clip.mp4", content_type=content_type).id == "med_vid"
    assert [s.path for s in api.seen] == ["/api/v1/uploads", "/u/upl_9/parts/1", "/u/upl_9/complete"]


def test_an_explicit_video_type_sends_a_file_without_a_video_extension_as_video(
    api: FakeApi, social: SocialMCP
) -> None:
    api.on("POST", "/api/v1/uploads", Reply(201, upload_link(api.origin, 4, 4, 1)))
    api.on("PUT", "/u/upl_9/parts/1", Reply(body={}))
    api.on("POST", "/u/upl_9/complete", Reply(body={"id": "med_vid", "mime": "video/mp4", "size": 4}))
    assert social.media.upload(b"\0\0\0\0", filename="recording.bin", content_type="video/mp4").id == "med_vid"
    assert api.seen[0].path == "/api/v1/uploads"


@pytest.mark.parametrize(
    ("size", "part_size", "parts"),
    [(25, 10, 2), (25, 10, 4), (24, 10, 3), (25, 0, 3)],
    ids=["too-few-parts", "too-many-parts", "other-size", "zero-part-size"],
)
def test_refuses_an_upload_link_that_does_not_fit_the_file(
    api: FakeApi, social: SocialMCP, size: int, part_size: int, parts: int
) -> None:
    api.on("POST", "/api/v1/uploads", Reply(201, upload_link(api.origin, size, part_size, parts)))
    with pytest.raises(SocialMCPError, match="doesn't fit this file"):
        social.media.upload(bytes(25), filename="clip.mp4")
    assert [s.path for s in api.seen] == ["/api/v1/uploads"]


def test_video_parts_get_ten_minutes_unless_the_upload_has_its_own_timeout(api: FakeApi) -> None:
    api.on("POST", "/api/v1/uploads", Reply(201, upload_link(api.origin, 4, 4, 1)))

    def slow(_s: Seen) -> Reply:
        time.sleep(0.6)  # longer than the client's timeout
        return Reply(body={})

    api.on("PUT", "/u/upl_9/parts/1", slow)
    api.on("POST", "/u/upl_9/complete", Reply(body={"id": "med_vid", "mime": "video/mp4", "size": 4}))
    with SocialMCP(api_key="k", base_url=api.url, timeout=0.3, max_retries=0) as quick:
        assert quick.media.upload(b"\0\0\0\0", filename="clip.mp4").id == "med_vid"
        with pytest.raises(APITimeoutError):
            quick.media.upload(b"\0\0\0\0", filename="clip.mp4", timeout=0.3)


def test_list_all_stops_on_an_empty_next_cursor(api: FakeApi, social: SocialMCP) -> None:
    api.on("GET", "/api/v1/posts", Reply(body={"posts": [post(id="a")], "nextCursor": ""}))
    assert [p.id for p in social.posts.list_all()] == ["a"]
    assert len(api.seen) == 1


def test_lists_posts_changed_since_a_time_and_pages_through_them(api: FakeApi, social: SocialMCP) -> None:
    def pages(s: Seen) -> Reply:
        if "cursor" not in s.query:
            return Reply(body={"posts": [post(id="a", updatedAt="2030-01-01T10:00:00.000Z")], "nextCursor": "c2"})
        return Reply(body={"posts": [post(id="b", status="failed")], "nextCursor": None})

    api.on("GET", "/api/v1/posts", pages)
    since = datetime(2030, 1, 1, 9, 30, tzinfo=timezone.utc)
    page = social.posts.list(updated_since=since, limit=1)
    assert page.posts[0].updated_at == datetime(2030, 1, 1, 10, 0, tzinfo=timezone.utc)
    api.seen.clear()

    ids = [p.id for p in social.posts.list_all(updated_since=since, status=["published", "failed"])]
    assert ids == ["a", "b"]
    assert [s.query for s in api.seen] == [
        {"updatedSince": "2030-01-01T09:30:00.000Z", "status": "published,failed"},
        {"updatedSince": "2030-01-01T09:30:00.000Z", "status": "published,failed", "cursor": "c2"},
    ]
