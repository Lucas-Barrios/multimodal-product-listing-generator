"""Guarantees that images, keys and prompts never reach the logs."""

from __future__ import annotations

import base64
import logging
import re

from product_generator.logging_utils import (
    REDACTED,
    RedactingFilter,
    configure_logging,
    redact,
    safe_message_summary,
)
from product_generator.prompts import build_messages

BIG_PAYLOAD = base64.b64encode(b"x" * 900).decode()


class TestRedact:
    def test_removes_base64_image_data_uri(self):
        cleaned = redact(f"url=data:image/jpeg;base64,{BIG_PAYLOAD}")
        assert BIG_PAYLOAD not in cleaned
        assert REDACTED in cleaned

    def test_removes_api_key_but_keeps_a_prefix(self):
        cleaned = redact("key sk-proj-EXAMPLEFGHIJKLMNOP used")
        assert "EXAMPLEFGHIJKLMNOP" not in cleaned
        assert "sk-p" in cleaned

    def test_removes_authorization_header(self):
        cleaned = redact("Authorization: Bearer supersecrettokenvalue")
        assert "supersecrettokenvalue" not in cleaned

    def test_removes_long_bare_blob(self):
        assert BIG_PAYLOAD not in redact(BIG_PAYLOAD)

    def test_leaves_ordinary_text_untouched(self):
        assert redact("product id=15970 attempts=2") == "product id=15970 attempts=2"


class TestRedactingFilter:
    def test_filter_scrubs_the_rendered_record(self, caplog):
        logger = logging.getLogger("redaction-test")
        logger.addFilter(RedactingFilter())
        with caplog.at_level(logging.DEBUG, logger="redaction-test"):
            logger.debug("payload %s", f"data:image/jpeg;base64,{BIG_PAYLOAD}")
        assert BIG_PAYLOAD not in caplog.text
        assert REDACTED in caplog.text


class TestSafeMessageSummary:
    def test_summary_reports_sizes_not_content(self):
        messages = build_messages(BIG_PAYLOAD, "a secret prompt body")
        summary = safe_message_summary(messages)
        assert summary == {
            "messages": 1,
            "text_parts": 1,
            "text_chars": len("a secret prompt body"),
            "image_parts": 1,
            "image_bytes": (len(BIG_PAYLOAD) * 3) // 4,
        }
        rendered = str(summary)
        assert BIG_PAYLOAD not in rendered
        assert "a secret prompt body" not in rendered

    def test_handles_plain_string_content(self):
        summary = safe_message_summary([{"role": "user", "content": "hello"}])
        assert summary["text_parts"] == 1 and summary["image_parts"] == 0


class TestConfiguredLoggingEndToEnd:
    def test_debug_run_never_writes_image_bytes_to_the_log_file(self, tmp_path):
        """The strongest guarantee: a full DEBUG mock run, log file inspected."""
        from product_generator.pipeline import PipelineConfig, run_pipeline

        log_file = tmp_path / "run.log"
        configure_logging("DEBUG", log_file)
        try:
            run_pipeline(
                config=PipelineConfig(
                    num_products=2,
                    request_delay=0.0,
                    output_path=tmp_path / "out.json",
                    mock=True,
                )
            )
        finally:
            for handler in list(logging.getLogger("product_generator").handlers):
                handler.close()

        contents = log_file.read_text()
        assert "base64," not in contents
        assert "expert e-commerce copywriter" not in contents  # no full prompt
        assert "image_bytes" in contents  # safe metadata is present
        # No long unbroken blob survived.
        assert not any(len(token) > 120 and token.isalnum() for token in contents.split())

    def test_configure_logging_replaces_handlers_and_does_not_duplicate(self, tmp_path):
        logger = configure_logging("INFO", tmp_path / "a.log")
        first = len(logger.handlers)
        logger = configure_logging("INFO", tmp_path / "b.log")
        assert len(logger.handlers) == first
        for handler in list(logger.handlers):
            handler.close()


def test_no_base64_image_data_reaches_logs_during_a_benchmark(caplog, tmp_path):
    """A benchmark encodes real images; none of that may reach a log record."""
    import logging

    from product_generator.live_benchmark import LiveConfig, run_live_benchmark
    from product_generator.mock import FakeOpenAIClient
    from product_generator.openai_client import OpenAIClient

    logger = configure_logging("DEBUG")
    for handler in logger.handlers:
        handler.addFilter(RedactingFilter())

    with caplog.at_level(logging.DEBUG, logger="product_generator"):
        run_live_benchmark(
            LiveConfig(
                model="gpt-4o", max_examples=2, max_cost_usd=1.0, output=tmp_path / "r.jsonl"
            ),
            client=OpenAIClient(client=FakeOpenAIClient(), model="gpt-4o"),
        )

    text = "\n".join(record.getMessage() for record in caplog.records)
    assert "base64," not in text
    assert not re.search(r"[A-Za-z0-9+/]{200,}={0,2}", text)


def test_demo_generation_logs_no_image_payload(caplog, monkeypatch):
    import logging
    import sys
    from pathlib import Path

    demo_dir = Path(__file__).resolve().parents[1] / "demo"
    if str(demo_dir) not in sys.path:
        sys.path.insert(0, str(demo_dir))

    monkeypatch.setenv("DEMO_MODE", "deterministic")
    import app

    from product_generator.fixtures import load_dataset

    logger = configure_logging("DEBUG")
    for handler in logger.handlers:
        handler.addFilter(RedactingFilter())

    with caplog.at_level(logging.DEBUG, logger="product_generator"):
        app.generate(load_dataset("v1").get("shirt_001").to_product())

    text = "\n".join(record.getMessage() for record in caplog.records)
    assert "base64," not in text
    assert not re.search(r"[A-Za-z0-9+/]{200,}={0,2}", text)
