from datetime import datetime, timezone

import pandas as pd

from investment_system.common.schemas import (
    AnalysisRequest, DataQuality, DataStatus, DatasetSnapshot, Signal,
)
from investment_system.departments.market_series import normalize_market_frame
from investment_system.departments.technical import (
    TechnicalAnalysis, calculate_indicators,
)


def test_indicators_are_calculated_from_close_series():
    close = pd.Series([100 + i * 0.5 for i in range(60)])
    result = calculate_indicators(close)
    assert result["sma20"] is not None
    assert result["sma50"] is not None
    assert result["rsi14"] is not None
    assert result["macd"] is not None
    assert result["bollinger_upper"] >= result["bollinger_middle"]
    assert result["bollinger_middle"] >= result["bollinger_lower"]


def test_technical_returns_unavailable_without_market_data():
    request = AnalysisRequest(symbol="TEST")
    result = TechnicalAnalysis().analyze(request)
    assert result.signal == Signal.unavailable
    assert result.confidence == 0


def test_technical_analyzes_market_snapshot():
    records = [
        {"date": f"2026-01-{i:02d}", "close": 100 + i, "volume": 1000 + i}
        for i in range(1, 31)
    ]
    snapshot = DatasetSnapshot(
        dataset="market", symbol="TEST", records=records, source="unit-test",
        data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    request = AnalysisRequest(symbol="TEST", datasets={"market": snapshot})
    result = TechnicalAnalysis().analyze(request)
    assert result.department == "technical"
    assert result.signal in (Signal.bullish, Signal.neutral, Signal.bearish)
    assert result.metrics["observations"] == 30
    assert result.confidence > 0


def test_market_series_is_sorted_deduplicated_and_invalid_rows_are_removed():
    records = [
        {"date": "2026-01-03", "close": 103, "volume": 130},
        {"date": "2026-01-01", "close": 101, "volume": 110},
        {"date": "2026-01-02", "close": 102, "volume": 120},
        {"date": "2026-01-02", "close": 202, "volume": 220},
        {"date": "2026-01-04", "close": 0, "volume": 140},
        {"date": "not-a-date", "close": 105, "volume": 150},
        {"date": "2026-01-05", "close": float("nan"), "volume": 160},
    ]
    frame, diagnostics = normalize_market_frame(records)

    assert frame["date"].dt.strftime("%Y-%m-%d").tolist() == [
        "2026-01-01", "2026-01-03"
    ]
    assert frame["close"].tolist() == [101, 103]
    assert diagnostics == {
        "raw_records": 7,
        "invalid_close_rows": 2,
        "invalid_date_rows": 1,
        "duplicate_date_rows": 1,
        "conflicting_duplicate_date_rows": 2,
        "conflicting_duplicate_date_groups": 1,
        "observations": 2,
    }


def test_technical_marks_report_partial_when_market_rows_are_removed():
    records = [
        {"date": f"2026-01-{i:02d}", "close": 100 + i}
        for i in range(1, 21)
    ]
    records.append({"date": "2026-01-20", "close": 999})
    records.append({"date": "2026-01-21", "close": -1})
    snapshot = DatasetSnapshot(
        dataset="market", symbol="TEST", records=records, source="unit-test",
        data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    result = TechnicalAnalysis().analyze(
        AnalysisRequest(symbol="TEST", datasets={"market": snapshot})
    )
    assert result.data_status == DataStatus.partial
    assert result.metrics["duplicate_date_rows"] == 1
    assert result.metrics["conflicting_duplicate_date_groups"] == 1
    assert result.metrics["invalid_close_rows"] == 1
    assert result.metrics["observations"] == 19


def test_rsi_of_flat_price_series_is_neutral():
    result = calculate_indicators(pd.Series([100.0] * 30))
    assert result["rsi14"] == 50.0


def test_market_series_keeps_exact_duplicate_observations_once():
    frame, diagnostics = normalize_market_frame([
        {"date": "2026-01-01", "close": 101, "volume": 1000},
        {"date": "2026-01-01T12:00:00Z", "close": 101, "volume": 1000},
        {"date": "2026-01-02", "close": 102, "volume": 1100},
    ])

    assert frame["close"].tolist() == [101, 102]
    assert diagnostics["duplicate_date_rows"] == 1
    assert diagnostics["conflicting_duplicate_date_groups"] == 0
    assert diagnostics["observations"] == 2


def test_market_series_rejects_conflicting_ohlcv_for_same_date():
    frame, diagnostics = normalize_market_frame([
        {"date": "2026-01-01", "open": 100, "high": 103, "low": 99, "close": 101, "volume": 1000},
        {"date": "2026-01-01T12:00:00Z", "open": 100, "high": 103, "low": 99, "close": 101, "volume": 2000},
        {"date": "2026-01-02", "open": 101, "high": 104, "low": 100, "close": 102, "volume": 1100},
    ])

    assert frame["date"].dt.strftime("%Y-%m-%d").tolist() == ["2026-01-02"]
    assert diagnostics["conflicting_duplicate_date_groups"] == 1
    assert diagnostics["observations"] == 1
