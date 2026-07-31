import pytest

from app.util.llm_json import AIError, call_with_schema_fallback, parse_llm_json

SCHEMA = {"type": "json_schema"}


class ProviderError(Exception):
    def __init__(self, status_code):
        super().__init__(f"provider said {status_code}")
        self.status_code = status_code


class ConnectionTimeoutError(Exception):
    pass


def test_parses_plain_json():
    assert parse_llm_json('[{"a": 1}]') == [{"a": 1}]


def test_strips_json_labeled_code_fence():
    assert parse_llm_json('```json\n[{"a": 1}]\n```') == [{"a": 1}]


def test_strips_unlabeled_code_fence():
    assert parse_llm_json('```\n{"a": 1}\n```') == {"a": 1}


def test_strips_code_fence_without_surrounding_newlines():
    assert parse_llm_json('```json[{"a": 1}]```') == [{"a": 1}]


def test_raises_for_non_json_content():
    with pytest.raises(ValueError):
        parse_llm_json("not json at all")


def test_fallback_uses_schema_result_when_usable():
    calls = []

    def call(response_format):
        calls.append(response_format)
        return "result"

    assert call_with_schema_fallback("Test", SCHEMA, call) == "result"
    assert calls == [SCHEMA]


def test_fallback_retries_prompt_only_for_unusable_schema_result():
    calls = []

    def call(response_format):
        calls.append(response_format)
        return None if response_format else "result"

    assert call_with_schema_fallback("Test", SCHEMA, call) == "result"
    assert calls == [SCHEMA, None]


def test_fallback_retries_prompt_only_when_schema_call_raises():
    calls = []

    def call(response_format):
        calls.append(response_format)
        if response_format:
            raise ValueError("response_format not supported")
        return "result"

    assert call_with_schema_fallback("Test", SCHEMA, call) == "result"
    assert calls == [SCHEMA, None]


def test_fallback_raises_unknown_ai_error_when_both_attempts_fail():
    def call(response_format):
        raise ValueError("boom")

    with pytest.raises(AIError) as excinfo:
        call_with_schema_fallback("Test", SCHEMA, call)
    assert excinfo.value.reason == "unknown"


@pytest.mark.parametrize(
    "error,reason",
    [
        (ProviderError(401), "auth"),
        (ProviderError(403), "auth"),
        (ProviderError(402), "credits"),
        (ProviderError(429), "rate_limit"),
        (ProviderError(503), "unavailable"),
        (ConnectionTimeoutError(), "unavailable"),
    ],
)
def test_fallback_raises_ai_error_for_provider_failures(error, reason):
    calls = []

    def call(response_format):
        calls.append(response_format)
        raise error

    with pytest.raises(AIError) as excinfo:
        call_with_schema_fallback("Test", SCHEMA, call)
    assert excinfo.value.reason == reason
    # no point retrying prompt-only against a provider that is refusing
    assert calls == [SCHEMA]


def test_fallback_raises_ai_error_when_only_the_retry_fails():
    def call(response_format):
        if response_format:
            raise ValueError("response_format not supported")
        raise ProviderError(402)

    with pytest.raises(AIError) as excinfo:
        call_with_schema_fallback("Test", SCHEMA, call)
    assert excinfo.value.reason == "credits"


def test_fallback_treats_invalid_json_as_unusable_not_as_outage():
    def call(response_format):
        return parse_llm_json("not json at all")

    assert call_with_schema_fallback("Test", SCHEMA, call) is None


def test_fallback_keeps_falsy_but_usable_schema_result():
    """An empty list is a valid parse result - only None means "unusable"."""

    def call(response_format):
        return [] if response_format else ["fallback"]

    assert call_with_schema_fallback("Test", SCHEMA, call) == []
