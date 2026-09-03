"""Demo safety: upload validation, secret containment and error handling.

The demo is the only publicly reachable surface, so these tests assert the
properties that matter when strangers can send it files.
"""

from __future__ import annotations

import sys
import types
from contextlib import contextmanager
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


# -- configuration resolution -------------------------------------------
#
# DEMO_MODE resolves in a fixed order: process environment, then server-side
# Streamlit secrets, then the deterministic default. streamlit is not installed
# in the verified test environment, so the secrets path is exercised by
# injecting a stand-in module -- which also proves the app never hard-depends on
# streamlit being importable.


class _FakeSecrets(dict):
    """Stands in for ``st.secrets``, which is a mapping with ``.get``."""


@contextmanager
def _streamlit_secrets(**values):
    """Install a fake ``streamlit`` module exposing ``st.secrets``."""
    module = types.ModuleType("streamlit")
    module.secrets = _FakeSecrets(values)  # type: ignore[attr-defined]
    previous = sys.modules.get("streamlit")
    sys.modules["streamlit"] = module
    try:
        yield
    finally:
        if previous is None:
            del sys.modules["streamlit"]
        else:
            sys.modules["streamlit"] = previous


@contextmanager
def _streamlit_unavailable():
    """Make ``import streamlit`` fail, as it does in a bare test environment."""
    previous = sys.modules.get("streamlit")
    sys.modules["streamlit"] = None  # type: ignore[assignment]
    try:
        yield
    finally:
        if previous is None:
            del sys.modules["streamlit"]
        else:
            sys.modules["streamlit"] = previous


def test_mode_defaults_to_deterministic_with_no_env_and_no_secret(monkeypatch):
    """Neither source configured: the safe default, not live."""
    monkeypatch.delenv("DEMO_MODE", raising=False)
    import app

    with _streamlit_unavailable():
        assert app.demo_mode() == "deterministic"
        assert app.is_deterministic() is True


def test_mode_defaults_to_deterministic_when_secrets_lack_the_key(monkeypatch):
    """Streamlit present with a secrets store that has no DEMO_MODE entry."""
    monkeypatch.delenv("DEMO_MODE", raising=False)
    import app

    with _streamlit_secrets(OPENAI_API_KEY="sk-example-unused-0123456789"):
        assert app.demo_mode() == "deterministic"
        assert app.is_deterministic() is True


def test_deterministic_mode_from_environment(monkeypatch):
    monkeypatch.setenv("DEMO_MODE", "deterministic")
    import app

    with _streamlit_unavailable():
        assert app.demo_mode() == "deterministic"
        assert app.is_deterministic() is True


def test_live_mode_from_environment(monkeypatch):
    monkeypatch.setenv("DEMO_MODE", "live")
    import app

    with _streamlit_unavailable():
        assert app.demo_mode() == "live"
        assert app.is_deterministic() is False


def test_deterministic_mode_from_streamlit_secrets(monkeypatch):
    """No environment variable: the secret decides."""
    monkeypatch.delenv("DEMO_MODE", raising=False)
    import app

    with _streamlit_secrets(DEMO_MODE="deterministic"):
        assert app.demo_mode() == "deterministic"
        assert app.is_deterministic() is True


def test_live_mode_from_streamlit_secrets(monkeypatch):
    """Live mode is opt-in and can be selected by a server-side secret alone."""
    monkeypatch.delenv("DEMO_MODE", raising=False)
    import app

    with _streamlit_secrets(DEMO_MODE="live"):
        assert app.demo_mode() == "live"
        assert app.is_deterministic() is False


def test_environment_takes_precedence_over_secrets(monkeypatch):
    """Process environment is the first source, so it overrides a secret."""
    monkeypatch.setenv("DEMO_MODE", "deterministic")
    import app

    with _streamlit_secrets(DEMO_MODE="live"):
        assert app.demo_mode() == "deterministic"


@pytest.mark.parametrize(
    "raw",
    ["  live  ", "LIVE", "Live", "\tlive\n"],
)
def test_mode_normalises_whitespace_and_case_from_environment(monkeypatch, raw):
    monkeypatch.setenv("DEMO_MODE", raw)
    import app

    with _streamlit_unavailable():
        assert app.demo_mode() == "live"


@pytest.mark.parametrize("raw", ["  DETERMINISTIC ", "Deterministic", "deterministic\n"])
def test_mode_normalises_deterministic_from_secrets(monkeypatch, raw):
    monkeypatch.delenv("DEMO_MODE", raising=False)
    import app

    with _streamlit_secrets(DEMO_MODE=raw):
        assert app.demo_mode() == "deterministic"


@pytest.mark.parametrize("raw", ["", "   ", "\t\n"])
def test_blank_mode_falls_back_to_deterministic(monkeypatch, raw):
    """A set-but-empty variable is treated as unset, not as an error."""
    monkeypatch.setenv("DEMO_MODE", raw)
    import app

    with _streamlit_unavailable():
        assert app.demo_mode() == "deterministic"


