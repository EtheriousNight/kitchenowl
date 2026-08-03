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


def _use_litellm(monkeypatch, model="mistral/pixtral-large-latest"):
    """Forces the litellm path regardless of the ambient MISTRAL_API_KEY
    (e.g. from a real backend/.env) so tests are deterministic."""
    monkeypatch.setattr(receipt_scanning, "OCR_PROVIDER", "litellm")
    monkeypatch.setattr(receipt_scanning, "VISION_LLM_MODEL", model)


def _use_mistral_ocr(monkeypatch, api_key="test-key"):
    monkeypatch.setattr(receipt_scanning, "OCR_PROVIDER", "mistral")
    monkeypatch.setattr(receipt_scanning, "MISTRAL_API_KEY", api_key)


# --- Provider selection (OCR_PROVIDER / MISTRAL_API_KEY / VISION_LLM_MODEL) ---


def test_not_configured_when_nothing_is_set(monkeypatch):
    monkeypatch.setattr(receipt_scanning, "OCR_PROVIDER", None)
    monkeypatch.setattr(receipt_scanning, "MISTRAL_API_KEY", None)
    monkeypatch.setattr(receipt_scanning, "VISION_LLM_MODEL", None)

    assert receipt_scanning.is_configured() is False
    assert receipt_scanning.scanReceipt(b"fake-bytes") is None


def test_auto_detects_mistral_when_only_mistral_key_is_set(monkeypatch):
    monkeypatch.setattr(receipt_scanning, "OCR_PROVIDER", None)
    monkeypatch.setattr(receipt_scanning, "MISTRAL_API_KEY", "test-key")
    monkeypatch.setattr(receipt_scanning, "VISION_LLM_MODEL", None)

    assert receipt_scanning._active_provider() == "mistral"
    assert receipt_scanning.is_configured() is True


def test_auto_detects_litellm_when_only_vision_model_is_set(monkeypatch):
    monkeypatch.setattr(receipt_scanning, "OCR_PROVIDER", None)
    monkeypatch.setattr(receipt_scanning, "MISTRAL_API_KEY", None)
    monkeypatch.setattr(receipt_scanning, "VISION_LLM_MODEL", "gpt-4o")

    assert receipt_scanning._active_provider() == "litellm"
    assert receipt_scanning.is_configured() is True


def test_mistral_takes_priority_when_both_are_set_without_explicit_override(
    monkeypatch,
):
    monkeypatch.setattr(receipt_scanning, "OCR_PROVIDER", None)
    monkeypatch.setattr(receipt_scanning, "MISTRAL_API_KEY", "test-key")
    monkeypatch.setattr(receipt_scanning, "VISION_LLM_MODEL", "gpt-4o")

    # Backward compatible with the original Mistral-only behavior.
    assert receipt_scanning._active_provider() == "mistral"


def test_explicit_ocr_provider_overrides_auto_detection(monkeypatch):
    monkeypatch.setattr(receipt_scanning, "OCR_PROVIDER", "litellm")
    monkeypatch.setattr(receipt_scanning, "MISTRAL_API_KEY", "test-key")
    monkeypatch.setattr(receipt_scanning, "VISION_LLM_MODEL", "gpt-4o")

    assert receipt_scanning._active_provider() == "litellm"


def test_explicit_ocr_provider_without_its_config_is_not_configured(monkeypatch):
    """An explicit choice for a provider that isn't actually configured is
    treated as a config error, not a silent fallback to the other provider."""
    monkeypatch.setattr(receipt_scanning, "OCR_PROVIDER", "mistral")
    monkeypatch.setattr(receipt_scanning, "MISTRAL_API_KEY", None)
    monkeypatch.setattr(receipt_scanning, "VISION_LLM_MODEL", "gpt-4o")

    assert receipt_scanning._active_provider() is None
    assert receipt_scanning.is_configured() is False


# --- Shared annotation -> expense-item mapping (exercised via the litellm path) ---


def test_scan_receipt_extracts_store_address_and_date(monkeypatch):
    _use_litellm(monkeypatch)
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
    _use_litellm(monkeypatch)
    annotation = _annotation(summary={"total_items": "1", "total_amount": "5,0"})
    with patch(
        "app.service.receipt_scanning.completion",
        return_value=_mock_completion_response(annotation),
    ):
        result = receipt_scanning.scanReceipt(b"fake-bytes")

    assert result is not None
    assert result["amount"] == 5.0


def test_scan_receipt_falls_back_to_the_item_sum_without_a_printed_total(monkeypatch):
    _use_litellm(monkeypatch)
    annotation = _annotation(summary={"total_items": "1", "total_amount": ""})
    with patch(
        "app.service.receipt_scanning.completion",
        return_value=_mock_completion_response(annotation),
    ):
        result = receipt_scanning.scanReceipt(b"fake-bytes")

    assert result is not None
    assert result["amount"] == 3.0


def test_scan_receipt_missing_date_is_none(monkeypatch):
    _use_litellm(monkeypatch)
    annotation = _annotation(date="")
    with patch(
        "app.service.receipt_scanning.completion",
        return_value=_mock_completion_response(annotation),
    ):
        result = receipt_scanning.scanReceipt(b"fake-bytes")

    assert result is not None
    assert result["date"] is None


# --- litellm path specifics ---


