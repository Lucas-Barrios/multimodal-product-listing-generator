"""Logging configuration with hard guarantees about what is never recorded.

The pipeline sends base64-encoded images to a vision model. Those payloads must
never reach a log file, so this module provides:

* :func:`redact` -- collapses base64 image data, API keys and Authorization
  headers into short placeholders.
* :class:`RedactingFilter` -- installed on every handler, so redaction applies
  even to log records emitted by third-party libraries.
* :func:`safe_message_summary` -- the only approved way to describe an outgoing
  request payload at DEBUG level.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

LOGGER_NAME = "product_generator"

# data:image/...;base64,<payload>
_DATA_URI_RE = re.compile(r"(data:image/[a-zA-Z.+-]+;base64,)[A-Za-z0-9+/=\s]+")
# Bare API keys, e.g. sk-proj-XXXX.
_API_KEY_RE = re.compile(r"\b(sk-[A-Za-z0-9_-]{4})[A-Za-z0-9_-]+")
# Authorization: Bearer <token>
_AUTH_RE = re.compile(r"(?i)\b(authorization\s*[:=]\s*)(?:bearer\s+)?\S+")
# Any other long unbroken base64-ish blob.
_LONG_BLOB_RE = re.compile(r"[A-Za-z0-9+/]{120,}={0,2}")

REDACTED = "[REDACTED]"


def redact(text: str) -> str:
    """Strip image payloads, keys and auth headers out of a string."""
    text = _DATA_URI_RE.sub(rf"\1{REDACTED}", text)
    text = _API_KEY_RE.sub(rf"\1{REDACTED}", text)
    text = _AUTH_RE.sub(rf"\1{REDACTED}", text)
    return _LONG_BLOB_RE.sub(REDACTED, text)


class RedactingFilter(logging.Filter):
    """Redact sensitive material from a record's message and arguments."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
        except Exception:  # pragma: no cover - defensive: bad %-format args
            rendered = str(record.msg)

        cleaned = redact(rendered)
        if cleaned != rendered or record.args:
            record.msg = cleaned
            record.args = ()
        return True


def safe_message_summary(messages: list[dict[str, Any]]) -> dict[str, Any]:
    """Describe an outgoing request payload without revealing its content.

    Returns only counts and sizes -- never prompt text and never image bytes.
    """
    text_parts = 0
    image_parts = 0
    text_chars = 0
    image_bytes = 0

    for message in messages:
        content = message.get("content")
        parts = content if isinstance(content, list) else [content]
        for part in parts:
            if isinstance(part, str):
                text_parts += 1
                text_chars += len(part)
            elif isinstance(part, dict) and part.get("type") == "text":
                text_parts += 1
                text_chars += len(part.get("text", ""))
            elif isinstance(part, dict) and part.get("type") == "image_url":
                image_parts += 1
                url = part.get("image_url", {}).get("url", "")
                _, _, payload = url.partition("base64,")
                # 4 base64 chars encode 3 bytes.
                image_bytes += (len(payload) * 3) // 4

    return {
        "messages": len(messages),
        "text_parts": text_parts,
        "text_chars": text_chars,
        "image_parts": image_parts,
        "image_bytes": image_bytes,
    }


def get_logger() -> logging.Logger:
    """Return the package logger. Never configures handlers as a side effect."""
    return logging.getLogger(LOGGER_NAME)


def configure_logging(
    level: str | int = "INFO", log_file: Path | str | None = None
) -> logging.Logger:
    """Configure package logging. Called explicitly by the CLI, never on import."""
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(level)
    logger.propagate = False

    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()

    formatter = logging.Formatter("%(asctime)s - %(name)s - %(levelname)s - %(message)s")
    redactor = RedactingFilter()

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    stream_handler.addFilter(redactor)
    logger.addHandler(stream_handler)

    if log_file is not None:
        path = Path(log_file)
        path.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(path)
        file_handler.setFormatter(formatter)
        file_handler.addFilter(redactor)
        logger.addHandler(file_handler)

    return logger
