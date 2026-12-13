"""Types for the SocialMCP REST API (https://getsocialmcp.com/docs/api).

Responses are pydantic models with snake_case attributes. Fields the API adds later are kept, not
dropped: read them with ``model.model_extra`` or ``model.model_dump()``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional, Union

from pydantic import BaseModel as _PydanticBaseModel
from pydantic import ConfigDict, Field
from pydantic.alias_generators import to_camel
from typing_extensions import Literal, Required, TypedDict

__all__ = [
    "Account",
    "Article",
    "ArticleParam",
    "BaseModel",
    "Billing",
    "CreatedPost",
    "DeletedPost",
    "Link",
    "LinkCredits",
    "LiveCopy",
    "Me",
    "MeSession",
    "MeUser",
    "Media",
    "Network",
    "NetworkInfo",
    "OpenPostingTime",
    "Part",
    "PartParam",
    "Plan",
    "PlanAccount",
    "PlanInfo",
    "PlanLimits",
    "PlanUsage",
    "Post",
    "PostPage",
    "PostStatus",
    "PostingTime",
    "PostingTimeParam",
    "SetPostingTimesResult",
    "Settings",
    "Target",
    "TargetError",
    "TikTokOptions",
    "TikTokOptionsParam",
    "Upload",
    "Weekday",
    "XAccount",
]

Network = Literal["x", "linkedin", "bluesky", "facebook", "instagram", "threads", "tiktok"]
Weekday = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
PostStatus = Literal["scheduled", "publishing", "published", "partial", "failed", "missed", "canceled"]
TargetStatus = Literal["pending", "publishing", "published", "failed", "missed", "canceled"]
AccountStatus = Literal["active", "expiring", "expired", "revoked", "error", "disconnected"]
LatePolicy = Literal["30m", "2h", "6h", "always", "ask"]
LinkedInThreads = Literal["combine", "first"]
ApprovalMode = Literal["auto", "ask_first"]
XLongPosts = Literal["auto", "on", "off"]
TikTokPrivacy = Literal["PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS", "FOLLOWER_OF_CREATOR", "SELF_ONLY"]


class BaseModel(_PydanticBaseModel):
    """camelCase on the wire, snake_case in Python; unknown fields are kept."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="allow", protected_namespaces=())

    def to_dict(self) -> Dict[str, Any]:
        """The model as the API sent it (camelCase keys)."""
        return self.model_dump(by_alias=True, mode="json")


# Enum-like response fields accept values added to the API later (`Union[Literal[...], str]`).


class NetworkInfo(BaseModel):
    id: Union[Network, str]
    name: str
    character_limit: int
    """Characters per post (per part in a thread)."""
    threads: bool
    """Takes threads: several parts posted as a chain."""
    max_images: int
    """Images per post (per part in a thread)."""
    documents: bool = False
    """Takes a PDF document in a post (LinkedIn shows it as a carousel)."""
    articles: bool = False
    """Has Articles: long-form posts with a title, written in Markdown (X, for accounts with an X subscription)."""


class Settings(BaseModel):
    timezone: str
    """e.g. Europe/London"""
    locale: str
    late_policy: Union[LatePolicy, str]
    """How late a delayed post may still go out. ``ask`` never posts late."""
    linkedin_threads: Union[LinkedInThreads, str]
    """LinkedIn has no threads: combine the parts into one post, or post the first part only."""
    default_networks: Optional[List[Union[Network, str]]] = None
    """Where posts go when no network is named; None = every connected account."""
    approval_mode: Union[ApprovalMode, str]
    """ask_first: posts made by agents wait for approval in the dashboard."""


class PostingTime(BaseModel):
    """A posting slot: a time of day (24-hour, in your timezone) on some days of the week."""

    time: str
    """e.g. 09:00"""
    days: List[Union[Weekday, str]]


class XAccount(BaseModel):
    subscription: Optional[str] = None
    long_posts: Union[XLongPosts, str]
    allows_long_posts: Optional[bool] = None
    allows_articles: bool = False
    """Whether the account can publish X Articles (it has an X subscription)."""


