from __future__ import annotations

import copy
import json
import os
import time
from types import TracebackType
from typing import Any, AsyncIterable, Callable, Dict, Iterable, Mapping, NoReturn, Optional, Type, Union

import anyio
import httpx
from typing_extensions import Self

from ._exceptions import APIConnectionError, APITimeoutError, SocialMCPError, make_api_error
from ._resources import (
    Accounts,
    AsyncAccounts,
    AsyncLoginLinks,
    AsyncMediaResource,
    AsyncNetworks,
    AsyncPostingTimes,
    AsyncPosts,
    AsyncSettingsResource,
    AsyncUploads,
    LoginLinks,
    MediaResource,
    Networks,
    PostingTimes,
    Posts,
    SettingsResource,
    Uploads,
)
from ._utils import RETRY_STATUSES, backoff, parse, retry_after
from ._version import __version__
from .types import Me

__all__ = ["DEFAULT_BASE_URL", "DEFAULT_MAX_RETRIES", "DEFAULT_TIMEOUT", "AsyncSocialMCP", "SocialMCP"]

DEFAULT_BASE_URL = "https://getsocialmcp.com/api/v1"
DEFAULT_TIMEOUT = 60.0
DEFAULT_MAX_RETRIES = 2
KEYS_URL = "https://getsocialmcp.com/app/settings?section=developers"

Query = Mapping[str, Optional[Union[str, int]]]


