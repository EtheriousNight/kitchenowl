import base64
import io
import json
import os
from datetime import datetime
from typing import Any, cast

from litellm import completion, ocr
from litellm.llms.base_llm.ocr.transformation import OCRResponse
from PIL import Image

from app import app
from app.config import OCR_API_KEY
from app.util.pdf_render import is_pdf, render_pdf_pages_to_image

# Workaround for an upstream litellm bug on Python 3.14 (litellm 1.93.0):
# OCRResponse declares `object: str = "ocr"` next to fields annotated
# `list[dict[str, object]]`. Under PEP 649 the annotations are evaluated after
# the class body has run, so `object` resolves to the class attribute "ocr"
# instead of the builtin, and pydantic reads it as a forward reference to an
# undefined type - which makes every litellm.ocr() call fail. Rebuilding the
# model with `ocr` bound to the builtin restores the intended annotation.
# Remove once litellm ships a fix.
OCRResponse.model_rebuild(_types_namespace={"ocr": object})

# The model receipts are read with - setting it is what enables the feature.
# Kept separate from ingredient_parsing.py's LLM_MODEL since that one doesn't
# need to handle images and the two are configured independently.
OCR_MODEL = os.getenv("OCR_MODEL")

# Which of litellm's two APIs the model above is called through, since they
# are not interchangeable:
#   "document" -> litellm.ocr(), the dedicated document/OCR endpoint. Only a
#                 few providers offer one (Mistral, Azure AI, Vertex AI), but
#                 they are purpose-built for receipts and read small print
#                 more reliably than a general-purpose model.
#   "vision"   -> litellm.completion(), a vision-capable chat model. Works
#                 with any provider litellm supports.
# Left unset it's guessed from the model name, which covers the OCR models
# offered today (mistral-ocr-latest, mistral-ocr-4-0, ...); set it explicitly
# when the guess is wrong.
OCR_MODE = os.getenv("OCR_MODE")

# Falls back to the ingredient-parsing base URL so a self-hosted gateway
# serving both only has to be configured once. Note that the fallback is a
# plain URL, not a credential: OCR_API_KEY never falls back to LLM_API_KEY,
# since that would hand one provider's key to another.
OCR_API_URL = os.getenv("OCR_API_URL") or os.getenv("LLM_API_URL")

_PROMPT = (
    "You are a receipt scanner. Analyse the attached image of a receipt and "
    "extract the data exactly according to the given JSON schema. Reply with "
    "valid JSON matching the schema only - no prose, no markdown code blocks. "
    "Deductions such as deposit returns, discounts or vouchers are separate "
    "line items with a negative price - do not leave them out."
)


class ReceiptScanServiceError(Exception):
    """Raised when the OCR provider itself is unreachable/erroring (network
    failure, timeout, rate limit, non-2xx) - as opposed to scanReceipt()
    returning None for a receipt whose content couldn't be extracted. Callers
    should surface this as a 502/503, not the 422 used for unreadable
    receipts."""


# Structured-output schema requested from whichever API is active - both the
# document/OCR endpoint (`document_annotation_format`) and the vision-chat
# path (`response_format`) accept the same OpenAI-style json_schema contract,
# so the annotation shape below is identical either way.
JSON_SCHEMA = {
    "name": "response_schema",
    "schema": {
        "properties": {
            "date": {
                "description": (
                    "Date and, if printed, time of the receipt in ISO 8601 format "
                    "'YYYY-MM-DDTHH:MM:SS' (24-hour clock), e.g. '2024-03-05T14:32:00'. "
                    "Only 'YYYY-MM-DD' if no time is readable on the receipt. "
                    "Empty string if no date can be found on the receipt. "
                    "Important: European receipts use the format DD.MM.YYYY "
                    "(day.month.year), NOT MM/DD/YYYY - '05.03.2024' is the "
                    "5th of March 2024, not the 3rd of May."
                ),
                "type": "string",
            },
            "items": {
                "items": {
                    "properties": {
                        "name": {
                            "description": "Name of the item as printed on the receipt",
                            "type": "string",
                        },
                        "quantity": {
                            "description": "Digits only, decimals allowed",
                            "type": "string",
                        },
                        "total_price": {
                            "description": "Total price of the item (quantity * unit_price)",
                            "type": "string",
                        },
                        "unit": {
                            "enum": ["stk", "kg", "g", "ml", "l"],
                            "type": "string",
                        },
                        "unit_price": {
                            "description": "Price per piece, kg, g",
                            "type": "string",
                        },
                        "warning": {
                            "description": "Indicates whether the OCR quantity is uncertain (e.g. 'Daffodils: OCR quantity might be wrong').",
                            "type": "string",
                        },
                    },
                    "required": [
                        "name",
                        "quantity",
                        "total_price",
                        "unit",
                        "unit_price",
                        "warning",
                    ],
                    "type": "object",
                },
                "type": "array",
            },
            "store": {
                "properties": {
                    "address": {"type": "string"},
                    "name": {"type": "string"},
                },
                "required": ["name", "address"],
                "type": "object",
            },
            "summary": {
                "properties": {
                    "total_amount": {"type": "string"},
                },
                "required": ["total_amount"],
                "type": "object",
            },
        },
        "required": ["date", "store", "items", "summary"],
        "type": "object",
    },
    "strict": True,
}

