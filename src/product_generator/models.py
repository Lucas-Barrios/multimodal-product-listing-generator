"""Domain models and strict validation for product inputs and generated listings.

This module is pure: it performs no I/O, makes no network calls and imports no
provider SDK. Every constraint here is enforced deterministically in Python --
never delegated to the language model.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# Output quality requirements. These are the single source of truth: the prompt
# text, the validators and the quality report all derive from these values.
TITLE_MAX_CHARS = 60
DESCRIPTION_MIN_WORDS = 150
DESCRIPTION_MAX_WORDS = 200
FEATURES_MIN = 5
FEATURES_MAX = 7
KEYWORDS_MIN = 10
KEYWORDS_MAX = 15

DEFAULT_PRICE = 49.99

_WORD_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9'’\-/]*")


def count_words(text: str) -> int:
    """Count words deterministically.

    Uses an explicit token pattern rather than ``str.split()`` so that
    punctuation, em dashes and multiple spaces cannot change the count.
    """
    return len(_WORD_RE.findall(text or ""))


def split_keywords(keywords: str | list[str]) -> list[str]:
    """Normalise a keyword field into a clean list of terms.

    The model is asked for a comma-separated string, but defensively accepts a
    list too. Terms are stripped, lowercased for de-duplication and emptied
    entries dropped, while preserving first-seen order.
    """
    raw = keywords.split(",") if isinstance(keywords, str) else list(keywords)

    seen: set[str] = set()
    terms: list[str] = []
    for item in raw:
        term = str(item).strip()
        if not term:
            continue
        key = term.casefold()
        if key in seen:
            continue
        seen.add(key)
        terms.append(term)
    return terms


class ProductData(BaseModel):
    """A validated product row taken from the source catalogue."""

    model_config = ConfigDict(populate_by_name=True, arbitrary_types_allowed=True)

    id: int
    product_name: str = Field(alias="productDisplayName", min_length=1)
    category: str = Field(alias="masterCategory", min_length=1)
    base_colour: str = Field(alias="baseColour", min_length=1)
    season: str = Field(min_length=1)
    usage: str = Field(min_length=1)
    price: float = Field(default=DEFAULT_PRICE, gt=0)
    image: Any

    @field_validator("id")
    @classmethod
    def _id_must_be_positive(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("id must be a positive integer")
        return value

    @field_validator("product_name", "category", "base_colour", "season", "usage")
    @classmethod
    def _text_must_not_be_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("value must not be blank")
        return stripped

    @field_validator("image")
    @classmethod
    def _image_must_be_encodable(cls, value: Any) -> Any:
        """Accept any object exposing a PIL-style ``save()`` method."""
        if value is None or not callable(getattr(value, "save", None)):
            raise ValueError("image must be a PIL-style image object exposing a save() method")
        return value

    @property
    def additional_info(self) -> str:
        return f"{self.base_colour}, {self.season}, {self.usage}"


class ProductListing(BaseModel):
    """A generated listing that satisfies every stated quality requirement.

    Validation is strict: unknown fields are rejected so a malformed or
    hallucinated response shape can never be silently accepted.
    """

    model_config = ConfigDict(extra="forbid")

    title: str
    description: str
    features: list[str]
    keywords: str | list[str]

    @field_validator("title")
    @classmethod
    def _validate_title(cls, value: str) -> str:
        title = value.strip()
        if not title:
            raise ValueError("title must not be empty")
        if len(title) > TITLE_MAX_CHARS:
            raise ValueError(
                f"title must be at most {TITLE_MAX_CHARS} characters, got {len(title)}"
            )
        return title

    @field_validator("description")
    @classmethod
    def _validate_description(cls, value: str) -> str:
        description = value.strip()
        if not description:
            raise ValueError("description must not be empty")
        words = count_words(description)
        if not DESCRIPTION_MIN_WORDS <= words <= DESCRIPTION_MAX_WORDS:
            raise ValueError(
                f"description must be {DESCRIPTION_MIN_WORDS}-{DESCRIPTION_MAX_WORDS} "
                f"words, got {words}"
            )
        return description

    @field_validator("features")
    @classmethod
    def _validate_features(cls, value: list[str]) -> list[str]:
        features = [item.strip() for item in value if str(item).strip()]
        if len(features) != len(value):
            raise ValueError("features must not contain empty items")
        if not FEATURES_MIN <= len(features) <= FEATURES_MAX:
            raise ValueError(
                f"features must contain {FEATURES_MIN}-{FEATURES_MAX} items, got {len(features)}"
            )
        return features

    @model_validator(mode="after")
    def _validate_keywords(self) -> ProductListing:
        terms = split_keywords(self.keywords)
        if not KEYWORDS_MIN <= len(terms) <= KEYWORDS_MAX:
            raise ValueError(
                f"keywords must contain {KEYWORDS_MIN}-{KEYWORDS_MAX} distinct "
                f"non-empty terms, got {len(terms)}"
            )
        return self

    @property
    def keyword_terms(self) -> list[str]:
        return split_keywords(self.keywords)
