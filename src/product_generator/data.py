"""Product sources: a local fixture source and the HuggingFace dataset.

The HuggingFace import is deliberately deferred into the function that needs
it, so importing this module never touches the network or the datasets cache.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from .logging_utils import get_logger
from .models import DEFAULT_PRICE, ProductData

logger = get_logger()

DATASET_NAME = "ashraq/fashion-product-images-small"
DATASET_SPLIT = "train[:10]"

FIXTURES_DIR = Path(__file__).resolve().parents[2] / "fixtures"
SAMPLE_PRODUCTS = FIXTURES_DIR / "sample_products.json"


def _solid_image(width: int, height: int, colour: tuple[int, int, int]) -> Any:
    """Create a small synthetic image. Generated locally -- no licence concerns."""
    from PIL import Image

    return Image.new("RGB", (width, height), colour)


def load_fixture_products(
    path: Path | str = SAMPLE_PRODUCTS, price: float | None = None
) -> list[ProductData]:
    """Load products from a local JSON fixture.

    Each fixture record describes its image parametrically (size and colour) so
    the repository carries no binary blobs and every run is byte-for-byte
    reproducible.
    """
    fixture_path = Path(path)
    records = json.loads(fixture_path.read_text())

    products: list[ProductData] = []
    for record in records:
        record = dict(record)
        spec = record.pop("image", None) or {}
        record["image"] = _solid_image(
            int(spec.get("width", 60)),
            int(spec.get("height", 80)),
            tuple(spec.get("colour", (30, 30, 30))),
        )
        if price is not None:
            record["price"] = price
        record.setdefault("price", DEFAULT_PRICE)
        products.append(ProductData.model_validate(record))

    logger.info("loaded %s product(s) from fixture %s", len(products), fixture_path)
    return products


def load_huggingface_products(
    dataset_name: str = DATASET_NAME,
    split: str = DATASET_SPLIT,
    price: float | None = None,
) -> list[ProductData]:
    """Load products from the HuggingFace dataset.

    Requires network access on first run; afterwards the datasets cache is used.
    """
    from datasets import load_dataset

    logger.info("loading dataset %s split %s", dataset_name, split)
    dataset = load_dataset(dataset_name, split=split)

    products: list[ProductData] = []
    for row in dataset:
        record = dict(row)
        if price is not None:
            record["price"] = price
        record.setdefault("price", DEFAULT_PRICE)
        products.append(ProductData.model_validate(record))

    logger.info("loaded %s product(s) from %s", len(products), dataset_name)
    return products


def take(products: list[ProductData], count: int) -> list[ProductData]:
    """Take the first ``count`` products, tolerating a short source."""
    if count < 0:
        raise ValueError("num_products must be greater than or equal to 0")
    return products[:count]


def iter_products(products: list[ProductData]) -> Iterator[ProductData]:
    return iter(products)
