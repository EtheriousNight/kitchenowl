import base64
import io
import json
from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image

from app.service import receipt_scanning


def _epoch_ms(*args) -> int:
    """A receipt prints no timezone, so a naive value is read in the server's
    local zone - which is exactly what a naive datetime.timestamp() does."""
    return int(datetime(*args).timestamp() * 1000)  # noqa: DTZ001


@pytest.mark.parametrize(
    "value,expected",
    [
        (None, None),
        ("", None),
        ("   ", None),
        ("not a date", None),
        ("2024-03-05T14:32:00", _epoch_ms(2024, 3, 5, 14, 32, 0)),
        ("2024-03-05", _epoch_ms(2024, 3, 5)),
        # European day.month.year layout must win over month/day guessing.
        ("05.03.2024 14:32:00", _epoch_ms(2024, 3, 5, 14, 32, 0)),
        ("05.03.2024 14:32", _epoch_ms(2024, 3, 5, 14, 32, 0)),
        ("05.03.2024", _epoch_ms(2024, 3, 5)),
    ],
)
def test_parse_datetime(value, expected):
    assert receipt_scanning._parse_datetime(value) == expected


def _annotation(**overrides) -> dict:
    base = {
        "date": "05.03.2024 14:32",
        "store": {
            "name": "Test Store",
            "address": "Musterstraße 1, 12345 Musterstadt",
            "phone": "",
            "currency": "EUR",
        },
        "items": [
            {
                "name": "Milch",
                "quantity": "2",
                "unit_price": "1,5",
                "total_price": "3,0",
                "unit": "stk",
                "warning": "",
            }
        ],
        "summary": {"total_items": "1", "total_amount": "3,0"},
        "payment": {"method": "card", "amount": "3,0", "transaction_details": ""},
    }
    base.update(overrides)
    return base


def _mock_completion_response(annotation: dict) -> MagicMock:
    mock = MagicMock()
    mock.choices = [MagicMock(message=MagicMock(content=json.dumps(annotation)))]
    return mock


def _mock_ocr_response(annotation: dict) -> MagicMock:
    mock = MagicMock()
    mock.document_annotation = json.dumps(annotation)
    return mock


def _use_vision_chat(monkeypatch, model="mistral/pixtral-large-latest"):
    """Pins the vision-chat path regardless of the ambient OCR_MODEL/OCR_MODE
    (e.g. from a real backend/.env) so tests are deterministic."""
    monkeypatch.setattr(receipt_scanning, "OCR_MODEL", model)
    monkeypatch.setattr(receipt_scanning, "OCR_MODE", "vision")


def _use_document_ocr(
    monkeypatch, model="mistral/mistral-ocr-latest", api_key="test-key"
):
    monkeypatch.setattr(receipt_scanning, "OCR_MODEL", model)
    monkeypatch.setattr(receipt_scanning, "OCR_MODE", "document")
    monkeypatch.setattr(receipt_scanning, "OCR_API_KEY", api_key)


# --- API selection (OCR_MODEL / OCR_MODE) ---


def test_not_configured_without_a_model(monkeypatch):
    monkeypatch.setattr(receipt_scanning, "OCR_MODEL", None)
    monkeypatch.setattr(receipt_scanning, "OCR_MODE", None)

    assert receipt_scanning.is_configured() is False
    assert receipt_scanning.scanReceipt(b"fake-bytes") is None


@pytest.mark.parametrize(
    "model,expected",
    [
        ("mistral/mistral-ocr-latest", "document"),
        ("mistral/mistral-ocr-4-0", "document"),
        ("azure_ai/mistral-ocr-2503", "document"),
        ("gpt-4o", "vision"),
        ("mistral/pixtral-large-latest", "vision"),
        ("ollama/llama3.2-vision", "vision"),
    ],
)
def test_mode_is_guessed_from_the_model_name(monkeypatch, model, expected):
    monkeypatch.setattr(receipt_scanning, "OCR_MODEL", model)
    monkeypatch.setattr(receipt_scanning, "OCR_MODE", None)

    assert receipt_scanning._active_mode() == expected
    assert receipt_scanning.is_configured() is True


def test_explicit_ocr_mode_overrides_the_guess(monkeypatch):
    """litellm resolves an OCR config per provider, not per model, so a
    Mistral chat model would otherwise be indistinguishable from its OCR one
    if the naming ever changes."""
    monkeypatch.setattr(receipt_scanning, "OCR_MODEL", "mistral/mistral-ocr-latest")
    monkeypatch.setattr(receipt_scanning, "OCR_MODE", "vision")

    assert receipt_scanning._active_mode() == "vision"


def test_unknown_ocr_mode_is_not_configured(monkeypatch):
    """An unrecognized value is treated as a config error rather than silently
    guessed around, so a typo doesn't quietly pick the wrong API."""
    monkeypatch.setattr(receipt_scanning, "OCR_MODEL", "gpt-4o")
    monkeypatch.setattr(receipt_scanning, "OCR_MODE", "mistral")

    assert receipt_scanning._active_mode() is None
    assert receipt_scanning.is_configured() is False


