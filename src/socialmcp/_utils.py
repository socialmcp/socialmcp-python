from __future__ import annotations

import math
import random
import re
import time
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
from functools import cache
from typing import Any, Dict, Iterable, List, Mapping, Optional, Type, TypeVar, Union, cast, get_args, get_origin

import pydantic

from ._exceptions import SocialMCPError
from .types import ArticleParam, BaseModel, PartParam, PostingTimeParam, TikTokOptionsParam

DateInput = Union[str, datetime, date]
"""An ISO 8601 string, a datetime (naive ones are taken as UTC) or a date (midnight UTC)."""

ArticleInput = Union[ArticleParam, BaseModel, Mapping[str, Any]]
PartInput = Union[PartParam, BaseModel, Mapping[str, Any]]
PostingTimeInput = Union[PostingTimeParam, BaseModel, Mapping[str, Any]]
TikTokInput = Union[TikTokOptionsParam, BaseModel, Mapping[str, Any]]

M = TypeVar("M", bound=BaseModel)


class NotGiven:
    """Marks an argument that wasn't passed, where None means something (e.g. ``default_networks=None``)."""

    def __bool__(self) -> bool:
        return False

    def __repr__(self) -> str:
        return "NOT_GIVEN"


NOT_GIVEN = NotGiven()


def iso(value: Optional[DateInput]) -> Optional[str]:
    """Dates go out as ISO 8601 in UTC, like ``2030-01-01T09:00:00.000Z``."""
    if value is None or isinstance(value, str):
        return value
    if not isinstance(value, datetime):
        value = datetime(value.year, value.month, value.day)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    value = value.astimezone(timezone.utc)
    return value.strftime("%Y-%m-%dT%H:%M:%S.") + f"{value.microsecond // 1000:03d}Z"


def camel_keys(value: Union[BaseModel, Mapping[str, Any]]) -> Dict[str, Any]:
    """One level of snake_case → camelCase (camelCase keys pass through unchanged)."""
    if isinstance(value, pydantic.BaseModel):
        return value.model_dump(by_alias=True, exclude_none=True, mode="json")
    return {_to_camel(k): v for k, v in value.items()}


_SNAKE = re.compile(r"_([a-z0-9])")


def _to_camel(key: str) -> str:
    # Not pydantic's to_camel: before pydantic 2.8 it lowercases camelCase keys (mediaIds → mediaids).
    return _SNAKE.sub(lambda m: m.group(1).upper(), key)


def article_body(article: ArticleInput) -> Dict[str, Any]:
    """An Article's title and cover. An unset cover is left out, never sent as null."""
    return {k: v for k, v in camel_keys(article).items() if v is not None}


def _part_body(part: PartInput) -> Dict[str, Any]:
    body = camel_keys(part)
    # The article is the one nested object in a part: it may be a dict or an Article, with or without a cover.
    if "article" in body:
        article = body.pop("article")
        if article is not None:
            body["article"] = article_body(article)
    return body


def parts_body(parts: Iterable[PartInput]) -> List[Dict[str, Any]]:
    return [_part_body(p) for p in parts]


def overrides_body(overrides: Mapping[str, Iterable[PartInput]]) -> Dict[str, Any]:
    # Keys are network names: leave them alone.
    return {network: parts_body(parts) for network, parts in overrides.items()}


def tiktok_body(tiktok: Mapping[str, TikTokInput]) -> Dict[str, Any]:
    # Keys are account ids (which may contain underscores): leave them alone.
    return {account_id: camel_keys(options) for account_id, options in tiktok.items()}


def compact(d: Dict[str, Any]) -> Dict[str, Any]:
    """Drop arguments that weren't passed."""
    return {k: v for k, v in d.items() if v is not None and not isinstance(v, NotGiven)}


def parse(model: Type[M], data: Any) -> M:
    """Validate a response. If the API sends something the model doesn't expect (a field missing, a
    new shape), keep what it sent rather than fail: a post that was created must not look like an error."""
    try:
        return model.model_validate(data)
    except pydantic.ValidationError:
        if isinstance(data, dict):
            return _loose(model, cast(Dict[str, Any], data))
        raise SocialMCPError(f"SocialMCP's answer isn't a {model.__name__}: {str(data)[:200]}") from None


def _loose(model: Type[M], data: Dict[str, Any]) -> M:
    values: Dict[str, Any] = {}
    known: set[str] = set()
    for name, f in model.model_fields.items():
        key = f.alias if f.alias is not None and f.alias in data else name
        known.add(key)
        if key in data:
            values[name] = _loose_value(f.annotation, data[key])
    values.update({k: v for k, v in data.items() if k not in known})
    return model.model_construct(**values)  # type: ignore[return-value]  # mypy: BaseModel, pyright: M


@cache
def _adapter(annotation: Any) -> pydantic.TypeAdapter[Any]:
    return pydantic.TypeAdapter(annotation)


def _loose_value(annotation: Any, value: Any) -> Any:
    try:
        return _adapter(annotation).validate_python(value)
    except (pydantic.ValidationError, TypeError):
        pass
    origin, args = get_origin(annotation), get_args(annotation)
    if isinstance(value, list) and origin in (list, List) and args:
        items: List[Any] = value  # pyright: ignore[reportUnknownVariableType]
        return [_loose_value(args[0], v) for v in items]
    if isinstance(value, dict):
        for candidate in (annotation, *args):
            if isinstance(candidate, type) and issubclass(candidate, BaseModel):
                return _loose(candidate, cast(Dict[str, Any], value))
    if args and origin is Union:
        for candidate in args:
            if get_origin(candidate) in (list, List) and isinstance(value, list):
                return _loose_value(candidate, value)
    return value  # pyright: ignore[reportUnknownVariableType]


def list_of(data: Any, key: str) -> List[Any]:
    """The list a response must have. A missing one (a proxy page, an old server) is an error, not an empty list."""
    value = cast(Dict[str, Any], data).get(key) if isinstance(data, dict) else None
    if not isinstance(value, list):
        raise SocialMCPError(f"SocialMCP's answer has no {key} list.")
    return value  # pyright: ignore[reportUnknownVariableType]


def parse_list(model: Type[M], data: Any, key: str) -> List[M]:
    return [parse(model, item) for item in list_of(data, key)]


RETRY_STATUSES = frozenset({408, 500, 502, 503, 504})


def backoff(attempt: int) -> float:
    """0.5 s × 2^attempt, capped at 8 s, with jitter."""
    return min(0.5 * 2.0**attempt, 8.0) * (0.75 + random.random() * 0.25)


def retry_after(value: Optional[str]) -> Optional[float]:
    """Seconds to wait from a Retry-After header (seconds or an HTTP date), capped at 60 s."""
    if not value:
        return None
    try:
        seconds = float(value)
    except ValueError:
        try:
            when = parsedate_to_datetime(value)
        except (TypeError, ValueError, IndexError):
            return None
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        seconds = when.timestamp() - time.time()
    if not math.isfinite(seconds):
        return None
    return min(max(seconds, 0.0), 60.0)
