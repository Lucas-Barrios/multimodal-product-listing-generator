"""Batch orchestration: mixed outcomes, summaries, file output, mock guarantees."""

from __future__ import annotations

import json

import pytest

from product_generator.models import ProductData
from product_generator.openai_client import OpenAIClient
from product_generator.pipeline import (
    PipelineConfig,
    build_client,
    config_to_dict,
    generate_listing,
    load_products,
    process_products,
    run_pipeline,
    save_records,
    summarize,
)


class Boom(Exception):
    status_code = 401


class TestGenerateListing:
    def test_success_record_carries_listing_quality_and_metadata(self, product, client):
        record = generate_listing(product, client)
        assert record["status"] == "success"
        assert record["id"] == product.id
        assert record["quality"]["quality_checks_passed"] is True
        assert record["api"]["attempts"] == 1

    def test_handles_markdown_fenced_response(self, product, fake_transport):
        fake_transport.fenced = True
        client = OpenAIClient(client=fake_transport, sleep=lambda _s: None)
        assert generate_listing(product, client)["status"] == "success"

    def test_api_failure_becomes_an_error_record(self, product, fake_transport):
        fake_transport.failures = [Boom()]
        client = OpenAIClient(client=fake_transport, max_retries=1, sleep=lambda _s: None)
        record = generate_listing(product, client)
        assert record["status"] == "error"
        assert record["error_category"] == "authentication"

    def test_invalid_response_becomes_an_error_record(self, product, client, monkeypatch):
        monkeypatch.setattr(
            "product_generator.pipeline.parse_listing",
            lambda _response: (_ for _ in ()).throw(
                __import__("product_generator.parsing", fromlist=["ParseError"]).ParseError("bad")
            ),
        )
        record = generate_listing(product, client)
        assert record["status"] == "error"
        assert record["error_category"] == "invalid_response"

    def test_image_encoding_failure_becomes_an_error_record(self, product_dict, client):
        class Broken:
            def save(self, *args, **kwargs):
                raise OSError("bad image")

        product = ProductData.model_validate({**product_dict, "image": Broken()})
        record = generate_listing(product, client)
        assert record["status"] == "error"
        assert record["error_category"] == "image_encoding"

    def test_never_raises_for_a_bad_product(self, product, fake_transport):
        fake_transport.failures = [Boom()]
        client = OpenAIClient(client=fake_transport, max_retries=1, sleep=lambda _s: None)
        assert generate_listing(product, client)["status"] == "error"


class TestProcessProducts:
    def test_processes_every_product_in_order(self, product, client):
        products = [product, product]
        records = process_products(
            products, client, PipelineConfig(request_delay=0.0), sleep=lambda _s: None
        )
        assert len(records) == 2

    def test_waits_between_requests_but_not_after_the_last(self, product, client):
        waits: list[float] = []
        process_products(
            [product, product, product],
            client,
            PipelineConfig(request_delay=2.0),
            sleep=waits.append,
        )
        assert waits == [2.0, 2.0]

    def test_no_wait_when_delay_is_zero(self, product, client):
        waits: list[float] = []
        process_products(
            [product, product], client, PipelineConfig(request_delay=0.0), sleep=waits.append
        )
        assert waits == []

    def test_callbacks_receive_progress_and_results(self, product, client):
        started, finished = [], []
        process_products(
            [product],
            client,
            PipelineConfig(request_delay=0.0),
            on_start=lambda i, t, p: started.append((i, t, p.id)),
            on_result=lambda i, t, p, r: finished.append(r["status"]),
        )
        assert started == [(0, 1, product.id)]
        assert finished == ["success"]

    def test_mixed_success_and_failure_in_one_batch(self, product, fake_transport):
        fake_transport.failures = [Boom()]  # first product fails, second succeeds
        client = OpenAIClient(client=fake_transport, max_retries=1, sleep=lambda _s: None)
        records = process_products(
            [product, product], client, PipelineConfig(request_delay=0.0), sleep=lambda _s: None
        )
        assert [r["status"] for r in records] == ["error", "success"]


