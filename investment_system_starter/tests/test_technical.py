from datetime import datetime, timezone

import pandas as pd

from investment_system.common.schemas import (
    AnalysisRequest, DataQuality, DataStatus, DatasetSnapshot, Signal,
)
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
