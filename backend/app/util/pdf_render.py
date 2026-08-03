import io

import pymupdf
from PIL import Image

# Print receipts are typically narrow, so this keeps small text legible
# without producing an excessively heavy image for the finance-item thumbnail.
_RENDER_DPI = 150


def is_pdf(data: bytes) -> bool:
    return data.startswith(b"%PDF-")


def render_pdf_pages_to_image(pdf_bytes: bytes) -> bytes | None:
    """Renders every page of a PDF onto a single JPEG, pages stacked top to
    bottom, so a (possibly multi-page) PDF receipt can be shown as a
    thumbnail the same way a photographed one is - the app only knows how to
    preview raster images, not PDFs. Returns None if the bytes aren't a
    readable PDF.
    """
    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except Exception:
        return None

    try:
        if doc.page_count == 0:
            return None

        zoom = _RENDER_DPI / 72
        matrix = pymupdf.Matrix(zoom, zoom)
        pages = [
            Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            for pix in (
                page.get_pixmap(matrix=matrix, colorspace=pymupdf.csRGB) for page in doc
            )
        ]
    finally:
        doc.close()

    # Normalize widths first - the canvas height has to be summed over the
    # *resized* pages, otherwise a page that gets scaled up overflows the
    # canvas and the pages below it are cut off.
    width = max(page.width for page in pages)
    pages = [
        page
        if page.width == width
        else page.resize(
            (width, round(page.height * width / page.width)), Image.LANCZOS
        )
        for page in pages
    ]

    stacked = Image.new("RGB", (width, sum(page.height for page in pages)), "white")
    y = 0
    for page in pages:
        stacked.paste(page, (0, y))
        y += page.height

    buf = io.BytesIO()
    stacked.save(buf, format="JPEG", quality=90)
    return buf.getvalue()
