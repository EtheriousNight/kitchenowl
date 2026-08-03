import io

import pymupdf
from PIL import Image

from app.util.pdf_render import is_pdf, render_pdf_pages_to_image


def _pdf_bytes(page_sizes: list[tuple[float, float]]) -> bytes:
    doc = pymupdf.open()
    for width, height in page_sizes:
        doc.new_page(width=width, height=height)
    data = doc.tobytes()
    doc.close()
    return data


def test_is_pdf_detects_pdf_magic_bytes():
    assert is_pdf(_pdf_bytes([(200, 300)])) is True
    assert is_pdf(b"\xff\xd8\xff-jpeg-bytes") is False
    assert is_pdf(b"") is False


def test_render_pdf_pages_to_image_returns_none_for_non_pdf_bytes():
    assert render_pdf_pages_to_image(b"not a pdf") is None


def test_render_single_page_pdf_matches_page_aspect_ratio():
    rendered = render_pdf_pages_to_image(_pdf_bytes([(200, 300)]))

    assert rendered is not None
    image = Image.open(io.BytesIO(rendered))
    assert image.format == "JPEG"
    assert abs(image.width / image.height - 200 / 300) < 0.01


def test_render_multi_page_pdf_stacks_pages_vertically():
    single = Image.open(io.BytesIO(render_pdf_pages_to_image(_pdf_bytes([(200, 300)]))))
    stacked = Image.open(
        io.BytesIO(render_pdf_pages_to_image(_pdf_bytes([(200, 300), (200, 300)])))
    )

    assert stacked.width == single.width
    # Two identically sized pages stack to (approximately) double the height.
    assert abs(stacked.height - 2 * single.height) <= 2


def test_render_pdf_pages_normalizes_differing_page_widths():
    wide_page = Image.open(
        io.BytesIO(render_pdf_pages_to_image(_pdf_bytes([(200, 300)])))
    )
    rendered = render_pdf_pages_to_image(_pdf_bytes([(200, 300), (100, 150)]))

    assert rendered is not None
    image = Image.open(io.BytesIO(rendered))
    # Narrower second page gets upscaled to match the widest page instead of
    # leaving a ragged/blank edge.
    assert image.width == wide_page.width
    # ... and the canvas has to grow with it: the upscaled 100x150 page ends up
    # the same size as the 200x300 one, so nothing may be cut off at the bottom.
    assert abs(image.height - 2 * wide_page.height) <= 2
