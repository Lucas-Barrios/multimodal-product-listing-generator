"""Upload validation for the public demo, kept separate so it is unit-testable.

Every check here fails closed. An upload that cannot be proven safe is refused,
and the refusal message says what to change without echoing anything the user
sent.
"""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from typing import Any

#: Raster formats the demo will decode. SVG is excluded on purpose: it is a
#: document format that can carry script and external references.
ALLOWED_FORMATS = frozenset({"JPEG", "PNG", "WEBP"})
ALLOWED_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".webp"})

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MIN_DIMENSION = 16
MAX_DIMENSION = 6000

#: Requests one browser session may make before the demo asks it to stop.
SESSION_REQUEST_LIMIT = 3


class UploadRejected(ValueError):
    """Raised when an upload fails validation. The message is user-safe."""


@dataclass(frozen=True)
class ValidatedImage:
    """An accepted upload: pixels only, with all metadata dropped."""

    image: Any
    width: int
    height: int
    source_format: str
    size_bytes: int


def validate_upload(
    data: bytes, filename: str = "", max_bytes: int = MAX_UPLOAD_BYTES
) -> ValidatedImage:
    """Validate and normalise an uploaded image.

    The returned image is re-encoded from decoded pixels, which drops EXIF --
    including GPS coordinates and camera serial numbers a person did not intend
    to share.
    """
    if not data:
        raise UploadRejected("The uploaded file is empty.")

    if len(data) > max_bytes:
        limit_mb = max_bytes / (1024 * 1024)
        raise UploadRejected(
            f"That file is larger than the {limit_mb:.0f} MB limit. Please upload a smaller image."
        )

    if filename:
        suffix = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        if suffix not in ALLOWED_EXTENSIONS:
            raise UploadRejected("Unsupported file type. Please upload a JPG, PNG or WEBP image.")

    from PIL import Image

    try:
        with Image.open(BytesIO(data)) as probe:
            # verify() settles whether the bytes really are the claimed format,
            # so a renamed .exe cannot get past the extension check.
            probe.verify()
            detected = (probe.format or "").upper()
    except Exception as error:  # noqa: BLE001 - any decode failure is a rejection
        raise UploadRejected(
            "That file could not be read as an image. Please upload a valid JPG, PNG or WEBP."
        ) from error

    if detected not in ALLOWED_FORMATS:
        raise UploadRejected("Unsupported image format. Please upload a JPG, PNG or WEBP image.")

    try:
        with Image.open(BytesIO(data)) as opened:
            converted = opened.convert("RGB")
            width, height = converted.size
            # Re-create from pixel data: nothing from the original container,
            # including EXIF, survives this step.
            clean = Image.new("RGB", (width, height))
            clean.putdata(list(converted.getdata()))
    except Exception as error:  # noqa: BLE001
        raise UploadRejected(
            "That image could not be processed. Please try another file."
        ) from error

    if width < MIN_DIMENSION or height < MIN_DIMENSION:
        raise UploadRejected(
            f"That image is too small. Both sides must be at least {MIN_DIMENSION} pixels."
        )
    if width > MAX_DIMENSION or height > MAX_DIMENSION:
        raise UploadRejected(
            f"That image is too large. Both sides must be at most {MAX_DIMENSION} pixels."
        )

    return ValidatedImage(
        image=clean,
        width=width,
        height=height,
        source_format=detected,
        size_bytes=len(data),
    )


def has_exif(image: Any) -> bool:
    """True when an image still carries EXIF. Used to assert stripping worked."""
    getexif = getattr(image, "getexif", None)
    if getexif is None:
        return False
    try:
        return bool(dict(getexif()))
    except Exception:  # noqa: BLE001 - absence of readable EXIF is the safe answer
        return False


def check_rate_limit(request_count: int, limit: int = SESSION_REQUEST_LIMIT) -> None:
    """Raise once a browser session has used its allowance."""
    if request_count >= limit:
        raise UploadRejected(
            f"This demo allows {limit} generations per session. "
            "Please run it locally to continue -- see the repository README."
        )