class _BaseClient:
    base_url: str
    timeout: float
    max_retries: int
    _owns_http_client: bool

    def __init__(
        self,
        *,
        api_key: Optional[str],
        base_url: Optional[str],
        timeout: Optional[float],
        max_retries: Optional[int],
        default_headers: Optional[Mapping[str, str]],
    ) -> None:
        api_key = api_key or os.environ.get("SOCIALMCP_API_KEY") or None
        if not api_key:
            raise SocialMCPError(
                "No API key. Pass api_key=... or set the SOCIALMCP_API_KEY environment variable. "
                f"Create a key at {KEYS_URL}"
            )
        self.api_key = api_key
        self.base_url = (base_url or os.environ.get("SOCIALMCP_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        self.timeout = DEFAULT_TIMEOUT if timeout is None else timeout
        self.max_retries = DEFAULT_MAX_RETRIES if max_retries is None else max_retries
        self._default_headers = dict(default_headers or {})

    def __repr__(self) -> str:
        return f"{type(self).__name__}(base_url={self.base_url!r})"

    def _url(self, path: str, url: Optional[str], query: Optional[Query]) -> httpx.URL:
        full = httpx.URL(url if url is not None else self.base_url + path)
        if query:
            params = {k: str(v) for k, v in query.items() if v is not None}
            if params:
                full = full.copy_merge_params(params)
        return full

    def _headers(self, upload_link: bool) -> httpx.Headers:
        if upload_link:
            # Upload links take no key (the link is the permission).
            return httpx.Headers({"Accept": "application/json", "User-Agent": f"socialmcp-python/{__version__}"})
        headers = httpx.Headers({"Accept": "application/json"})
        headers.update(self._default_headers)
        # The SDK's own headers win over default_headers, whatever their case (setting one replaces every spelling).
        headers["User-Agent"] = f"socialmcp-python/{__version__}"
        headers["X-SocialMCP-Client"] = f"python/{__version__}"
        headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _init_resources(self) -> None:
        raise NotImplementedError

    def _copy(self, timeout: Optional[float], max_retries: Optional[int]) -> Self:
        clone = copy.copy(self)
        if timeout is not None:
            clone.timeout = timeout
        if max_retries is not None:
            clone.max_retries = max_retries
        clone._owns_http_client = False
        clone._init_resources()
        return clone


class _DeadlinePassed(Exception):
    """The attempt's timeout ran out while the body was still coming in."""


def _raise_for(response: httpx.Response, raw: bytes) -> NoReturn:
    raise make_api_error(response.status_code, raw.decode("utf-8", "replace"), response.headers)


def _json(status: int, raw: bytes) -> Any:
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:  # also a body that isn't UTF-8
        raise SocialMCPError(
            f"SocialMCP answered {status} with something that isn't JSON: " + raw[:200].decode("utf-8", "replace")
        ) from None


def _read_by(chunks: Iterable[bytes], deadline: float) -> bytes:
    body = bytearray()
    for chunk in chunks:
        body += chunk
        if time.monotonic() > deadline:
            raise _DeadlinePassed
    return bytes(body)


class SocialMCP(_BaseClient):
    """The SocialMCP API client.

    ```python
    from socialmcp import SocialMCP

    social = SocialMCP()  # reads SOCIALMCP_API_KEY
    social.posts.create(text="Shipped dark mode today 🌙", networks=["x", "linkedin"])
    ```
    """

    networks: Networks
    settings: SettingsResource
    accounts: Accounts
    posting_times: PostingTimes
    login_links: LoginLinks
    posts: Posts
    media: MediaResource
    uploads: Uploads

    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
        default_headers: Optional[Mapping[str, str]] = None,
        http_client: Optional[httpx.Client] = None,
    ) -> None:
        """
        Args:
            api_key: Defaults to the ``SOCIALMCP_API_KEY`` environment variable.
            base_url: Defaults to ``SOCIALMCP_BASE_URL``, then https://getsocialmcp.com/api/v1.
            timeout: Seconds before a request is abandoned. Default 60.
            max_retries: Retries after a network error, timeout or 5xx. Default 2.
            default_headers: Extra headers sent with every request.
            http_client: Your own ``httpx.Client`` (for a proxy, say). You close it.
        """
        super().__init__(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries,
            default_headers=default_headers,
        )
        self._owns_http_client = http_client is None
        self._http = http_client or httpx.Client()
        self._init_resources()

    def _init_resources(self) -> None:
        self.networks = Networks(self)
        self.settings = SettingsResource(self)
        self.accounts = Accounts(self)
        self.posting_times = PostingTimes(self)
        self.login_links = LoginLinks(self)
        self.posts = Posts(self)
        self.media = MediaResource(self)
        self.uploads = Uploads(self)

    def with_options(self, *, timeout: Optional[float] = None, max_retries: Optional[int] = None) -> Self:
        """A copy of this client with other defaults, sharing its connections.

        ```python
        social.with_options(timeout=5, max_retries=0).posts.list()
        ```
        """
        return self._copy(timeout, max_retries)

    def me(self, *, timeout: Optional[float] = None, max_retries: Optional[int] = None) -> Me:
        """Who you are, your settings, connected accounts, and your plan with what you've used."""
        return parse(Me, self._request("GET", "/me", timeout=timeout, max_retries=max_retries))

    def close(self) -> None:
        """Close the connections (unless you passed your own ``http_client``)."""
        if self._owns_http_client:
            self._http.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self, exc_type: Optional[Type[BaseException]], exc: Optional[BaseException], tb: Optional[TracebackType]
    ) -> None:
        self.close()

    def _request(
        self,
        method: str,
        path: str = "",
        *,
        query: Optional[Query] = None,
        body: Any = None,
        files: Optional[Dict[str, Any]] = None,
        data: Optional[Dict[str, str]] = None,
        url: Optional[str] = None,
        content: Optional[Callable[[], Iterable[bytes]]] = None,
        content_length: Optional[int] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
    ) -> Any:
        retries = self.max_retries if max_retries is None else max_retries
        wait = self.timeout if timeout is None else timeout
        target = self._url(path, url, query)
        headers = self._headers(upload_link=url is not None)
        if content is not None:
            headers["Content-Type"] = "application/octet-stream"
            if content_length is not None:
                headers["Content-Length"] = str(content_length)

        attempt = 0
        while True:
            # httpx's timeout is per read: the deadline makes it cover the whole attempt, body included.
            deadline = time.monotonic() + wait
            try:
                request = self._http.build_request(
                    method,
                    target,
                    headers=headers,
                    json=body,
                    files=files,
                    data=data,
                    content=content() if content is not None else None,
                    timeout=wait,
                )
                response = self._http.send(request, stream=True)
                try:
                    raw = _read_by(response.iter_bytes(), deadline)
                finally:
                    response.close()
            except (httpx.TimeoutException, _DeadlinePassed) as e:
                error: APIConnectionError = APITimeoutError(f"Request timed out after {wait} s.")
                cause: Exception = e
            except httpx.TransportError as e:
                error = APIConnectionError(f"Could not reach SocialMCP: {e}")
                cause = e
            else:
                if response.is_success:
                    return _json(response.status_code, raw)
                if attempt < retries and response.status_code in RETRY_STATUSES:
                    delay = retry_after(response.headers.get("retry-after"))
                    time.sleep(backoff(attempt) if delay is None else delay)
                    attempt += 1
                    continue
                _raise_for(response, raw)
            if attempt < retries:
                time.sleep(backoff(attempt))
                attempt += 1
                continue
            raise error from cause


