from __future__ import annotations

import uuid
from functools import partial
from typing import (
    TYPE_CHECKING,
    Any,
    AsyncIterator,
    Dict,
    Iterable,
    Iterator,
    List,
    Mapping,
    Optional,
    Sequence,
    Union,
)
from urllib.parse import quote

from typing_extensions import Literal

from ._exceptions import SocialMCPError
from ._files import IMAGE_LIMIT, PART_TIMEOUT, FileInput, Source
from ._utils import (
    NOT_GIVEN,
    ArticleInput,
    DateInput,
    NotGiven,
    PartInput,
    PostingTimeInput,
    TikTokInput,
    article_body,
    camel_keys,
    compact,
    iso,
    list_of,
    overrides_body,
    parse,
    parse_list,
    parts_body,
    tiktok_body,
)
from .types import (
    Account,
    ApprovalMode,
    CreatedPost,
    DeletedPost,
    LatePolicy,
    Link,
    LinkedInThreads,
    Media,
    Network,
    NetworkInfo,
    OpenPostingTime,
    Post,
    PostPage,
    PostStatus,
    SetPostingTimesResult,
    Settings,
    Upload,
    XLongPosts,
)

if TYPE_CHECKING:
    from ._client import AsyncSocialMCP, SocialMCP

Overrides = Mapping[str, Iterable[PartInput]]
"""A network's own version of the post, e.g. ``{"linkedin": [{"text": "..."}]}``. LinkedIn takes a single part."""


def _id(value: str) -> str:
    return quote(value, safe="")


def _settings_body(
    timezone: Optional[str],
    locale: Optional[str],
    late_policy: Optional[str],
    linkedin_threads: Optional[str],
    default_networks: Union[Sequence[str], NotGiven, None],
    approval_mode: Optional[str],
) -> Dict[str, Any]:
    body = compact(
        {
            "timezone": timezone,
            "locale": locale,
            "latePolicy": late_policy,
            "linkedinThreads": linkedin_threads,
            "approvalMode": approval_mode,
        }
    )
    if not isinstance(default_networks, NotGiven):
        body["defaultNetworks"] = _list_or_none("default_networks", default_networks)
    return body


def _post_body(
    text: Optional[str],
    parts: Optional[Iterable[PartInput]],
    scheduled_at: Optional[DateInput],
    posting_time: Optional[Union[Literal["next"], DateInput]],
    overrides: Optional[Overrides],
    tiktok: Optional[Mapping[str, TikTokInput]],
) -> Dict[str, Any]:
    return compact(
        {
            "text": text,
            "parts": parts_body(parts) if parts is not None else None,
            "scheduledAt": iso(scheduled_at),
            "postingTime": iso(posting_time),
            "overrides": overrides_body(overrides) if overrides is not None else None,
            "tiktok": tiktok_body(tiktok) if tiktok is not None else None,
        }
    )


def _list_query(
    from_: Optional[DateInput],
    to: Optional[DateInput],
    updated_since: Optional[DateInput],
    status: Optional[Union[PostStatus, str, Sequence[Union[PostStatus, str]]]],
    limit: Optional[int],
    cursor: Optional[str],
) -> Dict[str, Optional[Union[str, int]]]:
    return {
        "from": iso(from_),
        "to": iso(to),
        "updatedSince": iso(updated_since),
        "status": status if status is None or isinstance(status, str) else ",".join(status),
        "limit": limit,
        "cursor": cursor,
    }


def _page(data: Any) -> PostPage:
    list_of(data, "posts")
    return parse(PostPage, data)


def _upload_timeout(client_timeout: float, timeout: Optional[float]) -> float:
    # Sending a part takes as long as the connection needs: unless a timeout was passed for this upload, each
    # part (and complete, which puts the video together) gets 10 minutes, or the client's timeout if longer.
    return timeout if timeout is not None else max(client_timeout, PART_TIMEOUT)


