"""The official Python SDK for SocialMCP: post and schedule to X, LinkedIn and more from your code.

```python
from socialmcp import SocialMCP

social = SocialMCP()  # reads SOCIALMCP_API_KEY
social.posts.create(text="Shipped dark mode today 🌙", networks=["x", "linkedin"])
```
"""

from . import types
from ._client import DEFAULT_BASE_URL, DEFAULT_MAX_RETRIES, DEFAULT_TIMEOUT, AsyncSocialMCP, SocialMCP
from ._exceptions import (
    APIConnectionError,
    APIError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    ConflictError,
    GoneError,
    InternalServerError,
    NotFoundError,
    PayloadTooLargeError,
    PermissionDeniedError,
    RateLimitError,
    SocialMCPError,
    UnprocessableEntityError,
    UnsupportedMediaTypeError,
)
from ._files import FileInput
from ._utils import NOT_GIVEN, DateInput, NotGiven
from ._version import __version__

__all__ = [
    "DEFAULT_BASE_URL",
    "DEFAULT_MAX_RETRIES",
    "DEFAULT_TIMEOUT",
    "NOT_GIVEN",
    "APIConnectionError",
    "APIError",
    "APITimeoutError",
    "AsyncSocialMCP",
    "AuthenticationError",
    "BadRequestError",
    "ConflictError",
    "DateInput",
    "FileInput",
    "GoneError",
    "InternalServerError",
    "NotFoundError",
    "NotGiven",
    "PayloadTooLargeError",
    "PermissionDeniedError",
    "RateLimitError",
    "SocialMCP",
    "SocialMCPError",
    "UnprocessableEntityError",
    "UnsupportedMediaTypeError",
    "__version__",
    "types",
]
