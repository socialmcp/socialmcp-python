"""Every error this package raises."""

from __future__ import annotations

import json
from typing import Any, Dict, Optional, cast

import httpx

__all__ = [
    "APIConnectionError",
    "APIError",
    "APITimeoutError",
    "AuthenticationError",
    "BadRequestError",
    "ConflictError",
    "GoneError",
    "InternalServerError",
    "NotFoundError",
    "PayloadTooLargeError",
    "PermissionDeniedError",
    "RateLimitError",
    "SocialMCPError",
    "UnprocessableEntityError",
    "UnsupportedMediaTypeError",
]


class SocialMCPError(Exception):
    """The base class of every error this package raises."""

    message: str

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class APIError(SocialMCPError):
    """The API answered with an error. Branch on ``code``: it is stable (e.g. ``too_long``)."""

    status: int
    code: str
    details: Optional[Dict[str, Any]]
    headers: httpx.Headers

    def __init__(
        self,
        message: str,
        *,
        status: int,
        code: str,
        details: Optional[Dict[str, Any]] = None,
        headers: Optional[httpx.Headers] = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.details = details
        self.headers = headers if headers is not None else httpx.Headers()

    def __repr__(self) -> str:
        return f"{type(self).__name__}(status={self.status}, code={self.code!r}, message={self.message!r})"


class BadRequestError(APIError):
    """HTTP 400."""


class AuthenticationError(APIError):
    """HTTP 401: the API key is missing or wrong."""


class PermissionDeniedError(APIError):
    """HTTP 403."""


class NotFoundError(APIError):
    """HTTP 404."""


class ConflictError(APIError):
    """HTTP 409: conflicts with the current state (e.g. the account isn't connected)."""


class GoneError(APIError):
    """HTTP 410."""


class PayloadTooLargeError(APIError):
    """HTTP 413."""


class UnsupportedMediaTypeError(APIError):
    """HTTP 415."""


class UnprocessableEntityError(APIError):
    """HTTP 422: the request is invalid (e.g. too long for the network)."""


class RateLimitError(APIError):
    """HTTP 429: a posting limit (the daily limit, or another post on that account too close in time).

    Never retried: it won't clear in seconds.
    """


class InternalServerError(APIError):
    """HTTP 5xx."""


class APIConnectionError(SocialMCPError):
    """The request never got an answer (network down, DNS, connection reset…)."""


class APITimeoutError(APIConnectionError):
    """The request took longer than ``timeout``."""


_BY_STATUS = {
    400: BadRequestError,
    401: AuthenticationError,
    403: PermissionDeniedError,
    404: NotFoundError,
    409: ConflictError,
    410: GoneError,
    413: PayloadTooLargeError,
    415: UnsupportedMediaTypeError,
    422: UnprocessableEntityError,
    429: RateLimitError,
}


def make_api_error(status: int, body: str, headers: httpx.Headers) -> APIError:
    code = "unknown"
    message = body or f"HTTP {status}"
    details: Optional[Dict[str, Any]] = None
    try:
        parsed: Any = json.loads(body)
    except ValueError:
        parsed = None
    err: Any = cast(Dict[str, Any], parsed).get("error") if isinstance(parsed, dict) else None
    if isinstance(err, dict):
        e = cast(Dict[str, Any], err)
        if isinstance(e.get("code"), str):
            code = str(e["code"])
            if isinstance(e.get("message"), str):
                message = str(e["message"])
            if isinstance(e.get("details"), dict):
                details = cast(Dict[str, Any], e["details"])
    cls = _BY_STATUS.get(status) or (InternalServerError if status >= 500 else APIError)
    return cls(message, status=status, code=code, details=details, headers=headers)
