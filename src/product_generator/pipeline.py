"""Batch orchestration: turn products into validated, scored listing records.

Console presentation lives in :mod:`product_generator.cli`; this module reports
progress through optional callbacks and otherwise stays silent.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .logging_utils import get_logger
from .models import DEFAULT_PRICE, ProductData
from .openai_client import (
    DEFAULT_MAX_RETRIES,
    DEFAULT_MAX_TOKENS,
    DEFAULT_MODEL,
    DEFAULT_TIMEOUT,
    OpenAIClient,
)
from .parsing import ParseError, encode_image, parse_listing
from .prompts import build_messages, build_product_prompt
from .quality import aggregate_quality, quality_report

logger = get_logger()

ProgressCallback = Callable[[int, int, ProductData], None]
ResultCallback = Callable[[int, int, ProductData, dict[str, Any]], None]


@dataclass(frozen=True)
class PipelineConfig:
    """Everything needed for one batch run."""

    model: str = DEFAULT_MODEL
    num_products: int = 3
    price: float = DEFAULT_PRICE
    max_tokens: int = DEFAULT_MAX_TOKENS
    max_retries: int = DEFAULT_MAX_RETRIES
    timeout: float = DEFAULT_TIMEOUT
    request_delay: float = 2.0
    output_path: Path = Path("outputs/product_listings.json")
    mock: bool = False


@dataclass
class BatchResult:
    """The outcome of a batch run: per-product records plus a summary."""

    records: list[dict[str, Any]] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)

    @property
    def failed(self) -> int:
        return int(self.summary.get("failed", 0))


# Shared immutable default, so callers can omit `config` without a mutable
# default argument.
DEFAULT_CONFIG = PipelineConfig()


def generate_listing(
    product: ProductData, client: OpenAIClient, model: str | None = None
) -> dict[str, Any]:
    """Generate and validate one listing, converting failures into a record.

    Always returns a record -- never raises -- so one bad product cannot abort
    a batch.
    """
    try:
        encoded = encode_image(product.image)
    except ParseError as error:
        logger.error("image encoding failed: product_id=%s", product.id)
        return _error_record(product, "image_encoding", str(error))

    logger.debug(
        "prepared request: product_id=%s image_bytes=%s",
        product.id,
        (len(encoded) * 3) // 4,
    )

    messages = build_messages(encoded, build_product_prompt(product))
    api_result = client.create_chat_completion(messages, model=model)

    if not api_result.succeeded:
        return _error_record(
            product,
            api_result.error_category.value if api_result.error_category else "unknown",
            api_result.error or "request failed",
            api_result.metadata(),
        )

    try:
        listing = parse_listing(api_result.response)
    except ParseError as error:
        logger.error("response validation failed: product_id=%s", product.id)
        return _error_record(product, "invalid_response", str(error), api_result.metadata())

    record = _base_record(product, "success")
    record["listing"] = listing.model_dump()
    record["quality"] = quality_report(listing)
    record["api"] = api_result.metadata()
    return record


def _base_record(product: ProductData, status: str) -> dict[str, Any]:
    return {
        "id": product.id,
        "product_name": product.product_name,
        "category": product.category,
        "status": status,
    }


def _error_record(
    product: ProductData,
    category: str,
    message: str,
    api_metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    record = _base_record(product, "error")
    record["error_category"] = category
    record["error"] = message
    record["api"] = api_metadata or {"status": "error", "attempts": 0}
    return record


def process_products(
    products: list[ProductData],
    client: OpenAIClient,
    config: PipelineConfig | None = None,
    on_start: ProgressCallback | None = None,
    on_result: ResultCallback | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> list[dict[str, Any]]:
    """Process products in order, pausing between requests to respect limits."""
    config = config or DEFAULT_CONFIG
    records: list[dict[str, Any]] = []
    total = len(products)

    for index, product in enumerate(products):
        if on_start:
            on_start(index, total, product)

        record = generate_listing(product, client, model=config.model)
        records.append(record)

        if on_result:
            on_result(index, total, product, record)

        if index < total - 1 and config.request_delay > 0:
            sleep(config.request_delay)

    return records


def summarize(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Build deterministic operational and quality statistics for a batch."""
    total = len(records)
    successes = [r for r in records if r["status"] == "success"]
    failures = [r for r in records if r["status"] != "success"]

    attempts = [r.get("api", {}).get("attempts", 0) or 0 for r in records]
    retried = sum(1 for count in attempts if count > 1)
    latencies = [
        r["api"]["latency_seconds"]
        for r in records
        if isinstance(r.get("api", {}).get("latency_seconds"), int | float)
    ]
    costs = [
        r["api"]["estimated_cost_usd"]
        for r in records
        if r.get("api", {}).get("estimated_cost_usd") is not None
    ]
    tokens = [
        (r["api"]["usage"] or {}).get("total_tokens", 0)
        for r in records
        if r.get("api", {}).get("usage")
    ]

    error_categories: dict[str, int] = {}
    for record in failures:
        key = record.get("error_category", "unknown")
        error_categories[key] = error_categories.get(key, 0) + 1

    summary: dict[str, Any] = {
        "processed": total,
        "successful": len(successes),
        "failed": len(failures),
        "success_rate": round(len(successes) / total, 4) if total else None,
        "retry_rate": round(retried / total, 4) if total else None,
        "total_attempts": sum(attempts),
        "error_categories": error_categories,
        "mean_latency_seconds": (round(sum(latencies) / len(latencies), 3) if latencies else None),
        "total_tokens": sum(tokens) if tokens else None,
        "total_estimated_cost_usd": round(sum(costs), 6) if costs else None,
        "cost_available": bool(costs),
        "quality": aggregate_quality([r["quality"] for r in successes]),
    }
    logger.info("batch summary: %s", summary)
    return summary