class Account(BaseModel):
    id: str
    network: Union[Network, str]
    username: Optional[str] = None
    display_name: Optional[str] = None
    avatar_url: Optional[str] = None
    status: Union[AccountStatus, str]
    token_expires_at: Optional[datetime] = None
    connected_at: datetime
    x: Optional[XAccount] = None
    posting_times: Optional[List[PostingTime]] = None
    """When you usually post here. None: not set up yet; empty: none."""


class Link(BaseModel):
    """A single-use link (10 minutes)."""

    url: str
    expires_at: datetime


class OpenPostingTime(BaseModel):
    at: datetime
    """The posting slot. Pass it as ``posting_time`` to put a post in it."""
    account_ids: List[str]


class Article(BaseModel):
    """Makes a part an X Article: a long-form post with a title, for X accounts with an X subscription.

    The part's text is the body in Markdown: # and ## headings, **bold**, *italic*, ~~strikethrough~~, links,
    lists, > quotes, --- dividers, code blocks, tables, $$ LaTeX $$, an uploaded image as
    ![description](media_id "caption") on its own line, and a link to a post on X on its own line to embed it.
    An Article is a single part. Other networks have no Articles: leave them out, or give them their own
    version in overrides.
    """

    title: str
    """Up to 300 characters."""
    cover: Optional[str] = None
    """The cover image: an id from media.create / media.upload."""


class Part(BaseModel):
    text: str
    """For an Article, its body in Markdown."""
    media_ids: Optional[List[str]] = None
    """Ids from media.create / media.upload: images, or one video. For an Article this is worked out for you: its
    cover and the images in its text."""
    article: Optional[Article] = None
    """Set when this part is an X Article: its title and cover."""


class TikTokOptions(BaseModel):
    privacy: Union[TikTokPrivacy, str]
    allow_comment: bool
    allow_duet: bool
    allow_stitch: bool
    own_brand: bool
    branded_content: bool
    ai_generated: bool
    consent: bool


class TargetError(BaseModel):
    code: str
    message: Optional[str] = None


class Target(BaseModel):
    """A post's result on one account."""

    id: str
    account_id: str
    network: Union[Network, str]
    account: Optional[str] = None
    status: Union[TargetStatus, str]
    parts: List[Part]
    tiktok: Optional[TikTokOptions] = None
    url: Optional[str] = None
    """Link to the live post (the first post of a thread)."""
    parts_published: int
    error: Optional[TargetError] = None
    attempts: int
    next_attempt_at: Optional[datetime] = None
    published_at: Optional[datetime] = None


class Post(BaseModel):
    id: str
    status: Union[PostStatus, str]
    kind: Union[Literal["post", "thread", "article"], str]
    parts: List[Part]
    scheduled_at: datetime
    slot_at: Optional[datetime] = None
    """The posting slot this post was put in. None when the post has a time of its own."""
    split_from: Optional[str] = None
    """Set when this post was split off another one because its accounts' posting slots differ."""
    published_at: Optional[datetime] = None
    updated_at: datetime
    """The last time anything about the post changed: edited, moved, or a network's result (published, failed…)."""
    created_via: Union[Literal["mcp", "api", "cli", "n8n", "make", "dashboard"], str]
    created_by_agent: Optional[str] = None
    needs_approval: bool
    targets: List[Target]
    """Each network's result."""


class CreatedPost(Post):
    also_created: Optional[List[Post]] = None
    """With ``posting_time="next"``: posts split off for accounts whose next slots differ."""


class PostPage(BaseModel):
    posts: List[Post]
    next_cursor: Optional[str] = None


class LiveCopy(BaseModel):
    network: Union[Network, str]
    account_id: str
    url: Optional[str] = None


class DeletedPost(BaseModel):
    deleted: bool
    deleted_from: List[LiveCopy]
    still_live: List[LiveCopy]


class Media(BaseModel):
    id: str
    mime: str
    size: int
    alt: Optional[str] = None
    duration_seconds: Optional[float] = None
    """Videos only, like the fields after it."""
    width: Optional[int] = None
    height: Optional[int] = None
    frame_rate: Optional[float] = None
    video_codec: Optional[str] = None
    audio_codec: Optional[str] = None