def test_scan_receipt_raises_on_litellm_provider_failure(monkeypatch):
    _use_litellm(monkeypatch)
    with (
        patch(
            "app.service.receipt_scanning.completion",
            side_effect=RuntimeError("rate limited"),
        ),
        pytest.raises(receipt_scanning.ReceiptScanServiceError),
    ):
        receipt_scanning.scanReceipt(b"fake-bytes")


def test_scan_receipt_returns_none_for_unparsable_litellm_response(monkeypatch):
    _use_litellm(monkeypatch)
    mock = MagicMock()
    mock.choices = [MagicMock(message=MagicMock(content="not json"))]
    with patch("app.service.receipt_scanning.completion", return_value=mock):
        result = receipt_scanning.scanReceipt(b"fake-bytes")

    assert result is None


def test_scan_receipt_passes_mistral_api_key_explicitly_for_mistral_models(
    monkeypatch,
):
    _use_litellm(monkeypatch, model="mistral/pixtral-large-latest")
    monkeypatch.setattr(receipt_scanning, "MISTRAL_API_KEY", "test-mistral-key")
    with patch(
        "app.service.receipt_scanning.completion",
        return_value=_mock_completion_response(_annotation()),
    ) as mocked_completion:
        receipt_scanning.scanReceipt(b"fake-bytes")

    assert mocked_completion.call_args.kwargs["api_key"] == "test-mistral-key"


def test_scan_receipt_does_not_pass_mistral_key_for_other_litellm_providers(
    monkeypatch,
):
    _use_litellm(monkeypatch, model="gpt-4o")
    monkeypatch.setattr(receipt_scanning, "MISTRAL_API_KEY", "test-mistral-key")
    with patch(
        "app.service.receipt_scanning.completion",
        return_value=_mock_completion_response(_annotation()),
    ) as mocked_completion:
        receipt_scanning.scanReceipt(b"fake-bytes")

    assert mocked_completion.call_args.kwargs["api_key"] is None


def test_scan_receipt_labels_the_data_url_with_the_actual_image_type(monkeypatch):
    _use_litellm(monkeypatch, model="gpt-4o")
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
    _use_litellm(monkeypatch, model="gpt-4o")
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
    _use_litellm(monkeypatch, model="gpt-4o")
    with (
        patch(
            "app.service.receipt_scanning.render_pdf_pages_to_image",
            return_value=None,
        ),
        patch("app.service.receipt_scanning.completion") as mocked_completion,
    ):
        assert receipt_scanning.scanReceipt(b"%PDF-broken") is None

    mocked_completion.assert_not_called()


# --- Mistral dedicated OCR endpoint path specifics ---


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


def test_scan_receipt_via_mistral_ocr_endpoint(monkeypatch):
    _use_mistral_ocr(monkeypatch)
    with patch(
        "app.service.receipt_scanning.ocr",
        return_value=_mock_ocr_response(_annotation()),
    ) as mocked_ocr:
        result = receipt_scanning.scanReceipt(b"fake-bytes")

    assert result is not None
    assert result["store_name"] == "Test Store"
    assert result["date"] == _epoch_ms(2024, 3, 5, 14, 32, 0)
    mocked_ocr.assert_called_once()
    assert mocked_ocr.call_args.kwargs["model"] == receipt_scanning.MISTRAL_OCR_MODEL
    assert mocked_ocr.call_args.kwargs["api_key"] == "test-key"
    annotation_format = mocked_ocr.call_args.kwargs["document_annotation_format"]
    assert annotation_format["json_schema"] is receipt_scanning.JSON_SCHEMA


def test_scan_receipt_raises_on_mistral_ocr_provider_failure(monkeypatch):
    _use_mistral_ocr(monkeypatch)
    with (
        patch(
            "app.service.receipt_scanning.ocr",
            side_effect=RuntimeError("upstream unavailable"),
        ),
        pytest.raises(receipt_scanning.ReceiptScanServiceError),
    ):
        receipt_scanning.scanReceipt(b"fake-bytes")


def test_scan_receipt_returns_none_for_unparsable_mistral_ocr_response(monkeypatch):
    _use_mistral_ocr(monkeypatch)
    mock = MagicMock()
    mock.document_annotation = "not valid json"
    with patch("app.service.receipt_scanning.ocr", return_value=mock):
        result = receipt_scanning.scanReceipt(b"fake-bytes")

    assert result is None


def test_scan_receipt_via_mistral_ocr_sends_image_url_for_photos(monkeypatch):
    _use_mistral_ocr(monkeypatch)
    with patch(
        "app.service.receipt_scanning.ocr",
        return_value=_mock_ocr_response(_annotation()),
    ) as mocked_ocr:
        receipt_scanning.scanReceipt(b"\xff\xd8\xff-jpeg-bytes")

    document = mocked_ocr.call_args.kwargs["document"]
    assert document["type"] == "image_url"
    assert document["image_url"].startswith("data:image/jpeg;base64,")


def test_scan_receipt_via_mistral_ocr_sends_document_url_for_pdfs(monkeypatch):
    _use_mistral_ocr(monkeypatch)
    with patch(
        "app.service.receipt_scanning.ocr",
        return_value=_mock_ocr_response(_annotation()),
    ) as mocked_ocr:
        receipt_scanning.scanReceipt(b"%PDF-1.7\n...")

    document = mocked_ocr.call_args.kwargs["document"]
    assert document["type"] == "document_url"
    assert document["document_url"].startswith("data:application/pdf;base64,")
