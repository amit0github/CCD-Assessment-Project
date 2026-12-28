"""Validate the declared type, signature and structure of a bounded document."""

import struct
from io import BytesIO
from pathlib import PurePath

from PIL import Image
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from app.schemas import DocumentMetadata

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_IMAGE_PIXELS = 16_000_000
MAX_PDF_PAGES = 100
FORMATS = {
    ".jpg": ("image/jpeg", b"\xff\xd8\xff", "JPEG"),
    ".jpeg": ("image/jpeg", b"\xff\xd8\xff", "JPEG"),
    ".png": ("image/png", b"\x89PNG\r\n\x1a\n", "PNG"),
    ".pdf": ("application/pdf", b"%PDF-", "PDF"),
}


class InvalidDocument(ValueError):
    """An upload failed a file validation check."""


class DocumentTooLarge(InvalidDocument):
    """A file or its multipart request exceeded the size limit."""


def _validate_image(data: bytes, expected: str) -> None:
    with Image.open(BytesIO(data), formats=[expected]) as image:
        if image.width * image.height > MAX_IMAGE_PIXELS or getattr(image, "n_frames", 1) != 1:
            raise InvalidDocument("Unsupported image dimensions or frame count")
        image.verify()
    # verify() checks the container. Reopen and decode to catch truncated pixel data.
    with Image.open(BytesIO(data), formats=[expected]) as image:
        image.load()


def _validate_pdf(data: bytes) -> None:
    if not data.rstrip().endswith(b"%%EOF"):
        raise InvalidDocument("Invalid PDF ending")
    with PdfReader(BytesIO(data), strict=True) as reader:
        if reader.is_encrypted:
            raise InvalidDocument("Password-protected PDF")
        count = reader.trailer["/Root"]["/Pages"]["/Count"]
        if not 1 <= count <= MAX_PDF_PAGES or len(reader.pages) != count:
            raise InvalidDocument("Invalid PDF page count")


def validate_document(filename: str, content_type: str, data: bytes) -> DocumentMetadata:
    if len(data) > MAX_FILE_BYTES:
        raise DocumentTooLarge
    if not data:
        raise InvalidDocument("Empty document")
    if (
        not filename.isprintable()
        or len(filename) > 120
        or filename != filename.strip()
        or filename.startswith(".")
        or any(char in filename for char in '<>:"/\\|?*')
    ):
        raise InvalidDocument("Invalid display name")
    expected = FORMATS.get(PurePath(filename).suffix.lower())
    if expected is None or content_type != expected[0] or not data.startswith(expected[1]):
        raise InvalidDocument("Unsupported or mismatched document type")
    try:
        if expected[2] == "PDF":
            _validate_pdf(data)
        else:
            _validate_image(data, expected[2])
    except (
        Image.DecompressionBombError,
        PyPdfError,
        OSError,
        ValueError,
        TypeError,
        LookupError,
        AttributeError,
        ArithmeticError,
        RecursionError,
        SyntaxError,
        struct.error,
    ):
        # Third-party parsers can include submitted bytes in their error messages.
        raise InvalidDocument("Invalid document contents") from None
    return DocumentMetadata(filename=filename, content_type=content_type, size_bytes=len(data))
