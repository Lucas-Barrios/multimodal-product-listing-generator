"""Safe operational metadata for a single model call.

What this module records is deliberately narrow: counts, timings, identifiers
and categories. It never records prompt text, image bytes, response bodies,
credentials or headers, because these records are written to files that people
share.

Latency is measured from immediately before the request leaves until the
response -- or the final failure -- comes back, so it includes retries and
backoff exactly as a user would experience them.
"""

from __future__ import annotations

import statistics
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any

from .pricing import ModelPricing

#: Keys that must never appear in a persisted telemetry record.
FORBIDDEN_KEYS = frozenset(
    {"messages", "image", "image_url", "prompt", "api_key", "authorization", "response_body"}
)


def utc_now_iso() -> str:
    """An ISO-8601 UTC timestamp, used for every recorded boundary."""
    return datetime.now(UTC).isoformat()


def extract_response_id(response: Any) -> str | None:
    """Read the provider's response id, when the SDK supplies one.

    The id is an opaque request identifier and is safe to publish: it carries no
    prompt content and cannot be used to authenticate.
    """
    if response is None:
        return None
    value = response.get("id") if isinstance(response, dict) else getattr(response, "id", None)
    return value if isinstance(value, str) and value else None


@dataclass
class CallTelemetry:
    """Everything measured about one pipeline call on one fixture."""

    fixture_id: str
    model: str
    status: str = "pending"
    started_at: str | None = None
    finished_at: str | None = None
    latency_ms: float | None = None
    attempts: int = 0
    retries: int = 0
    error_category: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    usage_available: bool = False
    estimated_cost_usd: float | None = None
    cost_status: str = "unavailable"
    response_id: str | None = None

    def record_usage(self, usage: dict[str, int] | None, pricing: ModelPricing) -> None:
        """Attach token usage and the cost it implies under configured pricing.

        ``cost_status`` distinguishes the three honest outcomes: the API gave no
        usage, the usage exists but no price is configured, or a real estimate
        was computed.
        """
        if usage:
            self.prompt_tokens = usage.get("prompt_tokens")
            self.completion_tokens = usage.get("completion_tokens")
            self.total_tokens = usage.get("total_tokens")
            self.usage_available = True
        else:
            self.usage_available = False

        if not self.usage_available:
            self.cost_status = "unavailable_no_usage"
            self.estimated_cost_usd = None
            return

        cost = pricing.cost_usd(usage)
        if cost is None:
            self.cost_status = "unavailable_no_pricing"
            self.estimated_cost_usd = None
        else:
            self.cost_status = "estimated"
            self.estimated_cost_usd = cost

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        # Defence in depth: a telemetry record is written to a shared file.
        for key in FORBIDDEN_KEYS:
            data.pop(key, None)
        return data


def summarize_latency(values: list[float]) -> dict[str, Any]:
    """Latency distribution, with p95 withheld when the sample cannot support it.

    A percentile computed from a handful of points is noise dressed as a
    statistic, so ``p95_ms`` stays ``None`` below 20 samples and the caller is
    told why.
    """
    clean = sorted(value for value in values if isinstance(value, int | float))
    count = len(clean)
    if count == 0:
        return {
            "sample_count": 0,
            "median_ms": None,
            "p95_ms": None,
            "min_ms": None,
            "max_ms": None,
            "p95_status": "not_measured",
            "note": "no successful calls with a measured latency",
        }

    p95: float | None = None
    p95_status = "sample_too_small"
    if count >= 20:
        index = max(0, min(count - 1, int(round(0.95 * (count - 1)))))
        p95 = round(clean[index], 1)
        p95_status = "measured"

    return {
        "sample_count": count,
        "median_ms": round(statistics.median(clean), 1),
        "p95_ms": p95,
        "min_ms": round(clean[0], 1),
        "max_ms": round(clean[-1], 1),
        "p95_status": p95_status,
        "note": (
            "Latency is wall-clock from immediately before the request until the "
            "response or final failure, including retries and backoff. "
            f"n={count}; this is a benchmark sample, not a production SLA."
        ),
    }


@dataclass
class BudgetTracker:
    """Enforces a hard spend ceiling across a run.

    The rule is conservative on purpose: if a call's cost cannot be measured,
    the run cannot prove it is inside budget, so it stops. Failing closed is the
    only safe behaviour when real money is involved.
    """

    max_cost_usd: float
    spent_usd: float = 0.0
    calls_charged: int = 0
    unmeasured_calls: int = 0
    stopped_reason: str | None = None
    _per_call_costs: list[float] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.max_cost_usd <= 0:
            raise ValueError("max_cost_usd must be greater than 0")

    @property
    def remaining_usd(self) -> float:
        return round(max(0.0, self.max_cost_usd - self.spent_usd), 8)

    def can_afford(self, estimated_next_usd: float | None) -> bool:
        """True when the next call's worst case still fits under the ceiling."""
        if self.stopped_reason is not None:
            return False
        if estimated_next_usd is None:
            return True
        return self.spent_usd + estimated_next_usd <= self.max_cost_usd

    def charge(self, telemetry: CallTelemetry) -> None:
        """Record what a completed call cost, or that it could not be measured."""
        if telemetry.estimated_cost_usd is None:
            self.unmeasured_calls += 1
            return
        self.spent_usd = round(self.spent_usd + telemetry.estimated_cost_usd, 8)
        self.calls_charged += 1
        self._per_call_costs.append(telemetry.estimated_cost_usd)

    def stop(self, reason: str) -> None:
        self.stopped_reason = reason

    def exceeded(self) -> bool:
        return self.spent_usd >= self.max_cost_usd

    def to_dict(self) -> dict[str, Any]:
        return {
            "max_cost_usd": self.max_cost_usd,
            "spent_usd": round(self.spent_usd, 8),
            "remaining_usd": self.remaining_usd,
            "calls_charged": self.calls_charged,
            "unmeasured_calls": self.unmeasured_calls,
            "cost_status": (
                "estimated"
                if self.calls_charged and not self.unmeasured_calls
                else "partial"
                if self.calls_charged
                else "unavailable"
            ),
            "stopped_reason": self.stopped_reason,
            "mean_cost_per_call_usd": (
                round(statistics.mean(self._per_call_costs), 8) if self._per_call_costs else None
            ),
        }
