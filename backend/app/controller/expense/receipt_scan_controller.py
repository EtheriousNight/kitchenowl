from flask import Blueprint, jsonify, request
from flask_jwt_extended import current_user, jwt_required

from app import app
from app.controller.upload.upload_controller import save_image_file
from app.errors import InvalidUsage
from app.helpers import authorize_household
from app.service import receipt_scanning
from app.service.receipt_scanning import VISION_LLM_MODEL, ReceiptScanServiceError
from app.util.filename_validator import allowed_file

expenseScanHousehold = Blueprint("expense_scan", __name__)


@expenseScanHousehold.route("/scan-receipt", methods=["POST"])
@jwt_required()
@authorize_household()
def scanReceipt(household_id):
    if not VISION_LLM_MODEL:
        return jsonify({"msg": "Receipt scanning is not configured"}), 503

    if "file" not in request.files:
        raise InvalidUsage()
    file = request.files["file"]
    if not file.filename:
        raise InvalidUsage()
    if not allowed_file(file.filename):
        raise InvalidUsage()

    image_bytes = file.read()
    try:
        result = receipt_scanning.scanReceipt(image_bytes)
    except ReceiptScanServiceError as e:
        app.logger.warning(f"Receipt scanning provider error: {e}")
        return jsonify(
            {"msg": "Receipt scanning service is temporarily unavailable"}
        ), 502
    if result is None:
        return jsonify({"msg": "Could not extract receipt data"}), 422

    # Best-effort: reuse the already-uploaded receipt photo as the new
    # expense's image instead of requiring the user to upload it again.
    try:
        saved_file = save_image_file(image_bytes, file.filename, current_user.id)
        result["photo"] = saved_file.filename
    except Exception as e:
        app.logger.warning(f"Failed to persist scanned receipt photo: {e}")
        result["photo"] = None

    return jsonify(result)
