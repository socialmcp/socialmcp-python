# SocialMCP Python SDK

[![PyPI](https://img.shields.io/pypi/v/socialmcp.svg)](https://pypi.org/project/socialmcp/)
[![CI](https://github.com/socialmcp/socialmcp-python/actions/workflows/ci.yml/badge.svg)](https://github.com/socialmcp/socialmcp-python/actions/workflows/ci.yml)

Post and schedule to X (Twitter), LinkedIn and more from your code. Write the post once; [SocialMCP](https://getsocialmcp.com) checks it fits every network, threads it where it can, and puts it on your calendar, where you can see and edit it before it goes out.

- Sync and async clients, fully typed (editor autocomplete on every argument and response)
- Python 3.9+, built on `httpx` and `pydantic`
- Safe retries: a post is never sent twice
- Large videos upload straight from disk

## Install

```bash
pip install socialmcp
```

## Get an API key

Sign up at [getsocialmcp.com](https://getsocialmcp.com) (start free, no card needed), connect your accounts, then create a key under [Settings → Developers](https://getsocialmcp.com/app/settings?section=developers).

```bash
export SOCIALMCP_API_KEY=smcp_...
```

## Post now

```python
from socialmcp import SocialMCP

social = SocialMCP()  # reads SOCIALMCP_API_KEY

post = social.posts.create(
    text="Shipped dark mode today 🌙",
    networks=["x", "linkedin"],
)

for target in post.targets:
    print(f"{target.network}: {target.status}")
```

### Async

Every method is the same on `AsyncSocialMCP`, with `await`:

```python
import asyncio
from socialmcp import AsyncSocialMCP


async def main() -> None:
    async with AsyncSocialMCP() as social:
        post = await social.posts.create(text="Shipped dark mode today 🌙")
        print(post.id)


asyncio.run(main())
```

## Examples

### A thread

On X, Bluesky and Threads each part is its own post in a chain. On LinkedIn the parts are joined into one post (you can change that in Settings).

```python
social.posts.create(
    parts=[
        {"text": "We rebuilt our editor from scratch. Here is what we learned 🧵"},
        {"text": "1. Start with the undo stack, not the toolbar."},
        {"text": "2. Measure typing latency on the slowest laptop you can find."},
    ],
)
```

### Schedule it

```python
from datetime import datetime, timezone

social.posts.create(
    text="Our Black Friday sale starts now",
    scheduled_at=datetime(2026, 11, 27, 9, 0, tzinfo=timezone.utc),
)
```

`scheduled_at` takes a `datetime` (naive ones are read as UTC) or an ISO 8601 string.

### Put it in your next posting slot

Set the times you like to post once, and new posts fill the next free slot, like a queue.

```python
social.posting_times.set(
    times=[{"time": "09:00", "days": ["mon", "tue", "wed", "thu", "fri"]}],
)

post = social.posts.create(text="Tip of the day: …", posting_time="next")
print(post.scheduled_at)
```

### Images and videos

```python
image = social.media.upload("screenshot.png", alt="The new dashboard in dark mode")
video = social.media.upload("demo.mp4", alt="A 30-second tour")  # up to 1 GB

social.posts.create(
    parts=[{"text": "Dark mode is here", "media_ids": [image.id]}],
)

# Or from a link (Dropbox and Google Drive share links work too):
from_link = social.media.create(url="https://example.com/launch.mp4")
```

`media.upload` takes a path, `bytes`, or a file opened in binary mode (`open("demo.mp4", "rb")`). Videos are sent in parts read from disk as they go, so a 1 GB file never sits in memory.

### An X Article

A long-form post with a title, written in Markdown: headings, bold, lists, quotes, code blocks, tables and images. Articles go to X only, on accounts with X Premium.

```python
cover = social.media.upload("cover.png")

social.posts.create(
    article={"title": "How we cut our build time in half", "cover": cover.id},  # cover is optional
    text="## The problem\n\nOur CI took **22 minutes**.\n\n- Cache the dependencies\n- Split the test suite",
    networks=["x"],
)
```

To put an uploaded image in the body, give it a line of its own: `f'![What it shows]({image.id} "Caption")'`. `accounts.list()` says which X accounts can publish Articles (`account.x.allows_articles`).

### A different version for each network

```python
social.posts.create(
    text="v2.0 is out: faster sync, offline mode and a new API.",
    overrides={
        "linkedin": [{"text": "Today we released v2.0. Three things our customers asked for most: …"}],
    },
)
```

### List posts

```python
# One page
page = social.posts.list(status="scheduled", limit=50)
print(page.posts, page.next_cursor)

# Every page, fetched as you go
for post in social.posts.list_all(status=["failed", "missed"]):
    social.posts.retry(post.id)

# Async
async for post in async_social.posts.list_all(from_="2026-12-01T00:00:00Z", to="2026-12-31T00:00:00Z"):
    print(post.scheduled_at, post.parts[0].text)

# Catch every post that published or failed since you last checked: the least recently changed come first,
# so keep the updated_at of the last one and pass it next time.
last_checked = datetime.now(timezone.utc) - timedelta(hours=1)
for post in social.posts.list_all(updated_since=last_checked, status=["published", "partial", "failed"]):
    print(post.status, post.id, [t.url for t in post.targets])
    last_checked = post.updated_at
```

`from_` has an underscore because `from` is a Python keyword.

### Edit, cancel, delete

```python
social.posts.update(post.id, text="Fixed a typo", scheduled_at="2026-12-01T10:00:00Z")
social.posts.cancel(post.id)
social.posts.delete(post.id, from_networks=True)  # also removes it from X, LinkedIn…
```

### Accounts, networks and settings

```python
accounts = social.accounts.list()
networks = social.networks.list()  # character limits, threads, images per post
me = social.me()  # you, your plan and what you've used this month
social.settings.update(timezone="Europe/Berlin")

# A link that opens the dashboard to connect another account
link = social.accounts.connect("linkedin")
print(link.url)
```

### Responses

Responses are [pydantic](https://docs.pydantic.dev) models with snake_case attributes (`post.scheduled_at`, `target.parts_published`). Dates are `datetime`s. Fields the API adds later are kept: read them from `model.model_extra`, or get everything with `model.to_dict()` (camelCase, as the API sends it) or `model.model_dump()`.

## Errors

Every error is a `SocialMCPError`. When the API says no, you get an `APIError` with a stable `code` to branch on:

```python
from socialmcp import APIError, RateLimitError

try:
    social.posts.create(text=long_text, networks=["x"])
except RateLimitError:
    ...  # A posting limit: the daily limit, or another post on that account too close in time
except APIError as err:
    if err.code == "too_long":
        print(err.message, err.details)  # "Too long for X (312/280)." {'network': 'x', …}
    else:
        raise
```

| Status | Class |
|---|---|
| 400 | `BadRequestError` |
| 401 | `AuthenticationError` |
| 403 | `PermissionDeniedError` |
| 404 | `NotFoundError` |
| 409 | `ConflictError` |
| 410 | `GoneError` |
| 413 | `PayloadTooLargeError` |
| 415 | `UnsupportedMediaTypeError` |
| 422 | `UnprocessableEntityError` |
| 429 | `RateLimitError` |
| 5xx | `InternalServerError` |
| no answer | `APIConnectionError`, `APITimeoutError` |

Each `APIError` has `status`, `code`, `message`, `details` and the response `headers`.

## Retries

Network errors, timeouts and server errors (408, 500, 502, 503, 504) are retried twice with backoff, honouring `Retry-After`. `posts.create` sends an idempotency key, so a retry never posts twice; pass your own `idempotency_key` to make your own retries safe too. Posting limits (429) are not retried.

## Configuration

```python
social = SocialMCP(
    api_key="smcp_...",  # default: SOCIALMCP_API_KEY
    base_url="https://getsocialmcp.com/api/v1",  # default: SOCIALMCP_BASE_URL, then this
    timeout=60.0,  # seconds
    max_retries=2,
)

# Per request
social.posts.list(timeout=5, max_retries=0)

# Or a copy with other defaults (shares the connection pool)
quick = social.with_options(timeout=5, max_retries=0)
```

Pass `http_client=httpx.Client(...)` (or `httpx.AsyncClient(...)`) to use a proxy or your own transport. Use the client as a context manager, or call `close()`, to close its connections.

## Common questions

**Do I need my own X or LinkedIn developer app?**
No. You connect your accounts in [SocialMCP](https://getsocialmcp.com) once, with each network's normal sign-in, and the SDK posts to all of them with one SocialMCP API key. No developer accounts, app reviews or tokens to refresh.

**Which networks can I post to?**
X (Twitter), LinkedIn and Bluesky today, with more on the way. The API's networks list gives each one's character limit, thread support and images per post.

**What if a post is too long for one network?**
SocialMCP checks every part against each network's limits before it accepts the post, and the error says which network and part, and by how much. A post written in parts goes out as a thread where the network has threads, and as one post where it doesn't.

**Can I see or change a post before it goes out?**
Yes. Scheduled posts appear on your SocialMCP calendar, where you can edit, reschedule or cancel them, and the SDK can do the same from your code.

**Is it free?**
You can start free, no card needed. Paid plans are on the [pricing page](https://getsocialmcp.com/pricing).

**Can an AI agent post for me instead?**
Yes. Claude, ChatGPT, Cursor and other agents connect to the same account through the [SocialMCP MCP server](https://getsocialmcp.com/docs/mcp), so posts from your agent and from your code land on one calendar.

## Also available

[Node.js](https://github.com/socialmcp/socialmcp-node) · [Go](https://github.com/socialmcp/socialmcp-go) · [PHP](https://github.com/socialmcp/socialmcp-php) · [Ruby](https://github.com/socialmcp/socialmcp-ruby) · [Java](https://github.com/socialmcp/socialmcp-java) · [.NET](https://github.com/socialmcp/socialmcp-dotnet) · [Rust](https://github.com/socialmcp/socialmcp-rust) · [CLI](https://github.com/socialmcp/socialmcp-cli) · [n8n](https://github.com/socialmcp/n8n-nodes-socialmcp) · [Make](https://github.com/socialmcp/socialmcp-make) · [MCP server for AI agents](https://getsocialmcp.com/docs/mcp)

## Links

- [SocialMCP website](https://getsocialmcp.com)
- [API reference](https://getsocialmcp.com/docs/api)
- [Changelog](https://github.com/socialmcp/socialmcp-python/blob/main/CHANGELOG.md)

## License

MIT