class AsyncSocialMCP(_BaseClient):
    """The SocialMCP API client, for asyncio (and trio).

    ```python
    from socialmcp import AsyncSocialMCP

    social = AsyncSocialMCP()  # reads SOCIALMCP_API_KEY
    await social.posts.create(text="Shipped dark mode today 🌙", networks=["x", "linkedin"])
    ```
    """

    networks: AsyncNetworks
    settings: AsyncSettingsResource
    accounts: AsyncAccounts
    posting_times: AsyncPostingTimes
    login_links: AsyncLoginLinks
    posts: AsyncPosts
    media: AsyncMediaResource
    uploads: AsyncUploads

    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
        default_headers: Optional[Mapping[str, str]] = None,
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        """
        Args:
            api_key: Defaults to the ``SOCIALMCP_API_KEY`` environment variable.
            base_url: Defaults to ``SOCIALMCP_BASE_URL``, then https://getsocialmcp.com/api/v1.
            timeout: Seconds before a request is abandoned. Default 60.
            max_retries: Retries after a network error, timeout or 5xx. Default 2.
            default_headers: Extra headers sent with every request.
            http_client: Your own ``httpx.AsyncClient`` (for a proxy, say). You close it.
        """
        super().__init__(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries,
            default_headers=default_headers,
        )
        self._owns_http_client = http_client is None
        self._http = http_client or httpx.AsyncClient()
        self._init_resources()

    def _init_resources(self) -> None:
        self.networks = AsyncNetworks(self)
        self.settings = AsyncSettingsResource(self)
        self.accounts = AsyncAccounts(self)
        self.posting_times = AsyncPostingTimes(self)
        self.login_links = AsyncLoginLinks(self)
        self.posts = AsyncPosts(self)
        self.media = AsyncMediaResource(self)
        self.uploads = AsyncUploads(self)

    def with_options(self, *, timeout: Optional[float] = None, max_retries: Optional[int] = None) -> Self:
        """A copy of this client with other defaults, sharing its connections."""
        return self._copy(timeout, max_retries)

    async def me(self, *, timeout: Optional[float] = None, max_retries: Optional[int] = None) -> Me:
        """Who you are, your settings, connected accounts, and your plan with what you've used."""
        return parse(Me, await self._request("GET", "/me", timeout=timeout, max_retries=max_retries))

    async def close(self) -> None:
        """Close the connections (unless you passed your own ``http_client``)."""
        if self._owns_http_client:
            await self._http.aclose()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self, exc_type: Optional[Type[BaseException]], exc: Optional[BaseException], tb: Optional[TracebackType]
    ) -> None:
        await self.close()

    async def _request(
        self,
        method: str,
        path: str = "",
        *,
        query: Optional[Query] = None,
        body: Any = None,
        files: Optional[Dict[str, Any]] = None,
        data: Optional[Dict[str, str]] = None,
        url: Optional[str] = None,
        content: Optional[Callable[[], AsyncIterable[bytes]]] = None,
        content_length: Optional[int] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
    ) -> Any:
        retries = self.max_retries if max_retries is None else max_retries
        wait = self.timeout if timeout is None else timeout
        target = self._url(path, url, query)
        headers = self._headers(upload_link=url is not None)
        if content is not None:
            headers["Content-Type"] = "application/octet-stream"
            if content_length is not None:
                headers["Content-Length"] = str(content_length)

        attempt = 0
        while True:
            try:
                # httpx's timeout is per read: the deadline makes it cover the whole attempt, body included.
                # (Only the body is cancelled: old httpcore versions lose track of a request cancelled mid-send.)
                deadline = time.monotonic() + wait
                request = self._http.build_request(
                    method,
                    target,
                    headers=headers,
                    json=body,
                    files=files,
                    data=data,
                    content=content() if content is not None else None,
                    timeout=wait,
                )
                response = await self._http.send(request, stream=True)
                try:
                    with anyio.fail_after(max(deadline - time.monotonic(), 0)):
                        raw = b"".join([chunk async for chunk in response.aiter_bytes()])
                finally:
                    with anyio.CancelScope(shield=True):
                        await response.aclose()
            except (httpx.TimeoutException, TimeoutError) as e:
                error: APIConnectionError = APITimeoutError(f"Request timed out after {wait} s.")
                cause: Exception = e
            except httpx.TransportError as e:
                error = APIConnectionError(f"Could not reach SocialMCP: {e}")
                cause = e
            else:
                if response.is_success:
                    return _json(response.status_code, raw)
                if attempt < retries and response.status_code in RETRY_STATUSES:
                    delay = retry_after(response.headers.get("retry-after"))
                    await anyio.sleep(backoff(attempt) if delay is None else delay)
                    attempt += 1
                    continue
                _raise_for(response, raw)
            if attempt < retries:
                await anyio.sleep(backoff(attempt))
                attempt += 1
                continue
            raise error from cause
