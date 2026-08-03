from flask import Blueprint, jsonify, request
from flask_jwt_extended import current_user, jwt_required

from app import app
from app.controller.upload.upload_controller import save_image_file
from app.errors import InvalidUsage
from app.helpers import authorize_household
from app.service import receipt_scanning
from app.service.receipt_scanning import ReceiptScanServiceError
from app.util.pdf_render import is_pdf, render_pdf_pages_to_image

expenseScanHousehold = Blueprint("expense_scan", __name__)

# Narrower than ALLOWED_FILE_EXTENSIONS: only formats an OCR provider can
# actually read - a .txt or .jxl upload would just burn a paid scan.
RECEIPT_FILE_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp", "pdf"}


@expenseScanHousehold.route("/scan-receipt", methods=["POST"])
@jwt_required()
@authorize_household()
def scanReceipt(household_id):
    if not receipt_scanning.is_configured():
        return jsonify({"msg": "Receipt scanning is not configured"}), 503

    if "file" not in request.files:
        raise InvalidUsage()
    file = request.files["file"]
    if not file.filename:
        raise InvalidUsage()
    if "." not in file.filename:
        raise InvalidUsage()
    if file.filename.rsplit(".", 1)[1].lower() not in RECEIPT_FILE_EXTENSIONS:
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
    # expense's image instead of requiring the user to upload it again. PDFs
    # aren't previewable by the app, so render them (all pages stacked into
    # one image) to a JPEG first - OCR above still ran on the original PDF.
    photo_bytes = image_bytes
    photo_filename = file.filename
    if is_pdf(image_bytes):
        rendered = render_pdf_pages_to_image(image_bytes)
        if rendered is None:
            # Storing the PDF itself would hand the app an image it can't
            # display - better no photo than a broken one.
            result["photo"] = None
            return jsonify(result)
        photo_bytes = rendered
        photo_filename = "receipt.jpg"

    try:
        saved_file = save_image_file(photo_bytes, photo_filename, current_user.id)
        result["photo"] = saved_file.filename
    except Exception as e:
        app.logger.warning(f"Failed to persist scanned receipt photo: {e}")
        result["photo"] = None

    return jsonify(result)