class TestSummarize:
    def test_summarizes_mixed_batch(self, product, fake_transport):
        fake_transport.failures = [Boom()]
        client = OpenAIClient(client=fake_transport, max_retries=1, sleep=lambda _s: None)
        records = process_products(
            [product, product], client, PipelineConfig(request_delay=0.0), sleep=lambda _s: None
        )
        summary = summarize(records)
        assert summary["processed"] == 2
        assert summary["successful"] == 1
        assert summary["failed"] == 1
        assert summary["success_rate"] == 0.5
        assert summary["error_categories"] == {"authentication": 1}
        assert summary["quality"]["listings"] == 1

    def test_retry_rate_counts_products_needing_more_than_one_attempt(
        self, product, fake_transport
    ):
        class Transient(Exception):
            status_code = 503

        fake_transport.failures = [Transient()]
        client = OpenAIClient(
            client=fake_transport, max_retries=3, sleep=lambda _s: None, jitter=lambda: 0.0
        )
        summary = summarize([generate_listing(product, client)])
        assert summary["retry_rate"] == 1.0
        assert summary["total_attempts"] == 2

    def test_empty_batch_reports_no_rates(self):
        summary = summarize([])
        assert summary["processed"] == 0
        assert summary["success_rate"] is None
        assert summary["quality"]["listings"] == 0

    def test_cost_reported_unavailable_when_usage_absent(self):
        records = [{"status": "error", "error_category": "x", "api": {"attempts": 1}}]
        summary = summarize(records)
        assert summary["cost_available"] is False
        assert summary["total_estimated_cost_usd"] is None


class TestSaveRecords:
    def test_creates_parent_directories_and_writes_json(self, tmp_path):
        path = save_records([{"id": 1}], tmp_path / "nested" / "out.json")
        assert path.is_file()
        assert json.loads(path.read_text()) == [{"id": 1}]


class TestBuildClient:
    def test_mock_mode_builds_the_offline_fake(self):
        from product_generator.mock import FakeOpenAIClient

        client = build_client(PipelineConfig(mock=True))
        assert isinstance(client.client, FakeOpenAIClient)

    def test_live_mode_without_a_key_is_rejected(self):
        with pytest.raises(ValueError, match="OPENAI_API_KEY"):
            build_client(PipelineConfig(mock=False), api_key=None)


class TestLoadProducts:
    def test_mock_mode_loads_the_bundled_fixture(self):
        products = load_products(PipelineConfig(mock=True, num_products=2))
        assert len(products) == 2
        assert all(isinstance(p, ProductData) for p in products)

    def test_explicit_input_path_is_used(self, tmp_path):
        from tests.conftest import FIXTURES

        products = load_products(
            PipelineConfig(mock=True, num_products=1), input_path=FIXTURES / "sample_products.json"
        )
        assert len(products) == 1

    def test_price_override_is_applied(self):
        products = load_products(PipelineConfig(mock=True, num_products=1, price=9.99))
        assert products[0].price == pytest.approx(9.99)

    def test_take_tolerates_a_short_source(self):
        products = load_products(PipelineConfig(mock=True, num_products=99))
        assert len(products) == 3

    def test_negative_count_is_rejected(self):
        from product_generator.data import take

        with pytest.raises(ValueError, match="greater than or equal to 0"):
            take([], -1)


class TestRunPipeline:
    def test_full_offline_run_produces_records_and_file(self, tmp_path):
        output = tmp_path / "listings.json"
        result = run_pipeline(
            config=PipelineConfig(num_products=3, request_delay=0.0, output_path=output, mock=True)
        )
        assert result.summary["successful"] == 3
        assert result.failed == 0
        assert len(json.loads(output.read_text())) == 3

    def test_mock_run_is_deterministic(self, tmp_path):
        def run(name):
            return run_pipeline(
                config=PipelineConfig(
                    num_products=3, request_delay=0.0, output_path=tmp_path / name, mock=True
                )
            ).records

        first, second = run("a.json"), run("b.json")
        strip = lambda rs: [  # noqa: E731 - latency is timing-dependent
            {k: v for k, v in r.items() if k != "api"} for r in rs
        ]
        assert strip(first) == strip(second)

    def test_accepts_injected_products_and_client(self, product, client, tmp_path):
        result = run_pipeline(
            config=PipelineConfig(request_delay=0.0, output_path=tmp_path / "o.json"),
            products=[product],
            client=client,
        )
        assert result.summary["processed"] == 1

    def test_failed_products_are_visible_on_the_result(self, product, fake_transport, tmp_path):
        fake_transport.failures = [Boom()]
        client = OpenAIClient(client=fake_transport, max_retries=1, sleep=lambda _s: None)
        result = run_pipeline(
            config=PipelineConfig(request_delay=0.0, output_path=tmp_path / "o.json"),
            products=[product],
            client=client,
        )
        assert result.failed == 1


def test_config_to_dict_is_json_serializable():
    assert json.dumps(config_to_dict(PipelineConfig()))