# --- Shared annotation -> expense-item mapping (exercised via the vision path) ---


def test_scan_receipt_extracts_store_address_and_date(monkeypatch):
    _use_vision_chat(monkeypatch)
    with patch(
        "app.service.receipt_scanning.completion",
        return_value=_mock_completion_response(_annotation()),
    ):
        result = receipt_scanning.scanReceipt(b"fake-bytes")

    assert result is not None
    assert result["store_name"] == "Test Store"
    assert result["store_address"] == "Musterstraße 1, 12345 Musterstadt"
    assert result["date"] == _epoch_ms(2024, 3, 5, 14, 32, 0)
    assert "Test Store" in result["raw_response"]


def test_scan_receipt_prefers_the_printed_total_over_the_item_sum(monkeypatch):
    """The receipt total is authoritative even when the recognized items don't
    add up to it - the app flags the difference itself."""
    _use_vision_chat(monkeypatch)
    annotation = _annotation(summary={"total_items": "1", "total_amount": "5,0"})
    with patch(
        "app.service.receipt_scanning.completion",
        return_value=_mock_completion_response(annotation),
    ):
        result = receipt_scanning.scanReceipt(b"fake-bytes")

    assert result is not None
    assert result["amount"] == 5.0


def test_scan_receipt_falls_back_to_the_item_sum_without_a_printed_total(monkeypatch):
    _use_vision_chat(monkeypatch)
    annotation = _annotation(summary={"total_items": "1", "total_amount": ""})
    with patch(
        "app.service.receipt_scanning.completion",
        return_value=_mock_completion_response(annotation),
    ):
        result = receipt_scanning.scanReceipt(b"fake-bytes")

    assert result is not None
    assert result["amount"] == 3.0


def test_scan_receipt_missing_date_is_none(monkeypatch):
    _use_vision_chat(monkeypatch)
    annotation = _annotation(date="")
    with patch(
        "app.service.receipt_scanning.completion",
        return_value=_mock_completion_response(annotation),
    ):
        result = receipt_scanning.scanReceipt(b"fake-bytes")

    assert result is not None
    assert result["date"] is None


# --- vision-chat path specifics ---


def test_scan_receipt_raises_on_vision_chat_provider_failure(monkeypatch):
    _use_vision_chat(monkeypatch)
    with (
        patch(
            "app.service.receipt_scanning.completion",
            side_effect=RuntimeError("rate limited"),
        ),
        pytest.raises(receipt_scanning.ReceiptScanServiceError),
    ):
        receipt_scanning.scanReceipt(b"fake-bytes")


def test_scan_receipt_returns_none_for_unparsable_vision_chat_response(monkeypatch):
    _use_vision_chat(monkeypatch)
    mock = MagicMock()
    mock.choices = [MagicMock(message=MagicMock(content="not json"))]
    with patch("app.service.receipt_scanning.completion", return_value=mock):
        result = receipt_scanning.scanReceipt(b"fake-bytes")

    assert result is None


def test_scan_receipt_passes_the_ocr_key_and_url(monkeypatch):
    _use_vision_chat(monkeypatch, model="gpt-4o")
    monkeypatch.setattr(receipt_scanning, "OCR_API_KEY", "test-ocr-key")
    monkeypatch.setattr(receipt_scanning, "OCR_API_URL", "https://gateway.example")
    with patch(
        "app.service.receipt_scanning.completion",
        return_value=_mock_completion_response(_annotation()),
    ) as mocked_completion:
        receipt_scanning.scanReceipt(b"fake-bytes")

    assert mocked_completion.call_args.kwargs["api_key"] == "test-ocr-key"
    assert mocked_completion.call_args.kwargs["api_base"] == "https://gateway.example"


def test_scan_receipt_leaves_the_key_to_litellm_when_unset(monkeypatch):
    """Without OCR_API_KEY litellm resolves the provider's own env var
    (OPENAI_API_KEY, ...), so passing None must stay a no-op rather than
    reaching for some other model's key."""
    _use_vision_chat(monkeypatch, model="gpt-4o")
    monkeypatch.setattr(receipt_scanning, "OCR_API_KEY", None)
    with patch(
        "app.service.receipt_scanning.completion",
        return_value=_mock_completion_response(_annotation()),
    ) as mocked_completion:
        receipt_scanning.scanReceipt(b"fake-bytes")

    assert mocked_completion.call_args.kwargs["api_key"] is None


def test_scan_receipt_labels_the_data_url_with_the_actual_image_type(monkeypatch):
    _use_vision_chat(monkeypatch, model="gpt-4o")
    buf = io.BytesIO()
    Image.new("RGB", (2, 2), "white").save(buf, format="PNG")
    with patch(
        "app.service.receipt_scanning.completion",
        return_value=_mock_completion_response(_annotation()),
    ) as mocked_completion:
        receipt_scanning.scanReceipt(buf.getvalue())

    sent_url = mocked_completion.call_args.kwargs["messages"][0]["content"][1][
        "image_url"
    ]["url"]
    assert sent_url.startswith("data:image/png;base64,")


