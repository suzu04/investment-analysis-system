from datetime import datetime, timedelta, timezone

from investment_system.data.freshness import evaluate_freshness


def test_freshness_uses_dataset_specific_age_limits():
    now = datetime(2026, 12, 23, tzinfo=timezone.utc)
    market = evaluate_freshness("market", now - timedelta(days=8), now=now)
    macro = evaluate_freshness("macro", now - timedelta(days=30), now=now)
    fundamental = evaluate_freshness("fundamental", now - timedelta(days=181), now=now)

    assert market["status"] == "stale"
    assert market["max_age_days"] == 7
    assert macro["status"] == "available"
    assert macro["max_age_days"] == 45
    assert fundamental["status"] == "stale"
    assert fundamental["max_age_days"] == 180


def test_freshness_preserves_partial_status_and_reports_missing_or_future_dates():
    now = datetime(2026, 12, 23, tzinfo=timezone.utc)
    partial = evaluate_freshness("market", now - timedelta(days=1), "partial", now)
    missing = evaluate_freshness("flows", None, now=now)
    future = evaluate_freshness("market", now + timedelta(days=2), now=now)

    assert partial["status"] == "partial"
    assert missing["status"] == "unavailable"
    assert missing["warning"]
    assert future["status"] == "unavailable"
    assert "未来" in future["warning"]


def test_freshness_rejects_unknown_status_values():
    now = datetime(2026, 12, 23, tzinfo=timezone.utc)
    result = evaluate_freshness("market", now, "unknown", now)
    assert result["status"] == "unavailable"
