import base64
import io
import json
import os
from datetime import datetime
from typing import Any, cast

import requests
from litellm import completion
from PIL import Image

from app import app
from app.config import MISTRAL_API_KEY
from app.util.pdf_render import is_pdf, render_pdf_pages_to_image

MISTRAL_OCR_URL = "https://api.mistral.ai/v1/ocr"

# Optional explicit override - "mistral" or "litellm". If unset, the provider
# is auto-detected: MISTRAL_API_KEY present -> dedicated Mistral OCR endpoint
# (the original, most accurate path, purpose-built for documents/receipts);
# otherwise VISION_LLM_MODEL -> generic vision-chat OCR via litellm, which
# supports any provider (OpenAI, OpenRouter, Ollama, and Mistral too via
# model="mistral/...") but generally reads receipts less reliably than
# Mistral's dedicated OCR model. The explicit override exists for the case
# where both env vars happen to be set and the admin wants a specific one.
OCR_PROVIDER = os.getenv("OCR_PROVIDER")

# Mirrors ingredient_parsing.py's LLM_MODEL/LLM_API_URL. Kept as separate vars
# from LLM_MODEL since the ingredient-parsing model doesn't need to support
# images and the two are configured independently.
VISION_LLM_MODEL = os.getenv("VISION_LLM_MODEL")
VISION_LLM_API_URL = os.getenv("VISION_LLM_API_URL")

_PROMPT = (
    "Du bist ein Kassenbon-Scanner. Analysiere das angehängte Bild eines "
    "Kassenbons/einer Quittung und extrahiere die Daten exakt gemäß dem "
    "vorgegebenen JSON-Schema. Antworte ausschließlich mit validem JSON, das "
    "dem Schema entspricht - kein Fließtext, keine Markdown-Codeblöcke. "
    "Abzüge wie Pfandrückgaben, Rabatte oder Gutscheine sind eigene Positionen "
    "mit negativem Preis - lass sie nicht weg."
)


class ReceiptScanServiceError(Exception):
    """Raised when the OCR provider itself is unreachable/erroring (network
    failure, timeout, rate limit, non-2xx) - as opposed to scanReceipt()
    returning None for a receipt whose content couldn't be extracted. Callers
    should surface this as a 502/503, not the 422 used for unreadable
    receipts."""


