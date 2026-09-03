"""Selective retry behaviour, error classification and safe metadata."""

from __future__ import annotations

import pytest

from product_generator.openai_client import (
    ApiResult,
    ErrorCategory,
    OpenAIClient,
    backoff_delay,
    classify_error,
    estimate_cost_usd,
    extract_usage,
    is_retryable,
    retry_after_seconds,
)


class Transient(Exception):
    """Stands in for a 503; carries a retryable status code."""

    status_code = 503


class RateLimited(Exception):
    status_code = 429

    def __init__(self, retry_after=None):
        super().__init__("rate limited")
        if retry_after is not None:
            self.response = type("R", (), {"headers": {"retry-after": str(retry_after)}})()


class AuthFailure(Exception):
    status_code = 401


class BadRequest(Exception):
    status_code = 400


class NotFound(Exception):
    """An unknown model name surfaces as a 404."""

    status_code = 404


def make_client(transport, **kwargs):
    delays: list[float] = []
    client = OpenAIClient(
        client=transport,
        sleep=delays.append,
        clock=iter_clock(),
        jitter=lambda: 1.0,
        backoff_seconds=1.0,
        **kwargs,
    )
    return client, delays


def iter_clock():
    state = {"now": 0.0}

    def clock():
        value = state["now"]
        state["now"] += 0.5
        return value

    return clock


class TestClassification:
    @pytest.mark.parametrize(
        "error,expected",
        [
            (RateLimited(), ErrorCategory.RATE_LIMIT),
            (Transient(), ErrorCategory.SERVER_ERROR),
            (AuthFailure(), ErrorCategory.AUTHENTICATION),
            (BadRequest(), ErrorCategory.INVALID_REQUEST),
            (NotFound(), ErrorCategory.NOT_FOUND),
            (TimeoutError("slow"), ErrorCategory.TIMEOUT),
            (ConnectionError("down"), ErrorCategory.CONNECTION),
            (ValueError("who knows"), ErrorCategory.UNKNOWN),
        ],
    )
    def test_error_categories(self, error, expected):
        assert classify_error(error) is expected

    @pytest.mark.parametrize(
        "error", [RateLimited(), Transient(), TimeoutError(), ConnectionError()]
    )
    def test_transient_errors_are_retryable(self, error):
        assert is_retryable(error) is True

    @pytest.mark.parametrize("error", [AuthFailure(), BadRequest(), NotFound()])
    def test_permanent_errors_are_not_retryable(self, error):
        assert is_retryable(error) is False

    def test_real_sdk_exception_types_classify(self):
        openai = pytest.importorskip("openai")
        assert classify_error(openai.APITimeoutError.__new__(openai.APITimeoutError)) is (
            ErrorCategory.TIMEOUT
        )


class TestBackoff:
    def test_grows_exponentially(self):
        delays = [backoff_delay(n, base=1.0, jitter=lambda: 1.0) for n in (1, 2, 3)]
        assert delays == [1.0, 2.0, 4.0]

    def test_is_capped(self):
        assert backoff_delay(20, base=1.0, jitter=lambda: 1.0) == 30.0

    def test_jitter_reduces_the_delay(self):
        assert backoff_delay(3, base=1.0, jitter=lambda: 0.5) == 2.0

    def test_reads_retry_after_header(self):
        assert retry_after_seconds(RateLimited(retry_after=7)) == 7.0

    def test_missing_header_yields_none(self):
        assert retry_after_seconds(Transient()) is None

    def test_unparseable_header_yields_none(self):
        assert retry_after_seconds(RateLimited(retry_after="soon")) is None


