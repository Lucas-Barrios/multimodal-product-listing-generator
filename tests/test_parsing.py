"""Image encoding and defensive response parsing."""

from __future__ import annotations

import base64
import json

import pytest

from product_generator.parsing import (
    ParseError,
    encode_image,
    extract_json_text,
    get_response_text,
    parse_listing,
)


def _response(content):
    return {"choices": [{"message": {"content": content}}]}


class TestEncodeImage:
    def test_encodes_to_valid_base64_jpeg(self, sample_image):
        encoded = encode_image(sample_image)
        raw = base64.b64decode(encoded)
        assert raw.startswith(b"\xff\xd8")  # JPEG SOI marker

    def test_is_deterministic_for_the_same_image(self, sample_image):
        assert encode_image(sample_image) == encode_image(sample_image)

    def test_rejects_object_without_save(self):
        with pytest.raises(ParseError, match="save\\(\\) method"):
            encode_image("not an image")

    def test_wraps_pil_failure(self):
        class Broken:
            def save(self, *args, **kwargs):
                raise OSError("cannot write mode RGBA as JPEG")

        with pytest.raises(ParseError, match="could not be encoded"):
            encode_image(Broken())


class TestExtractJsonText:
    def test_plain_json_passes_through(self):
        assert extract_json_text('{"a": 1}') == '{"a": 1}'

    def test_strips_json_fence(self):
        assert extract_json_text('```json\n{"a": 1}\n```') == '{"a": 1}'

    def test_strips_bare_fence(self):
        assert extract_json_text('```\n{"a": 1}\n```') == '{"a": 1}'

    def test_strips_surrounding_whitespace(self):
        assert extract_json_text('   {"a": 1}  ') == '{"a": 1}'

    def test_rejects_non_string(self):
        with pytest.raises(ParseError, match="string"):
            extract_json_text(None)


class TestGetResponseText:
    def test_reads_from_dict(self):
        assert get_response_text(_response("hello")) == "hello"

    def test_reads_from_object(self, fake_transport):
        response = fake_transport.chat.completions.create(messages=[])
        assert isinstance(get_response_text(response), str)

    def test_rejects_missing_choices(self):
        with pytest.raises(ParseError, match="choices"):
            get_response_text({"choices": []})

    def test_rejects_wrong_shape(self):
        with pytest.raises(ParseError):
            get_response_text({"unexpected": True})

    def test_rejects_non_string_content(self):
        with pytest.raises(ParseError, match="must be a string"):
            get_response_text(_response({"nested": "object"}))


class TestParseListing:
    def test_parses_plain_json(self, valid_listing_payload):
        listing = parse_listing(_response(json.dumps(valid_listing_payload)))
        assert listing.title == valid_listing_payload["title"]

    def test_parses_markdown_fenced_json(self, valid_listing_payload):
        body = f"```json\n{json.dumps(valid_listing_payload)}\n```"
        assert parse_listing(_response(body)).title

    def test_rejects_malformed_json(self):
        with pytest.raises(ParseError, match="valid JSON"):
            parse_listing(_response("{not json"))

    def test_rejects_non_object_json(self):
        with pytest.raises(ParseError, match="JSON object"):
            parse_listing(_response("[1, 2, 3]"))

    def test_rejects_missing_fields(self):
        with pytest.raises(ParseError, match="schema validation"):
            parse_listing(_response('{"title": "Only a title"}'))

    def test_rejects_listing_violating_quality_rules(self, valid_listing_payload):
        payload = {**valid_listing_payload, "description": "far too short"}
        with pytest.raises(ParseError, match="schema validation"):
            parse_listing(_response(json.dumps(payload)))
