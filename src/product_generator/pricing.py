"""Versioned, explicitly-sourced token pricing.

Cost is an *estimate* derived from configured list prices, never billing data.
The project ships prices as ``null`` on purpose: an invented number is worse
than an honest ``unavailable``. Fill ``config/pricing.json`` in from your
provider's pricing page, record the date you read it, and cost estimation turns
itself on.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "pricing.json"

#: Reported instead of a number when cost cannot be established.
UNAVAILABLE = "unavailable"


class PricingError(ValueError):
    """Raised when a pricing configuration file is malformed."""


@dataclass(frozen=True)
class ModelPricing:
    """Configured prices for one model, or a documented absence of them."""

    model: str
    input_usd_per_1m_tokens: float | None
    output_usd_per_1m_tokens: float | None
    effective_date: str | None
    source: str

    @property
    def available(self) -> bool:
        """True only when both rates are configured."""
        return (
            self.input_usd_per_1m_tokens is not None and self.output_usd_per_1m_tokens is not None
        )

    def cost_usd(self, usage: dict[str, int] | None) -> float | None:
        """Estimate the cost of one call, or ``None`` when it cannot be bounded.

        ``input_cost  = input_tokens  / 1_000_000 * input_price_per_1m``
        ``output_cost = output_tokens / 1_000_000 * output_price_per_1m``
        """
        if not usage or not self.available:
            return None
        prompt_tokens = usage.get("prompt_tokens")
        completion_tokens = usage.get("completion_tokens")
        if prompt_tokens is None or completion_tokens is None:
            return None
        input_cost = prompt_tokens / 1_000_000 * float(self.input_usd_per_1m_tokens)
        output_cost = completion_tokens / 1_000_000 * float(self.output_usd_per_1m_tokens)
        return round(input_cost + output_cost, 8)

    def to_dict(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "input_usd_per_1m_tokens": self.input_usd_per_1m_tokens,
            "output_usd_per_1m_tokens": self.output_usd_per_1m_tokens,
            "effective_date": self.effective_date,
            "source": self.source,
            "cost_estimation_available": self.available,
        }


def _validate_rate(value: Any, field: str, model: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise PricingError(f"{model}.{field} must be a number or null, got {value!r}")
    if value < 0:
        raise PricingError(f"{model}.{field} must not be negative")
    return float(value)


def load_pricing(model: str, path: Path | str | None = None) -> ModelPricing:
    """Load pricing for one model.

    An unknown model, a missing file or unconfigured rates all yield a
    :class:`ModelPricing` whose :attr:`~ModelPricing.available` is ``False``.
    Only a *malformed* file raises.
    """
    config_path = Path(path) if path is not None else CONFIG_PATH

    if not config_path.is_file():
        return ModelPricing(model, None, None, None, f"{UNAVAILABLE} - no pricing file")

    try:
        data = json.loads(config_path.read_text())
    except json.JSONDecodeError as error:
        raise PricingError(f"pricing config {config_path} is not valid JSON: {error}") from error

    if not isinstance(data, dict):
        raise PricingError(f"pricing config {config_path} must contain a JSON object")

    models = data.get("models", {})
    if not isinstance(models, dict):
        raise PricingError("pricing config 'models' must be an object")

    entry = models.get(model)
    if entry is None:
        return ModelPricing(model, None, None, None, f"{UNAVAILABLE} - model not in pricing config")
    if not isinstance(entry, dict):
        raise PricingError(f"pricing entry for {model!r} must be an object")

    input_rate = _validate_rate(
        entry.get("input_usd_per_1m_tokens"), "input_usd_per_1m_tokens", model
    )
    output_rate = _validate_rate(
        entry.get("output_usd_per_1m_tokens"), "output_usd_per_1m_tokens", model
    )
    effective_date = entry.get("effective_date")
    source = str(entry.get("source") or UNAVAILABLE)

    if (input_rate is not None or output_rate is not None) and not effective_date:
        raise PricingError(
            f"pricing for {model!r} sets a rate but no effective_date; "
            "an undated price is not a citable source"
        )

    return ModelPricing(
        model=model,
        input_usd_per_1m_tokens=input_rate,
        output_usd_per_1m_tokens=output_rate,
        effective_date=str(effective_date) if effective_date else None,
        source=source,
    )


def worst_case_cost_usd(
    pricing: ModelPricing, max_examples: int, max_tokens: int, assumed_prompt_tokens: int
) -> float | None:
    """Upper bound on a run's spend, or ``None`` when it cannot be bounded.

    Assumes every example uses the full completion budget and the stated
    per-request prompt-token allowance -- deliberately pessimistic, because this
    number is what the budget check is enforced against.
    """
    if not pricing.available:
        return None
    per_call = pricing.cost_usd(
        {"prompt_tokens": assumed_prompt_tokens, "completion_tokens": max_tokens}
    )
    if per_call is None:
        return None
    return round(per_call * max_examples, 8)
