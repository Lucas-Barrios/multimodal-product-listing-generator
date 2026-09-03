"""OpenAI integration: selective retries, safe metadata, injectable transport.

Design notes
------------
* The concrete SDK client is injected, so every path is testable with a fake.
* Retries are *selective*: only transient failures are retried. Authentication
  errors, bad requests and unknown models fail immediately -- retrying them
  wastes time and money and never succeeds.
* Nothing sensitive is logged. Outgoing payloads are described only by the
  counts and sizes produced by :func:`logging_utils.safe_message_summary`.
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from .logging_utils import get_logger, safe_message_summary

logger = get_logger()

DEFAULT_MODEL = "gpt-4o"
DEFAULT_MAX_TOKENS = 1000
DEFAULT_MAX_RETRIES = 3
DEFAULT_TIMEOUT = 60.0
DEFAULT_BACKOFF_SECONDS = 1.0
MAX_BACKOFF_SECONDS = 30.0

# USD per 1M tokens. Illustrative published list prices used to estimate cost;
# they are not billing data. Unknown models yield an unavailable cost estimate.
MODEL_PRICING_PER_MTOK: dict[str, tuple[float, float]] = {
    "gpt-4o": (2.50, 10.00),
    "gpt-4o-mini": (0.15, 0.60),
}


class ErrorCategory(StrEnum):
    """Why a request failed, and therefore whether retrying can help."""

    RATE_LIMIT = "rate_limit"
    TIMEOUT = "timeout"
    CONNECTION = "connection"
    SERVER_ERROR = "server_error"
    AUTHENTICATION = "authentication"
    INVALID_REQUEST = "invalid_request"
    NOT_FOUND = "not_found"
    PERMISSION_DENIED = "permission_denied"
    UNKNOWN = "unknown"


# Only these categories are retried.
TRANSIENT_CATEGORIES = frozenset(
    {
        ErrorCategory.RATE_LIMIT,
        ErrorCategory.TIMEOUT,
        ErrorCategory.CONNECTION,
        ErrorCategory.SERVER_ERROR,
    }
)


def _openai_errors() -> dict[str, type[BaseException]]:
    """Look up SDK exception classes without importing at module scope."""
    try:
        import openai
    except ImportError:  # pragma: no cover - openai is a declared dependency
        return {}
    names = (
        "RateLimitError",
        "APITimeoutError",
        "APIConnectionError",
        "InternalServerError",
        "AuthenticationError",
        "PermissionDeniedError",
        "NotFoundError",
        "BadRequestError",
        "UnprocessableEntityError",
        "APIStatusError",
    )
    return {name: getattr(openai, name) for name in names if hasattr(openai, name)}


def classify_error(error: BaseException) -> ErrorCategory:
    """Map an exception onto a retry decision.

    Classification is by SDK exception type first, then by HTTP status code,
    then by a conservative name-based fallback so that fakes used in tests and
    non-SDK transports classify correctly too.
    """
    errors = _openai_errors()

    def is_a(name: str) -> bool:
        cls = errors.get(name)
        return cls is not None and isinstance(error, cls)

    if is_a("RateLimitError"):
        return ErrorCategory.RATE_LIMIT
    if is_a("APITimeoutError"):
        return ErrorCategory.TIMEOUT
    if is_a("APIConnectionError"):
        return ErrorCategory.CONNECTION
    if is_a("InternalServerError"):
        return ErrorCategory.SERVER_ERROR
    if is_a("AuthenticationError"):
        return ErrorCategory.AUTHENTICATION
    if is_a("PermissionDeniedError"):
        return ErrorCategory.PERMISSION_DENIED
    if is_a("NotFoundError"):
        return ErrorCategory.NOT_FOUND
    if is_a("BadRequestError") or is_a("UnprocessableEntityError"):
        return ErrorCategory.INVALID_REQUEST

    status = getattr(error, "status_code", None)
    if isinstance(status, int):
        if status == 429:
            return ErrorCategory.RATE_LIMIT
        if status in (401, 403):
            return ErrorCategory.AUTHENTICATION
        if status == 404:
            return ErrorCategory.NOT_FOUND
        if 400 <= status < 500:
            return ErrorCategory.INVALID_REQUEST
        if status >= 500:
            return ErrorCategory.SERVER_ERROR

    if isinstance(error, TimeoutError):
        return ErrorCategory.TIMEOUT
    if isinstance(error, ConnectionError):
        return ErrorCategory.CONNECTION

    name = type(error).__name__
    if "RateLimit" in name:
        return ErrorCategory.RATE_LIMIT
    if "Timeout" in name:
        return ErrorCategory.TIMEOUT
    if "Connection" in name:
        return ErrorCategory.CONNECTION
    if "Authentication" in name:
        return ErrorCategory.AUTHENTICATION
    if "InternalServer" in name or "ServiceUnavailable" in name:
        return ErrorCategory.SERVER_ERROR
    if "BadRequest" in name or "InvalidRequest" in name:
        return ErrorCategory.INVALID_REQUEST

    return ErrorCategory.UNKNOWN


def is_retryable(error: BaseException) -> bool:
    """True only for transient failures where a retry can plausibly succeed."""
    return classify_error(error) in TRANSIENT_CATEGORIES


def retry_after_seconds(error: BaseException) -> float | None:
    """Read a server-supplied ``Retry-After`` hint, if the error carries one."""
    response = getattr(error, "response", None)
    headers = getattr(response, "headers", None)
    if headers is None:
        return None
    try:
        value = headers.get("retry-after") or headers.get("Retry-After")
    except AttributeError:  # pragma: no cover - defensive
        return None
    if value is None:
        return None
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return None
    return seconds if seconds >= 0 else None


def backoff_delay(
    attempt: int,
    base: float = DEFAULT_BACKOFF_SECONDS,
    jitter: Callable[[], float] = random.random,
) -> float:
    """Exponential backoff with full jitter, capped at :data:`MAX_BACKOFF_SECONDS`."""
    ceiling = min(base * (2 ** (attempt - 1)), MAX_BACKOFF_SECONDS)
    return ceiling * jitter()


def estimate_cost_usd(model: str, usage: dict[str, int] | None) -> float | None:
    """Estimate request cost, or ``None`` when it cannot be determined."""
    if not usage:
        return None
    pricing = MODEL_PRICING_PER_MTOK.get(model)
    if pricing is None:
        return None
    prompt_rate, completion_rate = pricing
    prompt_tokens = usage.get("prompt_tokens") or 0
    completion_tokens = usage.get("completion_tokens") or 0
    cost = (prompt_tokens * prompt_rate + completion_tokens * completion_rate) / 1e6
    return round(cost, 6)


def extract_usage(response: Any) -> dict[str, int] | None:
    """Read token usage from a response, returning ``None`` when unavailable."""
    usage = (
        response.get("usage") if isinstance(response, dict) else getattr(response, "usage", None)
    )
    if usage is None:
        return None

    def read(field: str) -> int | None:
        value = usage.get(field) if isinstance(usage, dict) else getattr(usage, field, None)
        return value if isinstance(value, int) else None

    fields = {name: read(name) for name in ("prompt_tokens", "completion_tokens", "total_tokens")}
    present = {name: value for name, value in fields.items() if value is not None}
    return present or None


@dataclass(frozen=True)
class ApiResult:
    """The structured outcome of one API call, success or failure.

    ``metadata`` only ever holds values that are safe to log.
    """

    status: str
    response: Any = None
    error: str | None = None
    error_category: ErrorCategory | None = None
    attempts: int = 0
    latency_seconds: float = 0.0
    model: str = ""
    usage: dict[str, int] | None = None
    estimated_cost_usd: float | None = None

    @property
    def succeeded(self) -> bool:
        return self.status == "success"

    def metadata(self) -> dict[str, Any]:
        """Safe metadata for logs, summaries and evaluation reports."""
        return {
            "status": self.status,
            "model": self.model,
            "attempts": self.attempts,
            "latency_seconds": round(self.latency_seconds, 3),
            "error_category": (self.error_category.value if self.error_category else None),
            "usage": self.usage,
            "usage_available": self.usage is not None,
            "estimated_cost_usd": self.estimated_cost_usd,
            "cost_available": self.estimated_cost_usd is not None,
        }


@dataclass
class OpenAIClient:
    """A thin, retry-aware wrapper around a chat-completions transport."""

    client: Any
    model: str = DEFAULT_MODEL
    max_tokens: int = DEFAULT_MAX_TOKENS
    max_retries: int = DEFAULT_MAX_RETRIES
    timeout: float = DEFAULT_TIMEOUT
    backoff_seconds: float = DEFAULT_BACKOFF_SECONDS
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.monotonic
    jitter: Callable[[], float] = field(default=random.random)

    def __post_init__(self) -> None:
        self.max_retries = max(1, int(self.max_retries))

    def create_chat_completion(
        self, messages: list[dict[str, Any]], model: str | None = None
    ) -> ApiResult:
        """Send a chat completion, retrying only transient failures."""
        model = model or self.model
        started = self.clock()
        last_error: BaseException | None = None
        category = ErrorCategory.UNKNOWN

        logger.debug(
            "request payload summary: model=%s %s",
            model,
            safe_message_summary(messages),
        )

        for attempt in range(1, self.max_retries + 1):
            try:
                response = self.client.chat.completions.create(
                    model=model,
                    max_tokens=self.max_tokens,
                    messages=messages,
                    timeout=self.timeout,
                )
            except Exception as error:  # noqa: BLE001 - classified below
                last_error = error
                category = classify_error(error)
                retryable = category in TRANSIENT_CATEGORIES
                logger.warning(
                    "request failed: model=%s attempt=%s/%s category=%s retryable=%s",
                    model,
                    attempt,
                    self.max_retries,
                    category.value,
                    retryable,
                )

                if not retryable or attempt == self.max_retries:
                    break

                hinted = retry_after_seconds(error)
                delay = (
                    hinted
                    if hinted is not None
                    else backoff_delay(attempt, self.backoff_seconds, self.jitter)
                )
                logger.info(
                    "retrying in %.2fs: model=%s next_attempt=%s",
                    delay,
                    model,
                    attempt + 1,
                )
                self.sleep(delay)
                continue

            latency = self.clock() - started
            usage = extract_usage(response)
            result = ApiResult(
                status="success",
                response=response,
                attempts=attempt,
                latency_seconds=latency,
                model=model,
                usage=usage,
                estimated_cost_usd=estimate_cost_usd(model, usage),
            )
            logger.info("request succeeded: %s", result.metadata())
            return result

        attempts = attempt
        result = ApiResult(
            status="error",
            error=str(last_error),
            error_category=category,
            attempts=attempts,
            latency_seconds=self.clock() - started,
            model=model,
        )
        logger.error("request failed permanently: %s", result.metadata())
        return result


def build_openai_client(
    api_key: str,
    model: str = DEFAULT_MODEL,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    max_retries: int = DEFAULT_MAX_RETRIES,
    timeout: float = DEFAULT_TIMEOUT,
) -> OpenAIClient:
    """Build a live client. Retries are handled here, so the SDK's are disabled."""
    from openai import OpenAI

    return OpenAIClient(
        client=OpenAI(api_key=api_key, max_retries=0),
        model=model,
        max_tokens=max_tokens,
        max_retries=max_retries,
        timeout=timeout,
    )
