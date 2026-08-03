import io
from unittest.mock import patch

from app.controller.expense.receipt_scan_controller import RECEIPT_FILE_EXTENSIONS
from app.service import receipt_scanning


def _upload_file(client, url, filename="receipt.jpg"):
    data = {"file": (io.BytesIO(b"fake-image-bytes"), filename)}
    return client.post(url, data=data, content_type="multipart/form-data")


def test_scan_receipt_success(user_client_with_household, household_id, monkeypatch):
    monkeypatch.setattr(
        receipt_scanning, "VISION_LLM_MODEL", "mistral/pixtral-large-latest"
    )
    mocked_result = {
        "items": [
            {
                "name": "Milch",
                "quantity": 2.0,
                "unit": "stk",
                "unit_price": 1.5,
                "total_price": 3.0,
                "warning": None,
            }
        ],
        "store_name": "Test Store",
        "store_address": "Musterstraße 1, 12345 Musterstadt",
        "amount": 3.0,
        "date": 1709649120000,
        "raw_response": "{}",
    }
    saved_file = type("SavedFile", (), {"filename": "fake-uuid.jpg"})()
    with (
        patch(
            "app.service.receipt_scanning.scanReceipt", return_value=mocked_result
        ) as mocked_scan,
        patch(
            "app.controller.expense.receipt_scan_controller.save_image_file",
            return_value=saved_file,
        ) as mocked_save,
    ):
        response = _upload_file(
            user_client_with_household,
            f"/api/household/{household_id}/expense/scan-receipt",
        )
    assert response.status_code == 200
    data = response.get_json()
    assert data == {**mocked_result, "photo": "fake-uuid.jpg"}
    mocked_scan.assert_called_once()
    mocked_save.assert_called_once()


def test_scan_receipt_photo_persist_failure_is_non_fatal(
    user_client_with_household, household_id, monkeypatch
):
    monkeypatch.setattr(
        receipt_scanning, "VISION_LLM_MODEL", "mistral/pixtral-large-latest"
    )
    mocked_result = {
        "items": [],
        "store_name": "Test Store",
        "store_address": None,
        "amount": 0.0,
        "date": None,
        "raw_response": "{}",
    }
    with (
        patch("app.service.receipt_scanning.scanReceipt", return_value=mocked_result),
        patch(
            "app.controller.expense.receipt_scan_controller.save_image_file",
            side_effect=Exception("disk full"),
        ),
    ):
        response = _upload_file(
            user_client_with_household,
            f"/api/household/{household_id}/expense/scan-receipt",
        )
    assert response.status_code == 200
    data = response.get_json()
    assert data["photo"] is None


def test_scan_receipt_missing_file(
    user_client_with_household, household_id, monkeypatch
):
    monkeypatch.setattr(
        receipt_scanning, "VISION_LLM_MODEL", "mistral/pixtral-large-latest"
    )
    response = user_client_with_household.post(
        f"/api/household/{household_id}/expense/scan-receipt",
        data={},
        content_type="multipart/form-data",
    )
    assert response.status_code == 400


def test_scan_receipt_disallowed_extension(
    user_client_with_household, household_id, monkeypatch
):
    monkeypatch.setattr(
        receipt_scanning, "VISION_LLM_MODEL", "mistral/pixtral-large-latest"
    )
    response = _upload_file(
        user_client_with_household,
        f"/api/household/{household_id}/expense/scan-receipt",
        filename="receipt.exe",
    )
    assert response.status_code == 400


def test_scan_receipt_rejects_uploads_no_provider_can_read(
    user_client_with_household, household_id, monkeypatch
):
    """Generally allowed for uploads, but pointless (and billable) to scan."""
    monkeypatch.setattr(
        receipt_scanning, "VISION_LLM_MODEL", "mistral/pixtral-large-latest"
    )
    for filename in ("receipt.txt", "receipt.jxl"):
        response = _upload_file(
            user_client_with_household,
            f"/api/household/{household_id}/expense/scan-receipt",
            filename=filename,
        )
        assert response.status_code == 400, filename


