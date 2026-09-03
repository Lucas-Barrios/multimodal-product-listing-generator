"""Prompt and message construction."""

from __future__ import annotations

import json

from product_generator.models import TITLE_MAX_CHARS
from product_generator.prompts import (
    RESPONSE_SCHEMA,
    build_listing_prompt,
    build_messages,
    build_product_prompt,
    format_response_schema,
)


def test_prompt_contains_product_fields(product):
    prompt = build_product_prompt(product)
    assert "Turtle Check Men Navy Blue Shirt" in prompt
    assert "Apparel" in prompt
    assert "Navy Blue, Fall, Casual" in prompt


def test_prompt_formats_price_to_two_decimals():
    prompt = build_listing_prompt("Shirt", 7.5, "Apparel")
    assert "$7.50" in prompt


def test_prompt_states_every_quality_requirement(product):
    prompt = build_product_prompt(product)
    assert f"{TITLE_MAX_CHARS} characters max" in prompt
    assert "150-200 words" in prompt
    assert "5-7 items" in prompt
    assert "10-15 keywords" in prompt


def test_prompt_defaults_missing_additional_info():
    assert "Not specified" in build_listing_prompt("Shirt", 10.0, "Apparel")


def test_response_schema_is_valid_json():
    assert json.loads(format_response_schema()) == RESPONSE_SCHEMA


def test_messages_embed_image_and_prompt():
    messages = build_messages("QUJD", "the prompt")
    assert len(messages) == 1
    content = messages[0]["content"]
    assert messages[0]["role"] == "user"
    assert content[0]["image_url"]["url"] == "data:image/jpeg;base64,QUJD"
    assert content[1] == {"type": "text", "text": "the prompt"}
