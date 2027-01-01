from datetime import datetime, timezone

from investment_system.common.schemas import (
    AnalysisRequest, DataQuality, DataStatus, DatasetSnapshot, Signal,
)
from investment_system.departments.fundamental import FundamentalAnalysis


def test_fundamental_analysis_preserves_unit_diagnostics_when_all_metrics_are_rejected():
    snapshot = DatasetSnapshot(
        dataset="fundamental",
        symbol="TEST",
        records=[{
            "date": "2026-12-31",
            "revenue_growth": 12,
            "revenue_growth_unit": "percent",
            "roe": 15,
            "roe_unit": "percent",
            "pe": 15,
            "pe_unit": "ratio",
        }],
        source="test",
        data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high,
        status=DataStatus.available,
    )

    result = FundamentalAnalysis().analyze(
        AnalysisRequest(symbol="TEST", datasets={"fundamental": snapshot})
    )

    assert result.signal == Signal.unavailable
    assert result.confidence == 0
    assert result.metrics["invalid_metric_units"] == {
        "revenue_growth": "percent",
        "roe": "percent",
        "pe": "ratio",
    }
    assert result.metrics["available_metric_count"] == 0
    assert result.metrics["missing_metrics"] == [
        "revenue_growth", "earnings_growth", "roe", "pe", "pb", "debt_to_equity",
    ]
    assert any("単位不適合で除外した項目" in risk for risk in result.risks)
