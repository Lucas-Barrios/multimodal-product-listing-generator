"""The versioned evaluation fixture set.

Fixtures are *synthetic*: every image is rendered deterministically from the
parametric ``image`` spec in the dataset file, so the repository carries no
binary blobs, no third-party media and no licence ambiguity. Rendering the same
spec twice produces identical bytes, which is what makes a live benchmark
reproducible.

See :doc:`docs/evaluation_dataset.md` for provenance and the annotation guide.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .models import DEFAULT_PRICE, ProductData

FIXTURES_DIR = Path(__file__).resolve().parents[2] / "fixtures"
EVAL_DIR = FIXTURES_DIR / "eval"

# Patterns a reviewer is expected to be able to see; each is drawn from the base
# colour so the dominant hue always matches the declared ``baseColour``.
PATTERNS = ("solid", "vertical_stripe", "horizontal_stripe", "polka", "checks", "noise")


class DatasetError(ValueError):
    """Raised when a dataset file is missing or malformed."""


@dataclass(frozen=True)
class ReferenceFact:
    """One thing a reviewer can (or explicitly cannot) check for a fixture."""

    claim: str
    source: str
    verifiable: bool

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ReferenceFact:
        return cls(
            claim=str(data["claim"]),
            source=str(data.get("source", "none")),
            verifiable=bool(data.get("verifiable", False)),
        )


@dataclass(frozen=True)
class Fixture:
    """A single evaluation example: an image spec plus catalogue metadata."""

    fixture_id: str
    image_spec: dict[str, Any]
    product_metadata: dict[str, Any]
    reference_facts: tuple[ReferenceFact, ...]
    license: str
    annotation_status: str
    edge_case: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Fixture:
        try:
            return cls(
                fixture_id=str(data["fixture_id"]),
                image_spec=dict(data["image"]),
                product_metadata=dict(data["product_metadata"]),
                reference_facts=tuple(
                    ReferenceFact.from_dict(fact) for fact in data.get("reference_facts", [])
                ),
                license=str(data.get("license", "unspecified")),
                annotation_status=str(data.get("annotation_status", "draft")),
                edge_case=data.get("edge_case"),
            )
        except KeyError as error:
            raise DatasetError(f"fixture is missing required field {error}") from error

    @property
    def verifiable_facts(self) -> tuple[ReferenceFact, ...]:
        return tuple(fact for fact in self.reference_facts if fact.verifiable)

    def render_image(self) -> Any:
        """Render this fixture's synthetic image."""
        return render_fixture_image(self.image_spec)

    def to_product(self, price: float = DEFAULT_PRICE) -> ProductData:
        """Build the validated :class:`ProductData` the pipeline consumes."""
        record = dict(self.product_metadata)
        record.setdefault("price", price)
        record["image"] = self.render_image()
        return ProductData.model_validate(record)


@dataclass(frozen=True)
class Dataset:
    """A versioned, ordered collection of fixtures."""

    version: str
    created: str
    license: str
    fixtures: tuple[Fixture, ...]
    path: Path

    def __len__(self) -> int:
        return len(self.fixtures)

    def take(self, count: int) -> tuple[Fixture, ...]:
        """Deterministic slice: fixture order is the file order."""
        if count < 0:
            raise ValueError("count must not be negative")
        return self.fixtures[:count]

    def get(self, fixture_id: str) -> Fixture:
        for fixture in self.fixtures:
            if fixture.fixture_id == fixture_id:
                return fixture
        raise KeyError(fixture_id)


def dataset_path(version: str) -> Path:
    return EVAL_DIR / f"dataset_{version}.json"


def load_dataset(version: str = "v1", path: Path | str | None = None) -> Dataset:
    """Load a versioned fixture dataset from disk."""
    file_path = Path(path) if path is not None else dataset_path(version)
    if not file_path.is_file():
        raise DatasetError(f"dataset version {version!r} not found at {file_path}")

    try:
        data = json.loads(file_path.read_text())
    except json.JSONDecodeError as error:
        raise DatasetError(f"dataset {file_path} is not valid JSON: {error}") from error

    entries = data.get("fixtures")
    if not isinstance(entries, list) or not entries:
        raise DatasetError(f"dataset {file_path} contains no fixtures")

    fixtures = tuple(Fixture.from_dict(entry) for entry in entries)
    seen = [fixture.fixture_id for fixture in fixtures]
    if len(set(seen)) != len(seen):
        raise DatasetError("fixture_id values must be unique within a dataset")

    return Dataset(
        version=str(data.get("dataset_version", version)),
        created=str(data.get("created", "unknown")),
        license=str(data.get("license", "unspecified")),
        fixtures=fixtures,
        path=file_path,
    )