# Fallback formats for receipt dates that don't come back as valid ISO 8601,
# most common European layout first (day.month.year).
_DATE_FORMATS = (
    "%d.%m.%Y %H:%M:%S",
    "%d.%m.%Y %H:%M",
    "%d.%m.%Y",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d",
)


def _active_mode() -> str | None:
    """Resolves which litellm API to read receipts with, or None if nothing
    usable is configured. See OCR_MODEL/OCR_MODE above for the rules. An
    OCR_MODE that isn't one of the two known values is treated as a config
    error rather than silently guessed around."""
    if not OCR_MODEL:
        return None
    if OCR_MODE:
        return OCR_MODE if OCR_MODE in ("document", "vision") else None
    return "document" if "ocr" in OCR_MODEL.lower() else "vision"


def is_configured() -> bool:
    return _active_mode() is not None


def _image_mime_type(image_bytes: bytes) -> str:
    """Mime type for the data URL the providers are given. Guessing "jpeg" for
    a PNG/WebP upload makes some of them reject the request outright."""
    try:
        with Image.open(io.BytesIO(image_bytes)) as image:
            if image.format:
                return f"image/{image.format.lower()}"
    except Exception:
        pass
    return "image/jpeg"


def _parse_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(str(value).strip().replace(",", "."))
    except (ValueError, TypeError):
        return None


def _parse_datetime(value: Any) -> int | None:
    """Parses a receipt date/time string into epoch milliseconds (UTC).

    Printed receipts never carry timezone information. A naive value is read in
    the server's local zone, which is the closest stand-in for where the
    receipt was issued - treating it as UTC would push a late-evening purchase
    onto the following day for anyone east of Greenwich.
    """
    if not value or not isinstance(value, str):
        return None
    value = value.strip()
    if not value:
        return None

    dt = None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        for fmt in _DATE_FORMATS:
            try:
                dt = datetime.strptime(value, fmt)
                break
            except ValueError:
                continue

    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.astimezone()
    return int(dt.timestamp() * 1000)


def _mapItem(raw: dict[str, Any]) -> dict[str, Any] | None:
    try:
        name = raw["name"]
        quantity = _parse_float(raw["quantity"])
        unit_price = _parse_float(raw["unit_price"])
        total_price = _parse_float(raw["total_price"])
        unit = raw["unit"]
        if quantity is None or unit_price is None or total_price is None:
            return None
        return {
            "name": name,
            "quantity": quantity,
            "unit": unit,
            "unit_price": unit_price,
            "total_price": total_price,
            "warning": raw.get("warning") or None,
        }
    except (KeyError, TypeError):
        return None


def _scan_with_document_ocr(image_bytes: bytes) -> dict[str, Any] | None:
    """Sends the image to a dedicated document/OCR endpoint through litellm's
    ocr() API, which is purpose-built for documents/receipts and generally
    reads small print more reliably than a generic vision-chat model."""
    base64_data = base64.b64encode(image_bytes).decode("utf-8")

    # The OCR endpoint accepts both scanned photos and native PDF receipts,
    # but needs the right content type/mimetype for each - guessing "image"
    # for a PDF (or vice versa) makes the provider reject the request.
    document = (
        {
            "type": "document_url",
            "document_url": f"data:application/pdf;base64,{base64_data}",
        }
        if is_pdf(image_bytes)
        else {
            "type": "image_url",
            "image_url": (f"data:{_image_mime_type(image_bytes)};base64,{base64_data}"),
        }
    )

    try:
        response = ocr(
            model=cast(str, OCR_MODEL),
            document=document,
            api_base=OCR_API_URL,
            api_key=OCR_API_KEY,
            include_image_base64=False,
            document_annotation_format={
                "type": "json_schema",
                "json_schema": JSON_SCHEMA,
            },
            timeout=30,
        )
    except Exception as e:
        # Same reasoning as in _scan_with_vision_chat: litellm normalizes every
        # provider failure (timeout, rate limit, 5xx, auth) into its own
        # exception hierarchy, so any of them means "provider unavailable".
        app.logger.warning(f"Document OCR request failed: {e}")
        raise ReceiptScanServiceError from e

    try:
        annotation = cast(Any, response).document_annotation
        if isinstance(annotation, str):
            annotation = json.loads(annotation)
        if not isinstance(annotation, dict):
            app.logger.warning("Mistral OCR response had no usable annotation")
            return None
    except (ValueError, AttributeError, TypeError) as e:
        app.logger.warning(f"Failed to parse Mistral OCR response: {e}")
        return None
    return cast(dict[str, Any], annotation)


