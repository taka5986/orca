"""Token-usage formatting and published xAI list-price estimates.

Prices are USD per million tokens from the xAI models page (text models, long-context
threshold 200k prompt tokens). They are an estimate, not a bill. Cached input tokens are
priced at the cached rate when the API reports them.
"""

from __future__ import annotations

from orca.client import Usage

# (input, cached input, output) below 200k, then at or above 200k prompt tokens.
_LOW_HIGH = tuple[tuple[float, float, float], tuple[float, float, float]]

PRICES: dict[str, _LOW_HIGH] = {
    "grok-4.7": ((2.0, 0.50, 6.0), (4.0, 1.0, 12.0)),
    "grok-4.6": ((2.0, 0.50, 6.0), (4.0, 1.0, 12.0)),
    "grok-4.5": ((2.0, 0.30, 6.0), (4.0, 0.60, 12.0)),
    "grok-4.3": ((1.25, 0.20, 2.50), (2.50, 0.40, 5.0)),
    "grok-4.20-0309-reasoning": ((1.25, 0.20, 2.50), (2.50, 0.40, 5.0)),
    "grok-4.20-0309-non-reasoning": ((1.25, 0.20, 2.50), (2.50, 0.40, 5.0)),
    "grok-4.20-multi-agent-0309": ((1.25, 0.20, 2.50), (2.50, 0.40, 5.0)),
}

LONG_CONTEXT_TOKENS = 200_000


def price_for(model: str) -> _LOW_HIGH | None:
    if model in PRICES:
        return PRICES[model]
    for name in sorted(PRICES, key=len, reverse=True):
        if model.startswith(name + "-"):
            return PRICES[name]
    return None


def estimate_usd(model: str, usage: Usage) -> float | None:
    tiers = price_for(model)
    if tiers is None:
        return None
    low, high = tiers
    rates = high if usage.prompt_tokens >= LONG_CONTEXT_TOKENS else low
    input_rate, cached_rate, output_rate = rates
    cached = min(max(usage.cached_tokens, 0), usage.prompt_tokens)
    fresh = usage.prompt_tokens - cached
    total = fresh * input_rate + cached * cached_rate + usage.completion_tokens * output_rate
    return total / 1_000_000


def format_usage(model: str, usage: Usage | None) -> str:
    if usage is None:
        return "usage: not reported by the API\n"
    cached = f", {usage.cached_tokens} cached" if usage.cached_tokens else ""
    cost = estimate_usd(model, usage)
    missing = ", no price for this model"
    cost_text = missing if cost is None else f", est. ${cost:.6f}"
    return (
        f"usage: {usage.prompt_tokens} prompt{cached} + "
        f"{usage.completion_tokens} completion = {usage.total_tokens} tokens{cost_text}\n"
    )
