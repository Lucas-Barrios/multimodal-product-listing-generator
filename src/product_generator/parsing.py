"""Response parsing and image encoding.

Separated from batch orchestration so every failure mode -- markdown fences,
malformed JSON, missing fields, wrong shapes -- is directly testable.
"""

from __future__ import annotations

import base64
import json
from io import BytesIO
from typing import Any

from pydantic import ValidationError

from .models import ProductListing


class ParseError(ValueError):
    """Raised when a model response cannot be turned into a valid listing."""


def encode_image(image: Any) -> str:
    """Encode a PIL-style image as a base64 JPEG string."""
    save = getattr(image, "save", None)
    if not callable(save):
        raise ParseError(
            f"expected an image object with a save() method, got {type(image).__name__}"
        )

    buffer = BytesIO()
    try:
        save(buffer, format="JPEG")
    except OSError as error:
        raise ParseError(f"image could not be encoded as JPEG: {error}") from error
    buffer.seek(0)
    return base64.b64encode(buffer.read()).decode("utf-8")


def extract_json_text(raw_text: str) -> str:
    """Pull the JSON body out of a plain or markdown-fenced response."""
    if not isinstance(raw_text, str):
        raise ParseError(f"expected response text as a string, got {type(raw_text).__name__}")

    text = raw_text.strip()
    if "```json" in text:
        return text.split("```json", 1)[1].split("```", 1)[0].strip()
    if "```" in text:
        return text.split("```", 1)[1].split("```", 1)[0].strip()
    return text


def get_response_text(response: Any) -> str:
    """Read message content from an SDK response object or a plain dict."""
    try:
        if isinstance(response, dict):
            content = response["choices"][0]["message"]["content"]
        else:
            content = response.choices[0].message.content
    except (AttributeError, IndexError, KeyError, TypeError) as error:
        raise ParseError(f"response did not contain choices[0].message.content: {error}") from error

    if not isinstance(content, str):
        raise ParseError(f"response content must be a string, got {type(content).__name__}")
    return content


def parse_listing(response: Any) -> ProductListing:
    """Parse and strictly validate a model response into a listing.

    This is the safety boundary: even when structured output is requested, the
    result is re-validated here before anything downstream trusts it.
    """
    raw_text = get_response_text(response)
    json_text = extract_json_text(raw_text)

    try:
        payload = json.loads(json_text)
    except json.JSONDecodeError as error:
        raise ParseError(
            f"model did not return valid JSON (line {error.lineno}, "
            f"column {error.colno}): {error.msg}"
        ) from error

    if not isinstance(payload, dict):
        raise ParseError(f"expected a JSON object, got {type(payload).__name__}")

    try:
        return ProductListing.model_validate(payload)
    except ValidationError as error:
        raise ParseError(f"listing failed schema validation: {error}") from error