def test_scan_receipt_renders_pdf_before_sending_it_to_a_vision_model(monkeypatch):
    """A vision-chat model only takes images - the PDF has to be rasterized
    first instead of being sent as image/jpeg-labelled PDF bytes."""
    _use_vision_chat(monkeypatch, model="gpt-4o")
    pdf_bytes = b"%PDF-fake"
    with (
        patch(
            "app.service.receipt_scanning.render_pdf_pages_to_image",
            return_value=b"\xff\xd8\xff-jpeg",
        ) as mocked_render,
        patch(
            "app.service.receipt_scanning.completion",
            return_value=_mock_completion_response(_annotation()),
        ) as mocked_completion,
    ):
        result = receipt_scanning.scanReceipt(pdf_bytes)

    assert result is not None
    mocked_render.assert_called_once_with(pdf_bytes)
    sent_url = mocked_completion.call_args.kwargs["messages"][0]["content"][1][
        "image_url"
    ]["url"]
    assert sent_url == "data:image/jpeg;base64," + base64.b64encode(
        b"\xff\xd8\xff-jpeg"
    ).decode("utf-8")


def test_scan_receipt_returns_none_when_pdf_cannot_be_rendered_for_vision_model(
    monkeypatch,
):
    _use_vision_chat(monkeypatch, model="gpt-4o")
    with (
        patch(
            "app.service.receipt_scanning.render_pdf_pages_to_image",
            return_value=None,
        ),
        patch("app.service.receipt_scanning.completion") as mocked_completion,
    ):
        assert receipt_scanning.scanReceipt(b"%PDF-broken") is None

    mocked_completion.assert_not_called()


# --- Document OCR path specifics ---


def test_litellm_ocr_response_can_be_constructed():
    """Guards the OCRResponse.model_rebuild() workaround in the service: without
    it every litellm.ocr() call fails on Python 3.14, which the tests above
    wouldn't notice since they mock ocr() away. Drop this once litellm is
    fixed and the workaround goes."""
    from litellm.llms.base_llm.ocr.transformation import OCRResponse

    response = OCRResponse(
        pages=[], model="mistral-ocr-latest", document_annotation="{}"
    )

    assert response.document_annotation == "{}"


def test_scan_receipt_via_document_ocr_endpoint(monkeypatch):
    _use_document_ocr(monkeypatch)
    with patch(
        "app.service.receipt_scanning.ocr",
        return_value=_mock_ocr_response(_annotation()),
    ) as mocked_ocr:
        result = receipt_scanning.scanReceipt(b"fake-bytes")

    assert result is not None
    assert result["store_name"] == "Test Store"
    assert result["date"] == _epoch_ms(2024, 3, 5, 14, 32, 0)
    mocked_ocr.assert_called_once()
    assert mocked_ocr.call_args.kwargs["model"] == "mistral/mistral-ocr-latest"
    assert mocked_ocr.call_args.kwargs["api_key"] == "test-key"
    annotation_format = mocked_ocr.call_args.kwargs["document_annotation_format"]
    assert annotation_format["json_schema"] is receipt_scanning.JSON_SCHEMA


def test_scan_receipt_raises_on_document_ocr_provider_failure(monkeypatch):
    _use_document_ocr(monkeypatch)
    with (
        patch(
            "app.service.receipt_scanning.ocr",
            side_effect=RuntimeError("upstream unavailable"),
        ),
        pytest.raises(receipt_scanning.ReceiptScanServiceError),
    ):
        receipt_scanning.scanReceipt(b"fake-bytes")


def test_scan_receipt_returns_none_for_unparsable_document_ocr_response(monkeypatch):
    _use_document_ocr(monkeypatch)
    mock = MagicMock()
    mock.document_annotation = "not valid json"
    with patch("app.service.receipt_scanning.ocr", return_value=mock):
        result = receipt_scanning.scanReceipt(b"fake-bytes")

    assert result is None


def test_scan_receipt_via_document_ocr_sends_image_url_for_photos(monkeypatch):
    _use_document_ocr(monkeypatch)
    with patch(
        "app.service.receipt_scanning.ocr",
        return_value=_mock_ocr_response(_annotation()),
    ) as mocked_ocr:
        receipt_scanning.scanReceipt(b"\xff\xd8\xff-jpeg-bytes")

    document = mocked_ocr.call_args.kwargs["document"]
    assert document["type"] == "image_url"
    assert document["image_url"].startswith("data:image/jpeg;base64,")


def test_scan_receipt_via_document_ocr_sends_document_url_for_pdfs(monkeypatch):
    _use_document_ocr(monkeypatch)
    with patch(
        "app.service.receipt_scanning.ocr",
        return_value=_mock_ocr_response(_annotation()),
    ) as mocked_ocr:
        receipt_scanning.scanReceipt(b"%PDF-1.7\n...")

    document = mocked_ocr.call_args.kwargs["document"]
    assert document["type"] == "document_url"
    assert document["document_url"].startswith("data:application/pdf;base64,")