def test_scan_receipt_extraction_failure(
    user_client_with_household, household_id, monkeypatch
):
    monkeypatch.setattr(
        receipt_scanning, "VISION_LLM_MODEL", "mistral/pixtral-large-latest"
    )
    with patch("app.service.receipt_scanning.scanReceipt", return_value=None):
        response = _upload_file(
            user_client_with_household,
            f"/api/household/{household_id}/expense/scan-receipt",
        )
    assert response.status_code == 422


def test_scan_receipt_provider_error(
    user_client_with_household, household_id, monkeypatch
):
    monkeypatch.setattr(
        receipt_scanning, "VISION_LLM_MODEL", "mistral/pixtral-large-latest"
    )
    with patch(
        "app.service.receipt_scanning.scanReceipt",
        side_effect=receipt_scanning.ReceiptScanServiceError("provider down"),
    ):
        response = _upload_file(
            user_client_with_household,
            f"/api/household/{household_id}/expense/scan-receipt",
        )
    assert response.status_code == 502


def test_scan_receipt_not_configured(
    user_client_with_household, household_id, monkeypatch
):
    monkeypatch.setattr(receipt_scanning, "VISION_LLM_MODEL", None)
    monkeypatch.setattr(receipt_scanning, "MISTRAL_API_KEY", None)
    monkeypatch.setattr(receipt_scanning, "OCR_PROVIDER", None)
    response = _upload_file(
        user_client_with_household,
        f"/api/household/{household_id}/expense/scan-receipt",
    )
    assert response.status_code == 503


def _onboard_admin_with_household(
    client, admin_username, admin_name, admin_password, household_name
):
    onboard_data = {
        "username": admin_username,
        "name": admin_name,
        "password": admin_password,
    }
    response = client.post("/api/onboarding", json=onboard_data)
    assert response.status_code == 200
    admin_token = response.get_json()["access_token"]
    client.environ_base["HTTP_AUTHORIZATION"] = f"Bearer {admin_token}"

    response = client.get("/api/user")
    assert response.status_code == 200
    admin_id = response.get_json()["id"]
    response = client.post(
        "/api/household", json={"name": household_name, "member": [admin_id]}
    )
    assert response.status_code == 200
    response = client.get("/api/household")
    assert response.status_code == 200
    return response.get_json()[0]["id"]


def test_scan_receipt_unauthenticated(
    client, admin_username, admin_name, admin_password, household_name, monkeypatch
):
    monkeypatch.setattr(
        receipt_scanning, "VISION_LLM_MODEL", "mistral/pixtral-large-latest"
    )
    household_id = _onboard_admin_with_household(
        client, admin_username, admin_name, admin_password, household_name
    )
    # drop the auth header to simulate an unauthenticated request
    client.environ_base.pop("HTTP_AUTHORIZATION", None)

    response = _upload_file(
        client, f"/api/household/{household_id}/expense/scan-receipt"
    )
    assert response.status_code == 401


def test_scan_receipt_forbidden_not_member(
    client,
    admin_username,
    admin_name,
    admin_password,
    username,
    name,
    password,
    household_name,
    monkeypatch,
):
    monkeypatch.setattr(
        receipt_scanning, "VISION_LLM_MODEL", "mistral/pixtral-large-latest"
    )

    household_id = _onboard_admin_with_household(
        client, admin_username, admin_name, admin_password, household_name
    )

    # create a second user that is not a member of the household
    other_user_data = {"username": username, "name": name, "password": password}
    response = client.post("/api/user/new", json=other_user_data)
    assert response.status_code == 200
    response = client.post(
        "/api/auth", json={"username": username, "password": password}
    )
    assert response.status_code == 200
    other_token = response.get_json()["access_token"]
    client.environ_base["HTTP_AUTHORIZATION"] = f"Bearer {other_token}"

    response = _upload_file(
        client, f"/api/household/{household_id}/expense/scan-receipt"
    )
    assert response.status_code == 403


def test_health_advertises_the_accepted_receipt_file_extensions(client):
    """The app builds its file picker filter from this instead of keeping a
    second copy of the list (see image_processing_service.dart)."""
    response = client.get("/api/health/8M4F88S8ooi4sMbLBfkkV7ctWwgibW6V")
    assert response.status_code == 200
    assert response.get_json()["receipt_file_extensions"] == sorted(
        RECEIPT_FILE_EXTENSIONS
    )