def _check_upload(up: Upload, size: int) -> None:
    """The upload link must be for this file: its parts must cover it exactly, or the video would be cut or padded."""
    if not (up.size == size and up.part_size > 0 and up.parts == -(-size // up.part_size)):
        raise SocialMCPError(
            f"The upload link doesn't fit this file ({size} bytes): it is for {up.size} bytes in {up.parts} parts "
            f"of {up.part_size}. Nothing was sent."
        )


def _list(name: str, values: Sequence[str]) -> List[str]:
    # A str is a Sequence[str] too: list("acc_1") would send ["a", "c", "c", "_", "1"].
    if isinstance(values, (str, bytes)):
        raise TypeError(f"{name} takes a list, e.g. {name}=[{values!r}], not a single string")
    return list(values)


def _list_or_none(name: str, values: Optional[Sequence[str]]) -> Optional[List[str]]:
    return None if values is None else _list(name, values)


def _times_body(times: Iterable[PostingTimeInput], accounts: Optional[Sequence[str]]) -> Dict[str, Any]:
    # An empty accounts list is sent as is (the API rejects it), never dropped: dropping it would mean every account.
    return compact({"times": [camel_keys(t) for t in times], "accounts": _list_or_none("accounts", accounts)})


def _delete_query(from_networks: Optional[bool]) -> Dict[str, Optional[Union[str, int]]]:
    return {"fromNetworks": None if from_networks is None else str(from_networks).lower()}


def _image_form(src: Source, alt: Optional[str]) -> Dict[str, Any]:
    form: Dict[str, Any] = {"files": {"file": (src.name, src.read(0, src.size), src.type or None)}}
    form["data"] = {"alt": alt} if alt is not None else None
    return form


# ─── Sync ────────────────────────────────────────────────────────────────────────────────────────


class _SyncResource:
    def __init__(self, client: SocialMCP) -> None:
        self._client = client


class Networks(_SyncResource):
    def list(self, *, timeout: Optional[float] = None, max_retries: Optional[int] = None) -> List[NetworkInfo]:
        """Networks you can post to, with their character and image limits."""
        r = self._client._request("GET", "/networks", timeout=timeout, max_retries=max_retries)
        return parse_list(NetworkInfo, r, "networks")


class SettingsResource(_SyncResource):
    def get(self, *, timeout: Optional[float] = None, max_retries: Optional[int] = None) -> Settings:
        """Your posting settings."""
        return parse(Settings, self._client._request("GET", "/settings", timeout=timeout, max_retries=max_retries))

    def update(
        self,
        *,
        timezone: Optional[str] = None,
        locale: Optional[str] = None,
        late_policy: Optional[LatePolicy] = None,
        linkedin_threads: Optional[LinkedInThreads] = None,
        default_networks: Union[Sequence[Network], NotGiven, None] = NOT_GIVEN,
        approval_mode: Optional[ApprovalMode] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
    ) -> Settings:
        """Change posting settings. Only what you pass changes. ``default_networks=None``: every connected account."""
        body = _settings_body(timezone, locale, late_policy, linkedin_threads, default_networks, approval_mode)
        r = self._client._request("PATCH", "/settings", body=body, timeout=timeout, max_retries=max_retries)
        return parse(Settings, r)


class Accounts(_SyncResource):
    def list(self, *, timeout: Optional[float] = None, max_retries: Optional[int] = None) -> List[Account]:
        """Your connected social accounts."""
        r = self._client._request("GET", "/accounts", timeout=timeout, max_retries=max_retries)
        return parse_list(Account, r, "accounts")

    def update(
        self,
        account_id: str,
        *,
        x_long_posts: Optional[XLongPosts] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
    ) -> Account:
        """Change an account's settings. ``x_long_posts``: allow posts over 280 characters on X."""
        body = compact({"xLongPosts": x_long_posts})
        r = self._client._request(
            "PATCH", f"/accounts/{_id(account_id)}", body=body, timeout=timeout, max_retries=max_retries
        )
        return parse(Account, r)

    def connect(self, network: Network, *, timeout: Optional[float] = None, max_retries: Optional[int] = None) -> Link:
        """A single-use link (10 minutes) that opens the dashboard to connect an account on this network."""
        r = self._client._request(
            "POST", "/accounts/connect", body={"network": network}, timeout=timeout, max_retries=max_retries
        )
        return parse(Link, r)


class PostingTimes(_SyncResource):
    def set(
        self,
        *,
        times: Iterable[PostingTimeInput],
        accounts: Optional[Sequence[str]] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
    ) -> SetPostingTimesResult:
        """Set your posting slots on some accounts (every connected account when none are given).

        An empty list turns them off.
        """
        body = _times_body(times, accounts)
        r = self._client._request("PUT", "/posting-times", body=body, timeout=timeout, max_retries=max_retries)
        return parse(SetPostingTimesResult, r)

    def open(
        self,
        *,
        from_: DateInput,
        to: DateInput,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
    ) -> List[OpenPostingTime]:
        """Upcoming posting slots with no post yet, each with the accounts it is open on. Up to about two months."""
        r = self._client._request(
            "GET",
            "/posting-times/open",
            query={"from": iso(from_), "to": iso(to)},
            timeout=timeout,
            max_retries=max_retries,
        )
        return parse_list(OpenPostingTime, r, "open")

    def next(
        self,
        *,
        accounts: Sequence[str],
        units: Optional[int] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
    ) -> List[OpenPostingTime]:
        """The next open slot of each account, as ``posts.create(posting_time="next")`` would use them."""
        r = self._client._request(
            "GET",
            "/posting-times/next",
            query={"accounts": ",".join(_list("accounts", accounts)), "units": units},
            timeout=timeout,
            max_retries=max_retries,
        )
        return parse_list(OpenPostingTime, r, "next")


class LoginLinks(_SyncResource):
    def create(
        self, *, path: Optional[str] = None, timeout: Optional[float] = None, max_retries: Optional[int] = None
    ) -> Link:
        """A single-use link (10 minutes) that opens the dashboard, signed in.

        ``path``: /app, /app?post={id} or /app/settings.
        """
        r = self._client._request(
            "POST", "/login-links", body=compact({"path": path}), timeout=timeout, max_retries=max_retries
        )
        return parse(Link, r)


class Posts(_SyncResource):
    def create(
        self,
        *,
        text: Optional[str] = None,
        article: Optional[ArticleInput] = None,
        parts: Optional[Iterable[PartInput]] = None,
        networks: Optional[Sequence[Network]] = None,
        accounts: Optional[Sequence[str]] = None,
        scheduled_at: Optional[DateInput] = None,
        posting_time: Optional[Union[Literal["next"], DateInput]] = None,
        overrides: Optional[Overrides] = None,
        tiktok: Optional[Mapping[str, TikTokInput]] = None,
        idempotency_key: Optional[str] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
    ) -> CreatedPost:
        """Post now, schedule, or put the post in your next posting slot.

        Length and limits are checked for every network before it's accepted. Safe to retry: an
        idempotency key is generated when you don't pass one, and sent again on every retry.

        Args:
            text: Shorthand for a single-part post.
            article: With text: publish it as an X Article with this title (the text is its body in Markdown),
                e.g. ``{"title": "...", "cover": cover.id}``. The cover is optional.
            parts: One item per post in a thread, e.g. ``[{"text": "1/2"}, {"text": "2/2", "media_ids": [...]}]``.
            networks: Defaults to your default networks (Settings).
            accounts: Specific account ids, instead of networks.
            scheduled_at: When to post. Omit to post now.
            posting_time: ``"next"`` for each account's next open posting slot, or one slot from posting_times.open().
            overrides: A network's own version, e.g. ``{"linkedin": [{"text": "..."}]}``.
            tiktok: TikTok options, by account id.
            idempotency_key: Sending the same key again returns the first post instead of posting twice.
        """
        body = _post_body(text, parts, scheduled_at, posting_time, overrides, tiktok)
        if article is not None:
            body["article"] = article_body(article)
        # An empty list is sent (the API rejects it), never dropped: dropping it would mean the default networks.
        body.update(
            compact({"networks": _list_or_none("networks", networks), "accounts": _list_or_none("accounts", accounts)})
        )
        body["idempotencyKey"] = idempotency_key or str(uuid.uuid4())
        r = self._client._request("POST", "/posts", body=body, timeout=timeout, max_retries=max_retries)
        return parse(CreatedPost, r)

    def list(
        self,
        *,
        from_: Optional[DateInput] = None,
        to: Optional[DateInput] = None,
        updated_since: Optional[DateInput] = None,
        status: Optional[Union[PostStatus, Sequence[PostStatus]]] = None,
        limit: Optional[int] = None,
        cursor: Optional[str] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
    ) -> PostPage:
        """One page of posts. Newest first; with ``from_`` (a calendar range), earliest first. ``limit``: 1–500.

        ``updated_since``: only posts changed at or after this time (published, failed, edited…), least recently
        changed first. Pass the ``updated_at`` of the last post you saw to catch everything that changed since.
        """
        query = _list_query(from_, to, updated_since, status, limit, cursor)
        return _page(self._client._request("GET", "/posts", query=query, timeout=timeout, max_retries=max_retries))

    def list_all(
        self,
        *,
        from_: Optional[DateInput] = None,
        to: Optional[DateInput] = None,
        updated_since: Optional[DateInput] = None,
        status: Optional[Union[PostStatus, Sequence[PostStatus]]] = None,
        limit: Optional[int] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
    ) -> Iterator[Post]:
        """Every post that matches, fetching pages as you go.

        ```python
        for post in social.posts.list_all(status="failed"):
            print(post.id)
        ```
        """
        cursor: Optional[str] = None
        while True:
            page = self.list(
                from_=from_,
                to=to,
                updated_since=updated_since,
                status=status,
                limit=limit,
                cursor=cursor,
                timeout=timeout,
                max_retries=max_retries,
            )
            yield from page.posts
            cursor = page.next_cursor
            if not cursor:
                return

    def get(self, post_id: str, *, timeout: Optional[float] = None, max_retries: Optional[int] = None) -> Post:
        """A post and its result on each network."""
        return parse(
            Post, self._client._request("GET", f"/posts/{_id(post_id)}", timeout=timeout, max_retries=max_retries)
        )

    def update(
        self,
        post_id: str,
        *,
        text: Optional[str] = None,
        parts: Optional[Iterable[PartInput]] = None,
        scheduled_at: Optional[DateInput] = None,
        posting_time: Optional[Union[Literal["next"], DateInput]] = None,
        overrides: Optional[Overrides] = None,
        tiktok: Optional[Mapping[str, TikTokInput]] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
    ) -> Post:
        """Edit or reschedule a post that hasn't gone out.

        ``posting_time="next"``: the next slot open on all its accounts. ``text``: new text; an Article keeps its
        title and cover (to change those, send ``parts`` with ``article``).
        """
        body = _post_body(text, parts, scheduled_at, posting_time, overrides, tiktok)
        r = self._client._request(
            "PATCH", f"/posts/{_id(post_id)}", body=body, timeout=timeout, max_retries=max_retries
        )
        return parse(Post, r)

    def delete(
        self,
        post_id: str,
        *,
        from_networks: Optional[bool] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
    ) -> DeletedPost:
        """Remove a post from your calendar. With ``from_networks=True``, also delete what already went out."""
        r = self._client._request(
            "DELETE",
            f"/posts/{_id(post_id)}",
            query=_delete_query(from_networks),
            timeout=timeout,
            max_retries=max_retries,
        )
        return parse(DeletedPost, r)

    def cancel(self, post_id: str, *, timeout: Optional[float] = None, max_retries: Optional[int] = None) -> Post:
        """Cancel what hasn't gone out yet."""
        r = self._client._request("POST", f"/posts/{_id(post_id)}/cancel", timeout=timeout, max_retries=max_retries)
        return parse(Post, r)

    def retry(self, post_id: str, *, timeout: Optional[float] = None, max_retries: Optional[int] = None) -> Post:
        """Post failed or missed networks now."""
        r = self._client._request("POST", f"/posts/{_id(post_id)}/retry", timeout=timeout, max_retries=max_retries)
        return parse(Post, r)


class Uploads(_SyncResource):
    def create(
        self,
        *,
        size: int,
        alt: Optional[str] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
    ) -> Upload:
        """Start a video upload. Most people want ``media.upload()``, which does the whole thing."""
        body = compact({"size": size, "alt": alt})
        return parse(
            Upload, self._client._request("POST", "/uploads", body=body, timeout=timeout, max_retries=max_retries)
        )


class MediaResource(_SyncResource):
    def create(
        self,
        *,
        url: str,
        alt: Optional[str] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
    ) -> Media:
        """Add an image or video from a public https link (Dropbox and Google Drive share links work too)."""
        body = compact({"url": url, "alt": alt})
        return parse(
            Media, self._client._request("POST", "/media", body=body, timeout=timeout, max_retries=max_retries)
        )

    def upload(
        self,
        file: FileInput,
        *,
        alt: Optional[str] = None,
        filename: Optional[str] = None,
        content_type: Optional[str] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
    ) -> Media:
        """Upload an image (JPG, PNG, WebP, GIF up to 5 MB) or a video (MP4 or MOV up to 1 GB).

        Returns the media, whose id goes in a post's ``media_ids``. Videos are sent in parts straight
        from disk, so a large file never sits in memory.

        ```python
        video = social.media.upload("demo.mp4", alt="A 30-second demo of dark mode")
        social.posts.create(parts=[{"text": "Dark mode is here", "media_ids": [video.id]}])
        ```

        Args:
            file: A path, the file's bytes, or a file opened in binary mode.
            alt: What the image or video shows, for people who can't see it.
            filename: Defaults to the file's name.
            content_type: Defaults from the file name (jpg, png, webp, gif, mp4, mov). Pass a ``video/…`` type to
                send a file with no or another extension as a video.
            timeout: For each request of this upload. Unset, each video part gets 10 minutes (or the client's
                timeout if longer).
        """
        src = Source(file, filename=filename, content_type=content_type)
        try:
            if not src.size:
                raise SocialMCPError(f"{src.name} is empty (0 bytes): there is nothing to upload.")
            if not src.is_video and src.size <= IMAGE_LIMIT:
                r = self._client._request(
                    "POST", "/media", **_image_form(src, alt), timeout=timeout, max_retries=max_retries
                )
                return parse(Media, r)
            up = self._client.uploads.create(size=src.size, alt=alt, timeout=timeout, max_retries=max_retries)
            _check_upload(up, src.size)
            part_timeout = _upload_timeout(self._client.timeout, timeout)
            for n in range(1, up.parts + 1):
                start = (n - 1) * up.part_size
                end = min(start + up.part_size, src.size)
                self._client._request(
                    "PUT",
                    url=f"{up.upload_url}/parts/{n}",
                    content=partial(src.iter_range, start, end),
                    content_length=end - start,
                    timeout=part_timeout,
                    max_retries=max_retries,
                )
            r = self._client._request(
                "POST", url=f"{up.upload_url}/complete", timeout=part_timeout, max_retries=max_retries
            )
            return parse(Media, r)
        finally:
            src.close()


# ─── Async ───────────────────────────────────────────────────────────────────────────────────────


class _AsyncResource:
    def __init__(self, client: AsyncSocialMCP) -> None:
        self._client = client


class AsyncNetworks(_AsyncResource):
    async def list(self, *, timeout: Optional[float] = None, max_retries: Optional[int] = None) -> List[NetworkInfo]:
        """Networks you can post to, with their character and image limits."""
        r = await self._client._request("GET", "/networks", timeout=timeout, max_retries=max_retries)
        return parse_list(NetworkInfo, r, "networks")


class AsyncSettingsResource(_AsyncResource):
    async def get(self, *, timeout: Optional[float] = None, max_retries: Optional[int] = None) -> Settings:
        """Your posting settings."""
        r = await self._client._request("GET", "/settings", timeout=timeout, max_retries=max_retries)
        return parse(Settings, r)

    async def update(
        self,
        *,
        timezone: Optional[str] = None,
        locale: Optional[str] = None,
        late_policy: Optional[LatePolicy] = None,
        linkedin_threads: Optional[LinkedInThreads] = None,
        default_networks: Union[Sequence[Network], NotGiven, None] = NOT_GIVEN,
        approval_mode: Optional[ApprovalMode] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
    ) -> Settings:
        """Change posting settings. Only what you pass changes. ``default_networks=None``: every connected account."""
        body = _settings_body(timezone, locale, late_policy, linkedin_threads, default_networks, approval_mode)
        r = await self._client._request("PATCH", "/settings", body=body, timeout=timeout, max_retries=max_retries)
        return parse(Settings, r)


class AsyncAccounts(_AsyncResource):
    async def list(self, *, timeout: Optional[float] = None, max_retries: Optional[int] = None) -> List[Account]:
        """Your connected social accounts."""
        r = await self._client._request("GET", "/accounts", timeout=timeout, max_retries=max_retries)
        return parse_list(Account, r, "accounts")

    async def update(
        self,
        account_id: str,
        *,
        x_long_posts: Optional[XLongPosts] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
    ) -> Account:
        """Change an account's settings. ``x_long_posts``: allow posts over 280 characters on X."""
        body = compact({"xLongPosts": x_long_posts})
        r = await self._client._request(
            "PATCH", f"/accounts/{_id(account_id)}", body=body, timeout=timeout, max_retries=max_retries
        )
        return parse(Account, r)

    async def connect(
        self, network: Network, *, timeout: Optional[float] = None, max_retries: Optional[int] = None
    ) -> Link:
        """A single-use link (10 minutes) that opens the dashboard to connect an account on this network."""
        r = await self._client._request(
            "POST", "/accounts/connect", body={"network": network}, timeout=timeout, max_retries=max_retries
        )
        return parse(Link, r)


class AsyncPostingTimes(_AsyncResource):
    async def set(
        self,
        *,
        times: Iterable[PostingTimeInput],
        accounts: Optional[Sequence[str]] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
    ) -> SetPostingTimesResult:
        """Set your posting slots on some accounts (every connected account when none are given).

        An empty list turns them off.
        """
        body = _times_body(times, accounts)
        r = await self._client._request("PUT", "/posting-times", body=body, timeout=timeout, max_retries=max_retries)
        return parse(SetPostingTimesResult, r)

    async def open(
        self,
        *,
        from_: DateInput,
        to: DateInput,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
    ) -> List[OpenPostingTime]:
        """Upcoming posting slots with no post yet, each with the accounts it is open on. Up to about two months."""
        r = await self._client._request(
            "GET",
            "/posting-times/open",
            query={"from": iso(from_), "to": iso(to)},
            timeout=timeout,
            max_retries=max_retries,
        )
        return parse_list(OpenPostingTime, r, "open")

    async def next(
        self,
        *,
        accounts: Sequence[str],
        units: Optional[int] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
    ) -> List[OpenPostingTime]:
        """The next open slot of each account, as ``posts.create(posting_time="next")`` would use them."""
        r = await self._client._request(
            "GET",
            "/posting-times/next",
            query={"accounts": ",".join(_list("accounts", accounts)), "units": units},
            timeout=timeout,
            max_retries=max_retries,
        )
        return parse_list(OpenPostingTime, r, "next")


class AsyncLoginLinks(_AsyncResource):
    async def create(
        self, *, path: Optional[str] = None, timeout: Optional[float] = None, max_retries: Optional[int] = None
    ) -> Link:
        """A single-use link (10 minutes) that opens the dashboard, signed in.

        ``path``: /app, /app?post={id} or /app/settings.
        """
        r = await self._client._request(
            "POST", "/login-links", body=compact({"path": path}), timeout=timeout, max_retries=max_retries
        )
        return parse(Link, r)


class AsyncPosts(_AsyncResource):
    async def create(
        self,
        *,
        text: Optional[str] = None,
        article: Optional[ArticleInput] = None,
        parts: Optional[Iterable[PartInput]] = None,
        networks: Optional[Sequence[Network]] = None,
        accounts: Optional[Sequence[str]] = None,
        scheduled_at: Optional[DateInput] = None,
        posting_time: Optional[Union[Literal["next"], DateInput]] = None,
        overrides: Optional[Overrides] = None,
        tiktok: Optional[Mapping[str, TikTokInput]] = None,
        idempotency_key: Optional[str] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
    ) -> CreatedPost:
        """Post now, schedule, or put the post in your next posting slot. See ``SocialMCP.posts.create``."""
        body = _post_body(text, parts, scheduled_at, posting_time, overrides, tiktok)
        if article is not None:
            body["article"] = article_body(article)
        # An empty list is sent (the API rejects it), never dropped: dropping it would mean the default networks.
        body.update(
            compact({"networks": _list_or_none("networks", networks), "accounts": _list_or_none("accounts", accounts)})
        )
        body["idempotencyKey"] = idempotency_key or str(uuid.uuid4())
        r = await self._client._request("POST", "/posts", body=body, timeout=timeout, max_retries=max_retries)
        return parse(CreatedPost, r)

    async def list(
        self,
        *,
        from_: Optional[DateInput] = None,
        to: Optional[DateInput] = None,
        updated_since: Optional[DateInput] = None,
        status: Optional[Union[PostStatus, Sequence[PostStatus]]] = None,
        limit: Optional[int] = None,
        cursor: Optional[str] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
    ) -> PostPage:
        """One page of posts. Newest first; with ``from_`` (a calendar range), earliest first. ``limit``: 1–500.

        ``updated_since``: only posts changed at or after this time (published, failed, edited…), least recently
        changed first. Pass the ``updated_at`` of the last post you saw to catch everything that changed since.
        """
        query = _list_query(from_, to, updated_since, status, limit, cursor)
        r = await self._client._request("GET", "/posts", query=query, timeout=timeout, max_retries=max_retries)
        return _page(r)

    async def list_all(
        self,
        *,
        from_: Optional[DateInput] = None,
        to: Optional[DateInput] = None,
        updated_since: Optional[DateInput] = None,
        status: Optional[Union[PostStatus, Sequence[PostStatus]]] = None,
        limit: Optional[int] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
    ) -> AsyncIterator[Post]:
        """Every post that matches, fetching pages as you go.

        ```python
        async for post in social.posts.list_all(status="failed"):
            print(post.id)
        ```
        """
        cursor: Optional[str] = None
        while True:
            page = await self.list(
                from_=from_,
                to=to,
                updated_since=updated_since,
                status=status,
                limit=limit,
                cursor=cursor,
                timeout=timeout,
                max_retries=max_retries,
            )
            for post in page.posts:
                yield post
            cursor = page.next_cursor
            if not cursor:
                return

    async def get(self, post_id: str, *, timeout: Optional[float] = None, max_retries: Optional[int] = None) -> Post:
        """A post and its result on each network."""
        r = await self._client._request("GET", f"/posts/{_id(post_id)}", timeout=timeout, max_retries=max_retries)
        return parse(Post, r)

    async def update(
        self,
        post_id: str,
        *,
        text: Optional[str] = None,
        parts: Optional[Iterable[PartInput]] = None,
        scheduled_at: Optional[DateInput] = None,
        posting_time: Optional[Union[Literal["next"], DateInput]] = None,
        overrides: Optional[Overrides] = None,
        tiktok: Optional[Mapping[str, TikTokInput]] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
    ) -> Post:
        """Edit or reschedule a post that hasn't gone out.

        ``posting_time="next"``: the next slot open on all its accounts. ``text``: new text; an Article keeps its
        title and cover (to change those, send ``parts`` with ``article``).
        """
        body = _post_body(text, parts, scheduled_at, posting_time, overrides, tiktok)
        r = await self._client._request(
            "PATCH", f"/posts/{_id(post_id)}", body=body, timeout=timeout, max_retries=max_retries
        )
        return parse(Post, r)

    async def delete(
        self,
        post_id: str,
        *,
        from_networks: Optional[bool] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
    ) -> DeletedPost:
        """Remove a post from your calendar. With ``from_networks=True``, also delete what already went out."""
        r = await self._client._request(
            "DELETE",
            f"/posts/{_id(post_id)}",
            query=_delete_query(from_networks),
            timeout=timeout,
            max_retries=max_retries,
        )
        return parse(DeletedPost, r)

    async def cancel(self, post_id: str, *, timeout: Optional[float] = None, max_retries: Optional[int] = None) -> Post:
        """Cancel what hasn't gone out yet."""
        r = await self._client._request(
            "POST", f"/posts/{_id(post_id)}/cancel", timeout=timeout, max_retries=max_retries
        )
        return parse(Post, r)

    async def retry(self, post_id: str, *, timeout: Optional[float] = None, max_retries: Optional[int] = None) -> Post:
        """Post failed or missed networks now."""
        r = await self._client._request(
            "POST", f"/posts/{_id(post_id)}/retry", timeout=timeout, max_retries=max_retries
        )
        return parse(Post, r)


class AsyncUploads(_AsyncResource):
    async def create(
        self,
        *,
        size: int,
        alt: Optional[str] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
    ) -> Upload:
        """Start a video upload. Most people want ``media.upload()``, which does the whole thing."""
        body = compact({"size": size, "alt": alt})
        r = await self._client._request("POST", "/uploads", body=body, timeout=timeout, max_retries=max_retries)
        return parse(Upload, r)


class AsyncMediaResource(_AsyncResource):
    async def create(
        self,
        *,
        url: str,
        alt: Optional[str] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
    ) -> Media:
        """Add an image or video from a public https link (Dropbox and Google Drive share links work too)."""
        body = compact({"url": url, "alt": alt})
        r = await self._client._request("POST", "/media", body=body, timeout=timeout, max_retries=max_retries)
        return parse(Media, r)

    async def upload(
        self,
        file: FileInput,
        *,
        alt: Optional[str] = None,
        filename: Optional[str] = None,
        content_type: Optional[str] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
    ) -> Media:
        """Upload an image (up to 5 MB) or a video (MP4 or MOV up to 1 GB). See ``SocialMCP.media.upload``."""
        src = Source(file, filename=filename, content_type=content_type)
        try:
            if not src.size:
                raise SocialMCPError(f"{src.name} is empty (0 bytes): there is nothing to upload.")
            if not src.is_video and src.size <= IMAGE_LIMIT:
                r = await self._client._request(
                    "POST", "/media", **_image_form(src, alt), timeout=timeout, max_retries=max_retries
                )
                return parse(Media, r)
            up = await self._client.uploads.create(size=src.size, alt=alt, timeout=timeout, max_retries=max_retries)
            _check_upload(up, src.size)
            part_timeout = _upload_timeout(self._client.timeout, timeout)
            for n in range(1, up.parts + 1):
                start = (n - 1) * up.part_size
                end = min(start + up.part_size, src.size)
                await self._client._request(
                    "PUT",
                    url=f"{up.upload_url}/parts/{n}",
                    content=partial(src.aiter_range, start, end),
                    content_length=end - start,
                    timeout=part_timeout,
                    max_retries=max_retries,
                )
            r = await self._client._request(
                "POST", url=f"{up.upload_url}/complete", timeout=part_timeout, max_retries=max_retries
            )
            return parse(Media, r)
        finally:
            src.close()
