import pytest

from orca.client import Usage
from orca.pricing import estimate_usd, format_usage


def test_grok_4_7_short_context_cost():
    usage = Usage(11, 7, 18, 0)
    assert estimate_usd("grok-4.7", usage) == pytest.approx(0.000064)
    text = format_usage("grok-4.7", usage)
    assert "11 prompt + 7 completion = 18 tokens" in text
    assert "est. $0.000064" in text


def test_cached_and_long_context_rates():
    cached = Usage(100, 10, 110, 40)
    # 60 * $2.00 + 40 * $0.50 + 10 * $6.00 = $0.000200
    assert estimate_usd("grok-4.7", cached) == pytest.approx(0.000200)
    assert "40 cached" in format_usage("grok-4.7", cached)

    long_context = Usage(200_000, 1, 200_001, 0)
    # 200000 * $4.00 + 1 * $12.00 = $0.800012
    assert estimate_usd("grok-4.7", long_context) == pytest.approx(0.800012)


def test_snapshot_alias_and_unknown_model():
    usage = Usage(1_000, 0, 1_000, 0)
    # Short-context grok-4.5 input is $2.00 / 1M, including dated snapshots.
    assert estimate_usd("grok-4.5-2026-01-01", usage) == pytest.approx(0.002)
    assert estimate_usd("grok-unknown", usage) is None
    assert "no price for this model" in format_usage("grok-unknown", usage)
    assert format_usage("grok-4.7", None) == "usage: not reported by the API\n"
