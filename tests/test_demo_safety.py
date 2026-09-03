"""Demo safety: upload validation, secret containment and error handling.

The demo is the only publicly reachable surface, so these tests assert the
properties that matter when strangers can send it files.
"""

from __future__ import annotations

import sys
from io import BytesIO
from pathlib import Path

import pytest

DEMO_DIR = Path(__file__).resolve().parents[1] / "demo"
if str(DEMO_DIR) not in sys.path:
    sys.path.insert(0, str(DEMO_DIR))

from upload_guard import (  # noqa: E402
    ALLOWED_FORMATS,
    MAX_UPLOAD_BYTES,
    SESSION_REQUEST_LIMIT,
    UploadRejected,
    check_rate_limit,
    has_exif,
    validate_upload,
)


def _image_bytes(fmt="PNG", size=(64, 64), colour=(200, 30, 30), exif=None):
    from PIL import Image

    image = Image.new("RGB", size, colour)
    buffer = BytesIO()
    if exif is not None:
        image.save(buffer, fmt, exif=exif)
    else:
        image.save(buffer, fmt)
    return buffer.getvalue()


# -- file type ----------------------------------------------------------


def test_accepts_supported_formats():
    for fmt, name in (("PNG", "a.png"), ("JPEG", "a.jpg"), ("WEBP", "a.webp")):
        result = validate_upload(_image_bytes(fmt), name)
        assert result.source_format in ALLOWED_FORMATS


def test_rejects_a_disallowed_extension():
    with pytest.raises(UploadRejected, match="Unsupported file type"):
        validate_upload(b"%PDF-1.4", "document.pdf")


def test_rejects_a_non_image_with_an_image_extension():
    with pytest.raises(UploadRejected, match="could not be read as an image"):
        validate_upload(b"this is not an image at all", "a.png")


def test_rejects_a_renamed_executable():
    with pytest.raises(UploadRejected):
        validate_upload(b"MZ\x90\x00" + b"\x00" * 512, "payload.png")


def test_rejects_an_empty_file():
    with pytest.raises(UploadRejected, match="empty"):
        validate_upload(b"", "a.png")


def test_rejects_svg_which_can_carry_script():
    svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    with pytest.raises(UploadRejected):
        validate_upload(svg, "a.svg")


# -- file size and dimensions -------------------------------------------


def test_rejects_an_oversized_file():
    with pytest.raises(UploadRejected, match="larger than"):
        validate_upload(b"x" * (MAX_UPLOAD_BYTES + 1), "a.png")


def test_size_limit_is_configurable_and_enforced():
    with pytest.raises(UploadRejected, match="larger than"):
        validate_upload(_image_bytes(), "a.png", max_bytes=10)


def test_rejects_a_tiny_image():
    with pytest.raises(UploadRejected, match="too small"):
        validate_upload(_image_bytes(size=(4, 4)), "a.png")


def test_rejects_an_enormous_image():
    with pytest.raises(UploadRejected, match="too large"):
        validate_upload(_image_bytes(size=(7000, 20)), "a.png")


# -- privacy ------------------------------------------------------------


def test_exif_is_stripped_from_an_accepted_upload():
    from PIL import Image

    image = Image.new("RGB", (80, 80), (10, 120, 60))
    exif = image.getexif()
    exif[271] = "SecretCameraMake"
    exif[305] = "PrivateSoftware"

    payload = _image_bytes("JPEG", exif=exif.tobytes())
    assert has_exif(Image.open(BytesIO(payload))), "the fixture must carry EXIF to be meaningful"

    result = validate_upload(payload, "photo.jpg")
    assert has_exif(result.image) is False
    assert b"SecretCameraMake" not in result.image.tobytes()


def test_validated_image_is_pixels_only():
    result = validate_upload(_image_bytes(), "a.png")
    assert result.image.mode == "RGB"
    assert not getattr(result.image, "info", {}).get("exif")


# -- rate limiting ------------------------------------------------------


def test_rate_limit_allows_then_blocks():
    check_rate_limit(0)
    check_rate_limit(SESSION_REQUEST_LIMIT - 1)
    with pytest.raises(UploadRejected, match="per session"):
        check_rate_limit(SESSION_REQUEST_LIMIT)


# -- generation path ----------------------------------------------------


def test_deterministic_mode_is_the_default(monkeypatch):
    monkeypatch.delenv("DEMO_MODE", raising=False)
    import app

    assert app.is_deterministic() is True


def test_deterministic_generation_needs_no_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("DEMO_MODE", "deterministic")
    import app

    from product_generator.fixtures import load_dataset

    product = load_dataset("v1").get("shirt_001").to_product()
    result = app.generate(product)

    assert result["ok"] is True
    assert result["quality"]["quality_checks_passed"] is True
    assert result["mode"] == "deterministic"


def test_generated_output_is_schema_valid(monkeypatch):
    monkeypatch.setenv("DEMO_MODE", "deterministic")
    import app

    from product_generator.fixtures import load_dataset
    from product_generator.models import ProductListing

    product = load_dataset("v1").get("shirt_001").to_product()
    listing = app.generate(product)["listing"]
    assert ProductListing.model_validate(listing)


def test_result_never_contains_a_key_or_image_payload(monkeypatch):
    import json

    monkeypatch.setenv("DEMO_MODE", "deterministic")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-example-should-never-be-echoed-01234")
    import app

    from product_generator.fixtures import load_dataset

    product = load_dataset("v1").get("shirt_001").to_product()
    text = json.dumps(app.generate(product))

    assert "sk-example-should-never-be-echoed" not in text
    assert "base64," not in text
    assert "authorization" not in text.lower()


def test_failures_return_a_safe_message_not_a_stack_trace(monkeypatch):
    monkeypatch.setenv("DEMO_MODE", "live")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-example-not-a-real-key-abcdefghij")
    import app

    def explode(model):
        raise RuntimeError("connection to internal-host-9 failed: token sk-example-abc123")

    monkeypatch.setattr(app, "build_client", explode)

    from product_generator.fixtures import load_dataset

    result = app.generate(load_dataset("v1").get("shirt_001").to_product())

    assert result["ok"] is False
    assert "internal-host-9" not in result["message"]
    assert "sk-example-abc123" not in result["message"]
    assert "Traceback" not in result["message"]


def test_error_categories_map_to_user_safe_messages():
    import app

    for category in ("rate_limit", "authentication", "timeout", "unknown"):
        message = app._category_message(category)
        assert message and "sk-" not in message and "Traceback" not in message


def test_live_mode_without_a_key_fails_safely(monkeypatch):
    monkeypatch.setenv("DEMO_MODE", "live")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    import app

    monkeypatch.setattr(app, "get_api_key", lambda: None)

    from product_generator.fixtures import load_dataset

    result = app.generate(load_dataset("v1").get("shirt_001").to_product())
    assert result["ok"] is False
    assert "not configured" in result["message"]


def test_demo_does_not_write_uploads_to_disk(monkeypatch, tmp_path):
    """No persistence by default: a generation must create no files."""
    monkeypatch.setenv("DEMO_MODE", "deterministic")
    monkeypatch.chdir(tmp_path)
    import app

    from product_generator.fixtures import load_dataset

    before = set(tmp_path.rglob("*"))
    app.generate(load_dataset("v1").get("shirt_001").to_product())
    assert set(tmp_path.rglob("*")) == before


def test_demo_source_contains_no_hardcoded_credentials():
    for path in (DEMO_DIR / "app.py", DEMO_DIR / "upload_guard.py"):
        text = path.read_text()
        assert "sk-" not in text
        assert "api_key=" not in text.replace("api_key=api_key", "")
