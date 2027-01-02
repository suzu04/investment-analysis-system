from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest

from investment_system.backtesting.data_loader import BacktestDataLoader


def _snapshot(
    snapshot_id,
    *,
    timeframe="1d",
    rows=None,
    as_of="2026-01-03",
    source="provider",
    quality="high",
    status="available",
    warnings=None,
):
    return SimpleNamespace(
        id=snapshot_id,
        timeframe=timeframe,
        payload={"records": rows or []},
        data_as_of=datetime.fromisoformat(as_of).replace(tzinfo=timezone.utc),
        source=source,
        quality=quality,
        status=status,
        warnings=warnings or [],
    )


def _row(day, open_price, close, *, high=None, low=None, volume=100):
    return {
        "date": day,
        "open": open_price,
        "high": high if high is not None else max(open_price, close) + 1,
        "low": low if low is not None else min(open_price, close) - 1,
        "close": close,
        "volume": volume,
    }


def test_loader_merges_daily_snapshots_and_prefers_newest_duplicate():
    latest = _snapshot(
        "latest",
        rows=[
            _row("2026-01-02", 21, 21),
            _row("2026-01-03", 30, 30),
        ],
        as_of="2026-01-03",
        source="new-provider",
        quality="high",
        status="partial",
    )
    weekly = _snapshot(
        "weekly",
        timeframe="1wk",
        rows=[_row("2026-01-03", 500, 500)],
        as_of="2026-01-03",
    )
    older = _snapshot(
        "older",
        rows=[
            _row("2026-01-01", 10, 10),
            _row("2026-01-02", 20, 20),
        ],
        as_of="2026-01-02",
        source="old-provider",
        quality="medium",
        status="available",
    )
    loader = BacktestDataLoader(session=None)
    loader.service.search_dataset = lambda *args, **kwargs: [latest, weekly, older]

    result = loader.load("TEST", date(2026, 1, 1), date(2026, 1, 3))

    assert [row["close"] for row in result.records] == [10, 21, 30]
    assert result.source == "new-provider"
    assert result.quality == "medium"
    assert result.status == "partial"
    assert result.latest_status == "partial"
    assert any("snapshotを統合" in warning for warning in result.warnings)
    assert any("日付重複1件" in warning for warning in result.warnings)


def test_loader_excludes_inconsistent_ohlcv_rows_and_keeps_valid_rows():
    loader = BacktestDataLoader(session=None)
    snapshot = _snapshot(
        "daily",
        rows=[
            _row("2026-01-01", 100, 100, high=99),
            _row("2026-01-02", 100, 101, volume=True),
            _row("2026-01-03", 100, 102),
        ],
    )
    loader.service.search_dataset = lambda *args, **kwargs: [snapshot]

    result = loader.load("TEST", date(2026, 1, 1), date(2026, 1, 3))

    assert len(result.records) == 1
    assert result.records[0]["date"] == "2026-01-03"
    assert any("不正なOHLCV行2件" in warning for warning in result.warnings)


def test_loader_excludes_fractional_share_volume():
    loader = BacktestDataLoader(session=None)
    snapshot = _snapshot(
        "daily",
        rows=[
            _row("2026-01-01", 100, 100, volume=100.5),
            _row("2026-01-02", 100, 101, volume=100),
        ],
    )
    loader.service.search_dataset = lambda *args, **kwargs: [snapshot]

    result = loader.load("TEST", date(2026, 1, 1), date(2026, 1, 2))

    assert [row["date"] for row in result.records] == ["2026-01-02"]
    assert result.records[0]["volume"] == 100
    assert any("不正なOHLCV行1件" in warning for warning in result.warnings)


def test_loader_reports_missing_daily_history():
    loader = BacktestDataLoader(session=None)
    loader.service.search_dataset = lambda *args, **kwargs: []

    with pytest.raises(LookupError, match="not found"):
        loader.load("MISSING", date(2026, 1, 1), date(2026, 1, 3))