def _scan_with_vision_chat(image_bytes: bytes) -> dict[str, Any] | None:
    """Sends the image to a vision-capable chat model via litellm's
    completion() API - any provider litellm supports (OpenAI, OpenRouter,
    Ollama, Mistral, ...)."""
    # Unlike a document/OCR endpoint, a vision-chat model only takes images -
    # render PDF receipts to one first instead of sending PDF bytes labelled
    # as image/jpeg, which every provider rejects.
    if is_pdf(image_bytes):
        rendered = render_pdf_pages_to_image(image_bytes)
        if rendered is None:
            app.logger.warning("Could not render PDF receipt for the vision model")
            return None
        image_bytes = rendered

    base64_image = base64.b64encode(image_bytes).decode("utf-8")

    try:
        response = completion(
            model=cast(str, OCR_MODEL),
            api_base=OCR_API_URL,
            api_key=OCR_API_KEY,
            response_format={"type": "json_schema", "json_schema": JSON_SCHEMA},
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": _PROMPT},
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:{_image_mime_type(image_bytes)};base64,{base64_image}"
                            },
                        },
                    ],
                }
            ],
            timeout=30,
        )
    except Exception as e:
        # litellm normalizes provider errors (timeouts, rate limits, 5xx, auth
        # failures, ...) into its own broad exception hierarchy - catching
        # Exception here mirrors that "any provider failure is transient" intent.
        app.logger.warning(f"Receipt scanning LLM request failed: {e}")
        raise ReceiptScanServiceError from e

    try:
        content = response.choices[0].message.content
        annotation = json.loads(content)
        if not isinstance(annotation, dict):
            app.logger.warning("Receipt scanning LLM response had no usable JSON")
            return None
    except (ValueError, KeyError, TypeError, IndexError, AttributeError) as e:
        app.logger.warning(f"Failed to parse receipt scanning LLM response: {e}")
        return None
    return cast(dict[str, Any], annotation)


def _build_result(annotation: dict[str, Any]) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    for raw_item in annotation.get("items") or []:
        if not isinstance(raw_item, dict):
            continue
        mapped = _mapItem(cast(dict[str, Any], raw_item))
        if mapped is not None:
            items.append(mapped)

    store: dict[str, Any] = annotation.get("store") or {}
    store_name = store.get("name") or None
    store_address = store.get("address") or None

    summary: dict[str, Any] = annotation.get("summary") or {}
    amount = _parse_float(summary.get("total_amount"))
    if amount is None and items:
        amount = sum(item["total_price"] for item in items)

    # No mismatch flag here: the app compares the (editable) amount against the
    # item sum itself, so it stays correct after manual edits too.
    return {
        "items": items,
        "store_name": store_name,
        "store_address": store_address,
        "amount": amount,
        "date": _parse_datetime(annotation.get("date")),
        "raw_response": json.dumps(annotation, ensure_ascii=False, indent=2),
    }


def scanReceipt(image_bytes: bytes) -> dict[str, Any] | None:
    """
    Extracts structured data from a photo of a receipt using whichever model
    is configured (see OCR_MODEL/OCR_MODE above), and maps it into the item
    contract used by expense creation.

    Returns None when the receipt itself couldn't be read (missing/malformed
    data), including when no model is configured at all. Raises
    ReceiptScanServiceError when the provider is unreachable or erroring
    (network failure, timeout, rate limit, non-2xx response) - the two are
    surfaced as different HTTP status codes by the caller.
    """
    mode = _active_mode()
    if mode is None:
        return None

    annotation = (
        _scan_with_document_ocr(image_bytes)
        if mode == "document"
        else _scan_with_vision_chat(image_bytes)
    )
    if annotation is None:
        return None

    return _build_result(annotation)
