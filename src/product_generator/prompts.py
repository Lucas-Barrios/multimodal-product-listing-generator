"""Prompt construction, kept separate from request execution.

Nothing here performs I/O, so prompt text can be asserted directly in tests.
"""

from __future__ import annotations

import json
from typing import Any

from .models import (
    DESCRIPTION_MAX_WORDS,
    DESCRIPTION_MIN_WORDS,
    FEATURES_MAX,
    FEATURES_MIN,
    KEYWORDS_MAX,
    KEYWORDS_MIN,
    TITLE_MAX_CHARS,
    ProductData,
)

RESPONSE_SCHEMA: dict[str, Any] = {
    "title": "Product title here",
    "description": "Full description here",
    "features": ["Feature 1", "Feature 2"],
    "keywords": "keyword1, keyword2",
}


def format_response_schema(schema: dict[str, Any] = RESPONSE_SCHEMA) -> str:
    """Render the expected response shape as formatted JSON for the prompt."""
    return json.dumps(schema, indent=4)


def build_listing_prompt(
    product_name: str,
    price: float,
    category: str,
    additional_info: str | None = None,
) -> str:
    """Build the listing prompt from explicit product fields.

    The numeric requirements are interpolated from :mod:`product_generator.models`
    so the prompt can never drift away from the validators that enforce them.
    """
    info = additional_info or "Not specified"
    return f"""You are an expert e-commerce copywriter. Analyze the product image and create a compelling product listing.

Product Information:
- Name: {product_name}
- Price: ${price:.2f}
- Category: {category}
- Additional Info: {info}

Please create a professional product listing that includes:

1. **Product Title** (catchy, SEO-friendly, {TITLE_MAX_CHARS} characters max)
2. **Product Description** (detailed, {DESCRIPTION_MIN_WORDS}-{DESCRIPTION_MAX_WORDS} words)
3. **Key Features** (bullet points, {FEATURES_MIN}-{FEATURES_MAX} items)
4. **SEO Keywords** (comma-separated, {KEYWORDS_MIN}-{KEYWORDS_MAX} keywords)

Format your response as JSON with this exact structure:
{format_response_schema()}

These requirements are checked programmatically and a response that violates
any of them is rejected. Be specific about what you see in the image. Mention
colors, materials, design elements and distinctive features. Do not invent
attributes you cannot see. Avoid generic descriptions."""


def build_product_prompt(product: ProductData) -> str:
    """Build the prompt for a validated product."""
    return build_listing_prompt(
        product_name=product.product_name,
        price=product.price,
        category=product.category,
        additional_info=product.additional_info,
    )


def build_messages(encoded_image: str, prompt: str) -> list[dict[str, Any]]:
    """Build the chat messages payload for an image plus prompt."""
    return [
        {
            "role": "user",
            "content": [
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/jpeg;base64,{encoded_image}"},
                },
                {"type": "text", "text": prompt},
            ],
        }
    ]