class TestRetryBehaviour:
    def test_retries_transient_failure_then_succeeds(self, fake_transport):
        fake_transport.failures = [Transient(), Transient()]
        client, delays = make_client(fake_transport, max_retries=3)
        result = client.create_chat_completion([{"role": "user", "content": "hi"}])
        assert result.succeeded
        assert result.attempts == 3
        assert delays == [1.0, 2.0]

    def test_does_not_retry_authentication_failure(self, fake_transport):
        fake_transport.failures = [AuthFailure(), AuthFailure(), AuthFailure()]
        client, delays = make_client(fake_transport, max_retries=3)
        result = client.create_chat_completion([])
        assert result.status == "error"
        assert result.attempts == 1
        assert result.error_category is ErrorCategory.AUTHENTICATION
        assert delays == []
        assert len(fake_transport.calls) == 1

    def test_does_not_retry_invalid_request(self, fake_transport):
        fake_transport.failures = [BadRequest()] * 3
        client, delays = make_client(fake_transport, max_retries=3)
        result = client.create_chat_completion([])
        assert result.attempts == 1 and delays == []

    def test_does_not_retry_unknown_model(self, fake_transport):
        fake_transport.failures = [NotFound()] * 3
        client, _ = make_client(fake_transport, max_retries=3)
        assert client.create_chat_completion([]).error_category is ErrorCategory.NOT_FOUND

    def test_gives_up_after_max_retries(self, fake_transport):
        fake_transport.failures = [Transient()] * 5
        client, delays = make_client(fake_transport, max_retries=3)
        result = client.create_chat_completion([])
        assert result.status == "error"
        assert result.attempts == 3
        assert len(delays) == 2  # no sleep after the final attempt

    def test_retry_after_header_overrides_backoff(self, fake_transport):
        fake_transport.failures = [RateLimited(retry_after=9)]
        client, delays = make_client(fake_transport, max_retries=2)
        assert client.create_chat_completion([]).succeeded
        assert delays == [9.0]

    def test_max_retries_is_floored_at_one(self, fake_transport):
        client = OpenAIClient(client=fake_transport, max_retries=0)
        assert client.max_retries == 1


class TestResultMetadata:
    def test_success_metadata_is_safe_and_complete(self, fake_transport):
        client, _ = make_client(fake_transport)
        result = client.create_chat_completion([])
        metadata = result.metadata()
        assert metadata["status"] == "success"
        assert metadata["model"] == "gpt-4o"
        assert metadata["attempts"] == 1
        assert metadata["latency_seconds"] >= 0
        assert metadata["usage_available"] is True
        assert metadata["cost_available"] is True
        # Nothing prompt- or image-shaped is present.
        assert "messages" not in metadata and "response" not in metadata

    def test_failure_metadata_records_category(self, fake_transport):
        fake_transport.failures = [AuthFailure()]
        client, _ = make_client(fake_transport, max_retries=1)
        metadata = client.create_chat_completion([]).metadata()
        assert metadata["status"] == "error"
        assert metadata["error_category"] == "authentication"

    def test_usage_is_extracted_from_dict_and_object(self, fake_transport):
        assert extract_usage({"usage": {"total_tokens": 5}}) == {"total_tokens": 5}
        response = fake_transport.chat.completions.create(messages=[])
        assert extract_usage(response)["total_tokens"] == 1520

    def test_missing_usage_is_reported_as_unavailable(self):
        assert extract_usage({"choices": []}) is None
        assert ApiResult(status="success").metadata()["usage_available"] is False

    def test_cost_estimate_for_known_model(self):
        cost = estimate_cost_usd("gpt-4o", {"prompt_tokens": 1000, "completion_tokens": 1000})
        assert cost == pytest.approx(0.0125)

    def test_cost_unavailable_for_unknown_model(self):
        assert estimate_cost_usd("some-future-model", {"prompt_tokens": 10}) is None

    def test_cost_unavailable_without_usage(self):
        assert estimate_cost_usd("gpt-4o", None) is None


class TestRealSdkExceptionMapping:
    """Every SDK exception type the wrapper claims to classify, verified.

    Instances are constructed without calling __init__, since the real classes
    require live request/response objects. This still exercises the isinstance
    dispatch, which is what the classifier relies on.
    """

    @pytest.mark.parametrize(
        "sdk_name,expected,retryable",
        [
            ("RateLimitError", ErrorCategory.RATE_LIMIT, True),
            ("APITimeoutError", ErrorCategory.TIMEOUT, True),
            ("APIConnectionError", ErrorCategory.CONNECTION, True),
            ("InternalServerError", ErrorCategory.SERVER_ERROR, True),
            ("AuthenticationError", ErrorCategory.AUTHENTICATION, False),
            ("PermissionDeniedError", ErrorCategory.PERMISSION_DENIED, False),
            ("NotFoundError", ErrorCategory.NOT_FOUND, False),
            ("BadRequestError", ErrorCategory.INVALID_REQUEST, False),
            ("UnprocessableEntityError", ErrorCategory.INVALID_REQUEST, False),
        ],
    )
    def test_sdk_types_map_to_the_documented_category(self, sdk_name, expected, retryable):
        openai = pytest.importorskip("openai")
        cls = getattr(openai, sdk_name)
        error = cls.__new__(cls)
        assert classify_error(error) is expected
        assert is_retryable(error) is retryable