def dataset_commit(path: Path | str | None = None) -> str:
    """Return the git commit the dataset file was last changed in.

    Returns ``"unavailable"`` outside a git checkout, so a run manifest can
    always be written even from an exported tarball.
    """
    target = Path(path) if path is not None else dataset_path("v1")
    try:
        result = subprocess.run(
            ["git", "log", "-n", "1", "--format=%H", "--", str(target)],
            capture_output=True,
            text=True,
            timeout=10,
            cwd=target.parent if target.parent.exists() else None,
        )
    except (OSError, subprocess.SubprocessError):
        return "unavailable"
    commit = result.stdout.strip()
    return commit or "unavailable"


def _shade(colour: tuple[int, int, int], factor: float) -> tuple[int, int, int]:
    """Lighten or darken a colour while keeping it in gamut."""
    return tuple(max(0, min(255, int(channel * factor))) for channel in colour)  # type: ignore[return-value]


def render_fixture_image(spec: dict[str, Any]) -> Any:
    """Render a deterministic synthetic product image from a spec.

    The pattern is drawn in a shade of the base colour so the dominant hue
    always matches the declared ``baseColour`` -- a reviewer checking "the item
    is navy" is checking something the image genuinely shows.
    """
    from PIL import Image, ImageDraw

    width = int(spec.get("width", 240))
    height = int(spec.get("height", 320))
    if width < 1 or height < 1:
        raise DatasetError("image spec width and height must be positive")

    base = tuple(int(channel) for channel in spec.get("colour", (30, 30, 30)))
    if len(base) != 3:
        raise DatasetError("image spec colour must have three channels")

    pattern = str(spec.get("pattern", "solid"))
    if pattern not in PATTERNS:
        raise DatasetError(f"unknown pattern {pattern!r}; expected one of {PATTERNS}")

    image = Image.new("RGB", (width, height), base)  # type: ignore[arg-type]
    draw = ImageDraw.Draw(image)
    accent = _shade(base, 1.45 if sum(base) < 320 else 0.7)
    step = max(8, width // 12)

    if pattern == "vertical_stripe":
        for x in range(0, width, step * 2):
            draw.rectangle([x, 0, x + step - 1, height], fill=accent)
    elif pattern == "horizontal_stripe":
        for y in range(0, height, step * 2):
            draw.rectangle([0, y, width, y + step - 1], fill=accent)
    elif pattern == "polka":
        radius = max(3, step // 3)
        for y in range(step, height, step * 2):
            for x in range(step, width, step * 2):
                draw.ellipse([x - radius, y - radius, x + radius, y + radius], fill=accent)
    elif pattern == "checks":
        for row, y in enumerate(range(0, height, step)):
            for col, x in enumerate(range(0, width, step)):
                if (row + col) % 2 == 0:
                    draw.rectangle([x, y, x + step - 1, y + step - 1], fill=accent)
    elif pattern == "noise":
        # Deterministic pseudo-texture: no RNG, so bytes are reproducible.
        for y in range(0, height, 3):
            for x in range(0, width, 3):
                if (x * 7 + y * 13) % 11 < 4:
                    draw.rectangle([x, y, x + 1, y + 1], fill=accent)

    _draw_shape(draw, str(spec.get("shape", "swatch")), width, height, accent)
    return image


def _draw_shape(draw: Any, shape: str, width: int, height: int, accent: Any) -> None:
    """Overlay a crude silhouette cue so shape claims are checkable."""
    w, h = width, height
    if shape == "shirt":
        draw.polygon(
            [(w * 0.38, h * 0.06), (w * 0.5, h * 0.16), (w * 0.62, h * 0.06)],
            outline=accent,
            fill=accent,
        )
    elif shape == "tshirt":
        draw.rectangle([0, int(h * 0.10), int(w * 0.16), int(h * 0.34)], fill=accent)
        draw.rectangle([int(w * 0.84), int(h * 0.10), w, int(h * 0.34)], fill=accent)
    elif shape == "trousers":
        draw.rectangle([int(w * 0.47), int(h * 0.35), int(w * 0.53), h], fill=accent)
    elif shape == "dress":
        draw.polygon([(w * 0.5, h * 0.05), (w * 0.05, h), (w * 0.95, h)], outline=accent)
    elif shape == "watch":
        draw.ellipse(
            [w * 0.22, h * 0.22, w * 0.78, h * 0.78], outline=accent, width=max(2, w // 40)
        )
    elif shape == "shoe":
        draw.polygon(
            [
                (w * 0.08, h * 0.78),
                (w * 0.30, h * 0.34),
                (w * 0.68, h * 0.42),
                (w * 0.92, h * 0.78),
            ],
            outline=accent,
        )
    elif shape == "bag":
        draw.arc(
            [w * 0.32, h * 0.06, w * 0.68, h * 0.44],
            start=180,
            end=360,
            fill=accent,
            width=max(2, w // 40),
        )
    elif shape == "jacket":
        draw.line([(w * 0.5, h * 0.10), (w * 0.5, h * 0.95)], fill=accent, width=max(2, w // 60))