class Upload(BaseModel):
    id: str
    media_id: str
    """The id the video will have once the upload is complete."""
    size: int
    part_size: int
    parts: int
    upload_url: str = Field(repr=False)
    """The link the parts go to. It is a permission (no key needed), so it stays out of ``repr``."""
    expires_at: datetime


class PlanInfo(BaseModel):
    id: str
    name: str


class PlanLimits(BaseModel):
    """None = no limit."""

    profiles_per_network: Optional[int] = None
    posts_per_day_per_profile: Optional[Dict[str, Optional[int]]] = None
    posts_per_day: Optional[int] = None
    posts_per_month_per_network: Optional[int] = None
    x_posts_per_month: Optional[int] = None
    x_link_posts_per_month: Optional[int] = None
    x_posts_ever: Optional[int] = None
    images: Optional[bool] = None
    minutes_between_posts: Optional[Dict[str, Optional[int]]] = None


class PlanUsage(BaseModel):
    today: int = 0
    x_posts_this_month: int = 0
    x_link_posts_this_month: int = 0
    posts_this_month_by_network: Dict[str, int] = {}


class LinkCredits(BaseModel):
    balance: int
    used_this_month: int


class PlanAccount(BaseModel):
    id: str
    network: Union[Network, str]
    in_plan: bool
    posts_today: int
    posts_today_limit: Optional[int] = None
    x_posts_ever: Optional[int] = None


class Plan(BaseModel):
    plan: PlanInfo
    limits: PlanLimits
    day: str
    month: str
    used: PlanUsage
    link_credits: Optional[LinkCredits] = None
    accounts: Optional[List[PlanAccount]] = None


class Billing(BaseModel):
    available: bool
    subscribed: bool
    status: Optional[str] = None
    period_end: Optional[datetime] = None
    cancel_at_period_end: bool


class MeUser(BaseModel):
    id: str
    name: str
    email: str
    plan: str
    role: Union[Literal["user", "admin"], str]
    paused: bool


class MeSession(BaseModel):
    limited: bool


class Me(BaseModel):
    user: MeUser
    session: MeSession
    settings: Settings
    accounts: List[Account]
    connectable_networks: List[Union[Network, str]]
    """Networks you can connect and post to now."""
    plan: Plan
    billing: Billing


class SetPostingTimesResult(BaseModel):
    accounts: List[Account]
    moved: int
    """Upcoming posts moved to another slot."""
    kept: int
    """Posts left with no slot that keep their time."""


# Request shapes. Plain dicts with snake_case keys (camelCase works too), or the models above.


class ArticleParam(TypedDict, total=False):
    """Makes a part an X Article: a long-form post with a title, for X accounts with an X subscription.

    The part's text is the body in Markdown: # and ## headings, **bold**, *italic*, ~~strikethrough~~, links,
    lists, > quotes, --- dividers, code blocks, tables, $$ LaTeX $$, an uploaded image as
    ![description](media_id "caption") on its own line, and a link to a post on X on its own line to embed it.
    An Article is a single part. Other networks have no Articles: leave them out, or give them their own
    version in overrides.
    """

    title: Required[str]
    """Up to 300 characters."""
    cover: str
    """The cover image: an id from media.create / media.upload."""


class PartParam(TypedDict, total=False):
    text: Required[str]
    """For an Article, its body in Markdown."""
    media_ids: List[str]
    """Ids from media.create / media.upload: images, or one video. For an Article this is worked out for you: its
    cover and the images in its text."""
    article: ArticleParam
    """Publish this part as an X Article with this title."""


class PostingTimeParam(TypedDict):
    time: str
    """e.g. 09:00"""
    days: List[Weekday]


class TikTokOptionsParam(TypedDict):
    privacy: TikTokPrivacy
    allow_comment: bool
    allow_duet: bool
    allow_stitch: bool
    own_brand: bool
    branded_content: bool
    ai_generated: bool
    consent: Literal[True]