# Structured-output schema requested from whichever provider is active - both
# Mistral's dedicated OCR endpoint (`document_annotation_format`) and the
# litellm vision-chat path (`response_format`) accept the same OpenAI-style
# json_schema contract, so the annotation shape below is identical either way.
JSON_SCHEMA = {
    "name": "response_schema",
    "schema": {
        "properties": {
            "date": {
                "description": (
                    "Datum und ggf. Uhrzeit des Kassenbons im ISO-8601-Format "
                    "'YYYY-MM-DDTHH:MM:SS' (24-Stunden-Format), z.B. '2024-03-05T14:32:00'. "
                    "Falls keine Uhrzeit auf dem Beleg erkennbar ist, nur 'YYYY-MM-DD'. "
                    "Leerstring, falls kein Datum auf dem Beleg zu finden ist. "
                    "Wichtig: deutsche/europäische Kassenbons verwenden das Format "
                    "TT.MM.JJJJ (Tag.Monat.Jahr), NICHT MM/DD/JJJJ - '05.03.2024' ist "
                    "der 5. März 2024, nicht der 3. Mai."
                ),
                "type": "string",
            },
            "items": {
                "items": {
                    "properties": {
                        "anzahl": {
                            "description": "Nur Zahlen/Nummern mit Kommastellen",
                            "type": "string",
                        },
                        "artikel": {
                            "description": "Name des Artikels vom Zettel",
                            "type": "string",
                        },
                        "gesamtpreis": {
                            "description": "Gesamtpreis des Artikels (Anzahl * preis)",
                            "type": "string",
                        },
                        "preis": {
                            "description": "Preis pro Stück, kg, g",
                            "type": "string",
                        },
                        "wert": {
                            "enum": ["stk", "kg", "g", "ml", "l"],
                            "type": "string",
                        },
                        "warnung": {
                            "description": "Zeigt an, ob die OCR-Anzahl unsicher ist (z.B. 'Narzissen: OCR-Anzahl könnte falsch sein').",
                            "type": "string",
                        },
                    },
                    "required": [
                        "anzahl",
                        "artikel",
                        "gesamtpreis",
                        "preis",
                        "wert",
                        "warnung",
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


def _active_provider() -> str | None:
    """Resolves which OCR provider to use, or None if nothing usable is
    configured. See OCR_PROVIDER above for the selection/auto-detect rules."""
    provider = OCR_PROVIDER or (
        "mistral" if MISTRAL_API_KEY else ("litellm" if VISION_LLM_MODEL else None)
    )
    if provider == "mistral" and not MISTRAL_API_KEY:
        return None
    if provider == "litellm" and not VISION_LLM_MODEL:
        return None
    return provider


def is_configured() -> bool:
    return _active_provider() is not None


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
        name = raw["artikel"]
        quantity = _parse_float(raw["anzahl"])
        unit_price = _parse_float(raw["preis"])
        total_price = _parse_float(raw["gesamtpreis"])
        unit = raw["wert"]
        if quantity is None or unit_price is None or total_price is None:
            return None
        warnung = raw.get("warnung")
        return {
            "name": name,
            "quantity": quantity,
            "unit": unit,
            "unit_price": unit_price,
            "total_price": total_price,
            "warning": warnung or None,
        }
    except (KeyError, TypeError):
        return None


def _scan_with_mistral_ocr(image_bytes: bytes) -> dict[str, Any] | None:
    """Sends the image to Mistral's dedicated OCR endpoint (mistral-ocr-latest),
    which is purpose-built for documents/receipts and generally reads small
    print more reliably than a generic vision-chat model."""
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

    body = {
        "document": document,
        "model": "mistral-ocr-latest",
        "include_image_base64": False,
        "document_annotation_format": {
            "type": "json_schema",
            "json_schema": JSON_SCHEMA,
        },
    }

    try:
        res = requests.post(
            MISTRAL_OCR_URL,
            headers={
                "Authorization": f"Bearer {MISTRAL_API_KEY}",
                "Content-Type": "application/json",
            },
            json=body,
            timeout=30,
        )
    except requests.RequestException as e:
        app.logger.warning(f"Mistral OCR request failed: {e}")
        raise ReceiptScanServiceError from e

    if res.status_code != requests.codes.ok:
        app.logger.warning(
            f"Mistral OCR provider returned {res.status_code}: {res.text[:500]}"
        )
        raise ReceiptScanServiceError(f"OCR provider returned {res.status_code}")

    try:
        data = res.json()
        annotation = data["document_annotation"]
        if isinstance(annotation, str):
            annotation = json.loads(annotation)
        if not isinstance(annotation, dict):
            app.logger.warning("Mistral OCR response had no usable annotation")
            return None
    except (ValueError, KeyError, TypeError) as e:
        app.logger.warning(f"Failed to parse Mistral OCR response: {e}")
        return None
    return cast(dict[str, Any], annotation)


def _scan_with_litellm(image_bytes: bytes) -> dict[str, Any] | None:
    """Sends the image to a configurable vision-capable chat model via litellm
    - any provider litellm supports (OpenAI, OpenRouter, Ollama, and Mistral
    too via model="mistral/...")."""
    # Unlike Mistral's OCR endpoint, a vision-chat model only takes images -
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
            model=cast(str, VISION_LLM_MODEL),
            api_base=VISION_LLM_API_URL,
            # Only Mistral is routed with an explicit key here so the
            # existing MISTRAL_API_KEY(_FILE) config keeps working unchanged;
            # every other provider relies on litellm's own env var lookup
            # (OPENAI_API_KEY, OPENROUTER_API_KEY, ...), same as
            # ingredient_parsing.py already does.
            api_key=MISTRAL_API_KEY
            if cast(str, VISION_LLM_MODEL).startswith("mistral/")
            else None,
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
    Extracts structured data from a photo of a receipt using whichever OCR
    provider is configured (see OCR_PROVIDER/MISTRAL_API_KEY/VISION_LLM_MODEL
    above), and maps it into the item contract used by expense creation.

    Returns None when the receipt itself couldn't be read (missing/malformed
    data), including when no provider is configured at all. Raises
    ReceiptScanServiceError when the provider is unreachable or erroring
    (network failure, timeout, rate limit, non-2xx response) - the two are
    surfaced as different HTTP status codes by the caller.
    """
    provider = _active_provider()
    if provider is None:
        return None

    annotation = (
        _scan_with_mistral_ocr(image_bytes)
        if provider == "mistral"
        else _scan_with_litellm(image_bytes)
    )
    if annotation is None:
        return None

    return _build_result(annotation)
