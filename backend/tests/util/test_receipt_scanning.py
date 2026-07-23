import json
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from app.service import receipt_scanning


def _epoch_ms(*args) -> int:
    return int(datetime(*args, tzinfo=timezone.utc).timestamp() * 1000)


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


def _mock_response(annotation: dict) -> MagicMock:
    mock = MagicMock()
    mock.choices = [MagicMock(message=MagicMock(content=json.dumps(annotation)))]
    return mock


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
                "artikel": "Milch",
                "anzahl": "2",
                "preis": "1,5",
                "gesamtpreis": "3,0",
                "wert": "stk",
                "warnung": "",
            }
        ],
        "summary": {"total_items": "1", "total_amount": "3,0"},
        "payment": {"method": "card", "amount": "3,0", "transaction_details": ""},
    }
    base.update(overrides)
    return base


def test_scan_receipt_extracts_store_address_and_date(monkeypatch):
    monkeypatch.setattr(
        receipt_scanning, "VISION_LLM_MODEL", "mistral/pixtral-large-latest"
    )
    with patch(
        "app.service.receipt_scanning.completion",
        return_value=_mock_response(_annotation()),
    ):
        result = receipt_scanning.scanReceipt(b"fake-bytes")

    assert result is not None
    assert result["store_name"] == "Test Store"
    assert result["store_address"] == "Musterstraße 1, 12345 Musterstadt"
    assert result["date"] == _epoch_ms(2024, 3, 5, 14, 32, 0)
    assert "Test Store" in result["raw_response"]


def test_scan_receipt_flags_amount_mismatch(monkeypatch):
    monkeypatch.setattr(
        receipt_scanning, "VISION_LLM_MODEL", "mistral/pixtral-large-latest"
    )
    annotation = _annotation(summary={"total_items": "1", "total_amount": "5,0"})
    with patch(
        "app.service.receipt_scanning.completion",
        return_value=_mock_response(annotation),
    ):
        result = receipt_scanning.scanReceipt(b"fake-bytes")

    assert result is not None
    assert result["amount"] == 5.0
    assert result["amount_mismatch"] == 2.0


def test_scan_receipt_no_mismatch_when_totals_match(monkeypatch):
    monkeypatch.setattr(
        receipt_scanning, "VISION_LLM_MODEL", "mistral/pixtral-large-latest"
    )
    with patch(
        "app.service.receipt_scanning.completion",
        return_value=_mock_response(_annotation()),
    ):
        result = receipt_scanning.scanReceipt(b"fake-bytes")

    assert result is not None
    assert result["amount_mismatch"] is None


def test_scan_receipt_missing_date_is_none(monkeypatch):
    monkeypatch.setattr(
        receipt_scanning, "VISION_LLM_MODEL", "mistral/pixtral-large-latest"
    )
    annotation = _annotation(date="")
    with patch(
        "app.service.receipt_scanning.completion",
        return_value=_mock_response(annotation),
    ):
        result = receipt_scanning.scanReceipt(b"fake-bytes")

    assert result is not None
    assert result["date"] is None


def test_scan_receipt_returns_none_when_not_configured(monkeypatch):
    monkeypatch.setattr(receipt_scanning, "VISION_LLM_MODEL", None)
    result = receipt_scanning.scanReceipt(b"fake-bytes")

    assert result is None


def test_scan_receipt_raises_on_provider_failure(monkeypatch):
    monkeypatch.setattr(
        receipt_scanning, "VISION_LLM_MODEL", "mistral/pixtral-large-latest"
    )
    with (
        patch(
            "app.service.receipt_scanning.completion",
            side_effect=RuntimeError("rate limited"),
        ),
        pytest.raises(receipt_scanning.ReceiptScanServiceError),
    ):
        receipt_scanning.scanReceipt(b"fake-bytes")


def test_scan_receipt_returns_none_for_unparsable_response(monkeypatch):
    monkeypatch.setattr(
        receipt_scanning, "VISION_LLM_MODEL", "mistral/pixtral-large-latest"
    )
    mock = MagicMock()
    mock.choices = [MagicMock(message=MagicMock(content="not json"))]
    with patch("app.service.receipt_scanning.completion", return_value=mock):
        result = receipt_scanning.scanReceipt(b"fake-bytes")

    assert result is None


def test_scan_receipt_passes_mistral_api_key_explicitly(monkeypatch):
    monkeypatch.setattr(
        receipt_scanning, "VISION_LLM_MODEL", "mistral/pixtral-large-latest"
    )
    monkeypatch.setattr(receipt_scanning, "MISTRAL_API_KEY", "test-mistral-key")
    with patch(
        "app.service.receipt_scanning.completion",
        return_value=_mock_response(_annotation()),
    ) as mocked_completion:
        receipt_scanning.scanReceipt(b"fake-bytes")

    assert mocked_completion.call_args.kwargs["api_key"] == "test-mistral-key"


def test_scan_receipt_does_not_pass_mistral_key_for_other_providers(monkeypatch):
    monkeypatch.setattr(receipt_scanning, "VISION_LLM_MODEL", "gpt-4o")
    monkeypatch.setattr(receipt_scanning, "MISTRAL_API_KEY", "test-mistral-key")
    with patch(
        "app.service.receipt_scanning.completion",
        return_value=_mock_response(_annotation()),
    ) as mocked_completion:
        receipt_scanning.scanReceipt(b"fake-bytes")

    assert mocked_completion.call_args.kwargs["api_key"] is None