class TestNameBasedFallback:
    """Non-SDK transports still classify sensibly, by exception name."""

    @pytest.mark.parametrize(
        "name,expected",
        [
            ("MyRateLimitError", ErrorCategory.RATE_LIMIT),
            ("ReadTimeoutFailure", ErrorCategory.TIMEOUT),
            ("ConnectionResetProblem", ErrorCategory.CONNECTION),
            ("AuthenticationRejected", ErrorCategory.AUTHENTICATION),
            ("InternalServerFault", ErrorCategory.SERVER_ERROR),
            ("ServiceUnavailableFault", ErrorCategory.SERVER_ERROR),
            ("InvalidRequestProblem", ErrorCategory.INVALID_REQUEST),
            ("BadRequestProblem", ErrorCategory.INVALID_REQUEST),
        ],
    )
    def test_name_fallback(self, name, expected):
        error = type(name, (Exception,), {})()
        assert classify_error(error) is expected

    @pytest.mark.parametrize(
        "status,expected",
        [
            (429, ErrorCategory.RATE_LIMIT),
            (401, ErrorCategory.AUTHENTICATION),
            (403, ErrorCategory.AUTHENTICATION),
            (404, ErrorCategory.NOT_FOUND),
            (422, ErrorCategory.INVALID_REQUEST),
            (500, ErrorCategory.SERVER_ERROR),
            (503, ErrorCategory.SERVER_ERROR),
        ],
    )
    def test_status_code_fallback(self, status, expected):
        error = type("HttpError", (Exception,), {"status_code": status})()
        assert classify_error(error) is expected


class TestRetryAfterEdgeCases:
    def test_response_without_headers_yields_none(self):
        error = Exception()
        error.response = type("R", (), {})()
        assert retry_after_seconds(error) is None

    def test_absent_header_key_yields_none(self):
        error = Exception()
        error.response = type("R", (), {"headers": {}})()
        assert retry_after_seconds(error) is None

    def test_negative_header_is_ignored(self):
        assert retry_after_seconds(RateLimited(retry_after=-5)) is None

    def test_capitalised_header_is_read(self):
        error = Exception()
        error.response = type("R", (), {"headers": {"Retry-After": "3"}})()
        assert retry_after_seconds(error) == 3.0


class TestBuildOpenAIClient:
    def test_builds_a_wrapper_and_disables_sdk_level_retries(self, monkeypatch):
        """Retries are this module's responsibility, so the SDK's must be off."""
        from product_generator import openai_client as module

        captured = {}

        class FakeSDK:
            def __init__(self, api_key, max_retries):
                captured["api_key"] = api_key
                captured["max_retries"] = max_retries

        monkeypatch.setattr("openai.OpenAI", FakeSDK)
        client = module.build_openai_client(
            api_key="sk-test-not-a-real-key", model="gpt-4o-mini", max_retries=5, timeout=12.0
        )
        assert captured["max_retries"] == 0
        assert client.model == "gpt-4o-mini"
        assert client.max_retries == 5
        assert client.timeout == 12.0


class TestTimeoutIsForwarded:
    def test_configured_timeout_reaches_the_transport(self, fake_transport):
        client = OpenAIClient(client=fake_transport, timeout=42.0, sleep=lambda _s: None)
        client.create_chat_completion([{"role": "user", "content": "x"}])
        assert fake_transport.calls[0]["timeout"] == 42.0

    def test_model_argument_overrides_the_default(self, fake_transport):
        client = OpenAIClient(client=fake_transport, sleep=lambda _s: None)
        result = client.create_chat_completion([], model="gpt-4o-mini")
        assert fake_transport.calls[0]["model"] == "gpt-4o-mini"
        assert result.model == "gpt-4o-mini"