@pytest.mark.parametrize("raw", ["production", "mock", "LIVEE", "true", "1", "offline"])
def test_unsupported_mode_raises_a_safe_configuration_error(monkeypatch, raw):
    """Fail closed and loudly: never coerce an unknown value into a mode."""
    monkeypatch.setenv("DEMO_MODE", raw)
    import app

    with _streamlit_unavailable(), pytest.raises(app.UnsafeConfiguration) as caught:
        app.demo_mode()

    message = str(caught.value)
    assert "DEMO_MODE" in message
    assert "deterministic" in message
    # The rejected value is not echoed back into the message or the log.
    assert raw not in message


def test_unsupported_mode_from_secrets_also_raises(monkeypatch):
    monkeypatch.delenv("DEMO_MODE", raising=False)
    import app

    with _streamlit_secrets(DEMO_MODE="production"), pytest.raises(app.UnsafeConfiguration):
        app.demo_mode()


def test_unsupported_mode_never_resolves_to_live(monkeypatch):
    """is_deterministic must not report a misconfiguration as live mode."""
    monkeypatch.setenv("DEMO_MODE", "livee")
    import app

    with _streamlit_unavailable(), pytest.raises(app.UnsafeConfiguration):
        app.is_deterministic()


def test_misconfiguration_yields_a_safe_render_message(monkeypatch):
    """The render path fails closed with a message and no mode."""
    monkeypatch.setenv("DEMO_MODE", "production")
    import app

    with _streamlit_unavailable():
        mode, error = app.resolved_mode_or_error()

    assert mode is None
    assert error is not None and "DEMO_MODE" in error


def test_valid_mode_yields_no_render_error(monkeypatch):
    monkeypatch.setenv("DEMO_MODE", "live")
    import app

    with _streamlit_unavailable():
        mode, error = app.resolved_mode_or_error()

    assert mode == "live"
    assert error is None


def test_misconfiguration_is_reported_as_configuration_not_a_transient_error(monkeypatch):
    """A bad DEMO_MODE surfaces through generate() as a safe config message."""
    monkeypatch.setenv("DEMO_MODE", "production")
    import app

    from product_generator.fixtures import load_dataset

    with _streamlit_unavailable():
        result = app.generate(load_dataset("v1").get("shirt_001").to_product())

    assert result["ok"] is False
    assert "not configured correctly" in result["message"]
    assert "production" not in result["message"]


# -- credential handling ------------------------------------------------


def test_api_key_is_read_from_the_environment(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "  sk-example-env-key-0123456789  ")
    import app

    with _streamlit_unavailable():
        assert app.get_api_key() == "sk-example-env-key-0123456789"


