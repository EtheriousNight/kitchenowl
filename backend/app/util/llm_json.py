import json
import re
from collections.abc import Callable
from typing import Any

_CODE_FENCE = re.compile(r"^```(?:json)?\s*\n?(.*?)\n?```$", re.DOTALL)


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
    """
    try:
        result = call(response_format)
        if result is not None:
            return result
        print(
            f"{label}: model returned no usable result under the enforced JSON "
            "schema, falling back to prompt-only parsing"
        )
    except Exception as e:
        print(
            f"{label}: enforced JSON schema request failed ({e}), "
            "falling back to prompt-only parsing"
        )

    try:
        return call(None)
    except Exception:
        return None
