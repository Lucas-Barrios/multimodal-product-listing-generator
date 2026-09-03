"""A deterministic, offline fake of the OpenAI chat-completions transport.

Used by ``--mock`` and by the test suite. It never opens a socket, and its
output depends only on the prompt it is given, so runs are reproducible.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

# A canned description of exactly 160 words, inside the required 150-200 range.
_DESCRIPTION_BODY = (
    "This piece brings together clean lines and everyday comfort in a way that "
    "suits both busy weekdays and relaxed weekends. The fabric has a soft hand "
    "feel with enough structure to hold its shape through repeated wear and "
    "washing, so the silhouette stays sharp long after the first outing. "
    "Stitching runs evenly along every seam, and the finishing details are "
    "neat rather than showy, which keeps the overall look versatile. Colour "
    "coverage is consistent across the panels, giving the garment a considered, "
    "well made appearance in natural light as well as indoors. It layers easily "
    "under a jacket or over a lighter base, and the cut leaves room to move "
    "without looking oversized. Care is straightforward: a cool machine wash "
    "and a low tumble keep the finish intact. Whether it is worn for a commute, "
    "an errand run, or an unhurried afternoon, this item earns its place as a "
    "dependable staple that quietly works with the rest of a considered "
    "wardrobe every single season."
)

_FEATURES = [
    "Soft, structured fabric that holds its shape",
    "Even stitching along every seam",
    "Consistent colour coverage across all panels",
    "Layers easily under jackets or over base layers",
    "Room to move without an oversized fit",
    "Simple cool-wash, low-tumble care",
]

_KEYWORDS = [
    "everyday wear",
    "versatile staple",
    "soft fabric",
    "durable stitching",
    "layering piece",
    "casual style",
    "comfortable fit",
    "easy care",
    "wardrobe essential",
    "seasonal basic",
    "considered design",
    "relaxed silhouette",
]


@dataclass
class _Message:
    content: str


@dataclass
class _Choice:
    message: _Message


@dataclass
class _Usage:
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int


@dataclass
class _Response:
    choices: list[_Choice]
    usage: _Usage


def _title_for(prompt: str) -> str:
    """Derive a deterministic, in-budget title from the product name."""
    match = re.search(r"^- Name: (.+)$", prompt, re.MULTILINE)
    name = match.group(1).strip() if match else "Product"
    title = f"{name} - Everyday Essential"
    return title if len(title) <= 60 else name[:60].strip()


@dataclass
class _Completions:
    parent: FakeOpenAIClient

    def create(self, **kwargs: Any) -> _Response:
        return self.parent._create(**kwargs)


@dataclass
class _Chat:
    parent: FakeOpenAIClient

    @property
    def completions(self) -> _Completions:
        return _Completions(self.parent)


@dataclass
class FakeOpenAIClient:
    """Offline stand-in for ``openai.OpenAI`` exposing ``chat.completions.create``.

    ``failures`` lets tests and demos inject a scripted sequence of exceptions
    before a successful response is returned.
    """

    failures: list[BaseException] = field(default_factory=list)
    fenced: bool = False
    calls: list[dict[str, Any]] = field(default_factory=list)

    @property
    def chat(self) -> _Chat:
        return _Chat(self)

    def _create(self, **kwargs: Any) -> _Response:
        self.calls.append(kwargs)

        if self.failures:
            raise self.failures.pop(0)

        messages = kwargs.get("messages") or []
        prompt = ""
        for message in messages:
            content = message.get("content")
            if isinstance(content, list):
                for part in content:
                    if isinstance(part, dict) and part.get("type") == "text":
                        prompt += part.get("text", "")
            elif isinstance(content, str):
                prompt += content

        payload = {
            "title": _title_for(prompt),
            "description": _DESCRIPTION_BODY,
            "features": list(_FEATURES),
            "keywords": ", ".join(_KEYWORDS),
        }
        body = json.dumps(payload)
        if self.fenced:
            body = f"```json\n{body}\n```"

        return _Response(
            choices=[_Choice(_Message(body))],
            usage=_Usage(prompt_tokens=1200, completion_tokens=320, total_tokens=1520),
        )