def test_api_key_is_read_from_streamlit_secrets_when_env_is_absent(monkeypatch):
    """Preserved behaviour: secrets are the deployment's key source."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    import app

    with _streamlit_secrets(OPENAI_API_KEY="  sk-example-secret-key-0123456789 "):
        assert app.get_api_key() == "sk-example-secret-key-0123456789"


def test_api_key_is_none_when_no_source_provides_one(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    import app

    with _streamlit_unavailable():
        assert app.get_api_key() is None
    with _streamlit_secrets():
        assert app.get_api_key() is None


def test_blank_api_key_is_treated_as_missing(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "   ")
    import app

    with _streamlit_secrets(OPENAI_API_KEY="   "):
        assert app.get_api_key() is None


def test_live_mode_from_secrets_without_a_key_fails_safely(monkeypatch):
    """Live selected, no credential anywhere: a safe message, no network call."""
    monkeypatch.delenv("DEMO_MODE", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    import app

    from product_generator.fixtures import load_dataset

    with _streamlit_secrets(DEMO_MODE="live"):
        result = app.generate(load_dataset("v1").get("shirt_001").to_product())

    assert result["ok"] is False
    assert "not configured" in result["message"]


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


# -- credential containment in logs and rendered output ------------------


def test_no_secret_value_reaches_the_logs_in_any_mode(monkeypatch, caplog):
    """Neither the key nor the mode secret may appear in a log record.

    Runs at DEBUG so nothing is hidden by level filtering, and covers the
    misconfiguration path, which is the one that handles an unexpected value.
    """
    import logging

    from product_generator.fixtures import load_dataset
    from product_generator.logging_utils import LOGGER_NAME, configure_logging

    key = "sk-example-must-never-be-logged-0123456789"
    monkeypatch.setenv("OPENAI_API_KEY", key)
    import app

    configure_logging("DEBUG")
    product = load_dataset("v1").get("shirt_001").to_product()

    with caplog.at_level(logging.DEBUG, logger=LOGGER_NAME):
        monkeypatch.setenv("DEMO_MODE", "deterministic")
        app.generate(product)

        with _streamlit_secrets(DEMO_MODE="live", OPENAI_API_KEY=key):
            monkeypatch.delenv("DEMO_MODE", raising=False)
            app.generate(product)

        monkeypatch.setenv("DEMO_MODE", "production-secret-value")
        with _streamlit_unavailable():
            app.generate(product)
            app.resolved_mode_or_error()

    logged = "\n".join(record.getMessage() for record in caplog.records)
    assert key not in logged
    assert "sk-example-must-never-be-logged" not in logged
    assert "production-secret-value" not in logged
    assert "authorization" not in logged.lower()


def test_rendered_result_contains_no_secret_from_either_source(monkeypatch):
    """Everything generate() returns is rendered, so it must carry no secret."""
    import json

    from product_generator.fixtures import load_dataset

    env_key = "sk-example-env-never-rendered-0123456789"
    secret_key = "sk-example-secret-never-rendered-0123456789"
    monkeypatch.delenv("DEMO_MODE", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", env_key)
    import app

    product = load_dataset("v1").get("shirt_001").to_product()

    with _streamlit_secrets(DEMO_MODE="deterministic", OPENAI_API_KEY=secret_key):
        rendered = json.dumps(app.generate(product))

    assert env_key not in rendered
    assert secret_key not in rendered
    assert "sk-" not in rendered
    assert "base64," not in rendered
    assert "authorization" not in rendered.lower()


def test_configuration_error_message_leaks_no_secret_value(monkeypatch):
    """The safe configuration error must not echo the rejected value."""
    monkeypatch.delenv("DEMO_MODE", raising=False)
    import app

    with (
        _streamlit_secrets(DEMO_MODE="super-secret-mode-name"),
        pytest.raises(app.UnsafeConfiguration) as caught,
    ):
        app.demo_mode()

    assert "super-secret-mode-name" not in str(caught.value)


# -- deterministic mode makes no network calls --------------------------


def test_deterministic_mode_opens_no_socket(monkeypatch):
    """Assert directly against socket use, not just against a passing result.

    conftest blocks connections process-wide, but this test also proves no
    attempt is made -- a blocked attempt and no attempt are different claims.
    """
    import socket

    from product_generator.fixtures import load_dataset

    attempts: list[str] = []

    def record(name):
        def guard(*args, **kwargs):
            attempts.append(name)
            raise AssertionError(f"deterministic mode attempted network access via {name}")

        return guard

    monkeypatch.setattr(socket.socket, "connect", record("socket.connect"))
    monkeypatch.setattr(socket.socket, "connect_ex", record("socket.connect_ex"))
    monkeypatch.setattr(socket, "create_connection", record("create_connection"))
    monkeypatch.setattr(socket, "getaddrinfo", record("getaddrinfo"))

    monkeypatch.setenv("DEMO_MODE", "deterministic")
    import app

    product = load_dataset("v1").get("shirt_001").to_product()
    result = app.generate(product)

    assert result["ok"] is True
    assert attempts == []


def test_deterministic_mode_from_secrets_opens_no_socket(monkeypatch):
    """The secrets-configured path must be as offline as the env-configured one."""
    import socket

    from product_generator.fixtures import load_dataset

    def guard(*args, **kwargs):
        raise AssertionError("deterministic mode attempted network access")

    monkeypatch.setattr(socket.socket, "connect", guard)
    monkeypatch.setattr(socket.socket, "connect_ex", guard)
    monkeypatch.setattr(socket, "create_connection", guard)
    monkeypatch.setattr(socket, "getaddrinfo", guard)

    monkeypatch.delenv("DEMO_MODE", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    import app

    with _streamlit_secrets(DEMO_MODE="deterministic"):
        result = app.generate(load_dataset("v1").get("shirt_001").to_product())

    assert result["ok"] is True
    assert result["mode"] == "deterministic"


def test_deterministic_mode_never_builds_a_real_transport(monkeypatch):
    """The offline fake is used, so no provider SDK client is constructed."""
    monkeypatch.setenv("DEMO_MODE", "deterministic")
    import app

    from product_generator.mock import FakeOpenAIClient

    def forbidden(**kwargs):
        raise AssertionError("deterministic mode must not build a live client")

    monkeypatch.setattr("product_generator.openai_client.build_openai_client", forbidden)

    client = app.build_client("gpt-4o")
    assert isinstance(client.client, FakeOpenAIClient)


def test_default_configuration_needs_no_key_and_no_network(monkeypatch):
    """The deployed default: nothing configured at all still works offline."""
    import socket

    from product_generator.fixtures import load_dataset

    def guard(*args, **kwargs):
        raise AssertionError("the default configuration attempted network access")

    monkeypatch.setattr(socket.socket, "connect", guard)
    monkeypatch.setattr(socket, "create_connection", guard)
    monkeypatch.setattr(socket, "getaddrinfo", guard)

    monkeypatch.delenv("DEMO_MODE", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    import app

    with _streamlit_unavailable():
        result = app.generate(load_dataset("v1").get("shirt_001").to_product())

    assert result["ok"] is True
    assert result["mode"] == "deterministic"
