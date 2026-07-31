import json
import re
from collections.abc import Callable
from typing import Any

from app.config import app

_CODE_FENCE = re.compile(r"^```(?:json)?\s*\n?(.*?)\n?```$", re.DOTALL)


class AIError(Exception):
    """The AI provider itself could not serve the request (down, out of
    credits, rate limited, ...) as opposed to answering with something
    unusable. `reason` is a stable, translatable key for the frontend.
    """

    def __init__(self, reason: str, original: Exception):
        super().__init__(f"{reason}: {original}")
        self.reason = reason


def _reason_for(e: Exception) -> str:
    status = getattr(e, "status_code", None)
    if status in (401, 403):
        return "auth"
    if status == 402:
        return "credits"
    if status == 429:
        return "rate_limit"
    if isinstance(status, int) and status >= 500:
        return "unavailable"
    if "Timeout" in type(e).__name__ or "Connection" in type(e).__name__:
        return "unavailable"
    return "unknown"


def parse_llm_json(content: str) -> Any:
    """Parses a JSON response from an LLM. Some models wrap their output in a
    markdown code fence (```json ... ``` or ``` ... ```) despite being asked
    for raw JSON, so that's stripped first if present.
    """
    stripped = content.strip()
    match = _CODE_FENCE.match(stripped)
    if match:
        stripped = match.group(1).strip()

    return json.loads(stripped)


def call_with_schema_fallback[T](
    label: str,
    response_format: dict[str, Any],
    call: Callable[[dict[str, Any] | None], T | None],
) -> T | None:
    """Runs an LLM call with an enforced JSON schema and retries it prompt-only
    if that didn't produce a usable result, since not every model/provider
    honors response_format. `call` gets the response_format to use (None for
    the prompt-only attempt) and must return None for a response it cannot
    use, so both attempts are validated the same way. Falling back is logged
    to make the model's behaviour traceable.

    Returns None if the model answered with something unusable, and raises
    [AIError] if the provider could not serve the request at all, so callers
    can tell "the AI didn't understand this" from "the AI is unreachable".
    """
    try:
        result = call(response_format)
        if result is not None:
            return result
        app.logger.warning(
            f"{label}: model returned no usable result under the enforced JSON "
            "schema, falling back to prompt-only parsing"
        )
    except json.JSONDecodeError:
        app.logger.warning(
            f"{label}: enforced JSON schema response was not valid JSON, "
            "falling back to prompt-only parsing"
        )
    except Exception as e:
        reason = _reason_for(e)
        if reason != "unknown":
            # the provider itself is refusing - retrying prompt-only would
            # only burn another doomed request
            raise AIError(reason, e) from e
        app.logger.warning(
            f"{label}: enforced JSON schema request failed ({e}), "
            "falling back to prompt-only parsing"
        )

    try:
        return call(None)
    except json.JSONDecodeError:
        app.logger.warning(f"{label}: prompt-only response was not valid JSON either")
        return None
    except Exception as e:
        raise AIError(_reason_for(e), e) from e