def save_records(records: list[dict[str, Any]], output_path: Path | str) -> Path:
    """Write batch records to JSON, creating parent directories as needed."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(records, indent=2))
    logger.info("saved %s record(s) to %s", len(records), path)
    return path


def build_client(config: PipelineConfig, api_key: str | None = None) -> OpenAIClient:
    """Build the transport for a run: the offline fake in mock mode, else live."""
    if config.mock:
        from .mock import FakeOpenAIClient

        return OpenAIClient(
            client=FakeOpenAIClient(),
            model=config.model,
            max_tokens=config.max_tokens,
            max_retries=config.max_retries,
            timeout=config.timeout,
        )

    if not api_key:
        raise ValueError("OPENAI_API_KEY is not set. Export it, add it to .env, or use --mock.")

    from .openai_client import build_openai_client

    return build_openai_client(
        api_key=api_key,
        model=config.model,
        max_tokens=config.max_tokens,
        max_retries=config.max_retries,
        timeout=config.timeout,
    )


def load_products(
    config: PipelineConfig, input_path: Path | str | None = None
) -> list[ProductData]:
    """Load the product source for a run.

    Mock mode and an explicit ``--input`` both read local fixtures; otherwise
    the HuggingFace dataset is used.
    """
    from .data import SAMPLE_PRODUCTS, load_fixture_products, load_huggingface_products, take

    if input_path is not None:
        products = load_fixture_products(input_path, price=config.price)
    elif config.mock:
        products = load_fixture_products(SAMPLE_PRODUCTS, price=config.price)
    else:
        products = load_huggingface_products(price=config.price)

    return take(products, config.num_products)


def run_pipeline(
    config: PipelineConfig | None = None,
    api_key: str | None = None,
    input_path: Path | str | None = None,
    client: OpenAIClient | None = None,
    products: list[ProductData] | None = None,
    on_start: ProgressCallback | None = None,
    on_result: ResultCallback | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> BatchResult:
    """Run a full batch: load, generate, validate, score, summarise and save."""
    config = config or DEFAULT_CONFIG
    if products is None:
        products = load_products(config, input_path)
    if client is None:
        client = build_client(config, api_key)

    records = process_products(
        products, client, config, on_start=on_start, on_result=on_result, sleep=sleep
    )
    summary = summarize(records)
    save_records(records, config.output_path)

    return BatchResult(records=records, summary=summary)


def config_to_dict(config: PipelineConfig) -> dict[str, Any]:
    data = asdict(config)
    data["output_path"] = str(data["output_path"])
    return data
