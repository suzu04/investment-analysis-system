from datetime import datetime, timezone

import pytest

from investment_system.common.schemas import (
    AnalysisRequest, DataQuality, DataStatus, DatasetSnapshot, Signal,
)
from investment_system.departments.fundamental import FundamentalAnalysis


def _snapshot(record):
    return DatasetSnapshot(
        dataset="fundamental",
        symbol="7203.T",
        records=[record],
        source="jquants_api_v2",
        data_as_of=datetime(2026, 8, 4, tzinfo=timezone.utc),
        quality=DataQuality.medium,
        status=DataStatus.available,
        warnings=[],
    )


def test_fundamental_analysis_scores_growth_profitability_balance_and_cashflow():
    record = {
        "revenue_growth": 0.10,
        "operating_profit_growth": 0.20,
        "net_income_growth": 0.15,
        "eps_growth": 0.10,
        "roe": 0.12,
        "operating_margin_change": 0.01,
        "net_margin_change": 0.005,
        "equity_ratio": 0.36,
        "debt_to_equity": 1.7,
        "operating_cash_flow_to_net_income": 1.2,
        "revenue": 1000,
        "operating_profit": 100,
        "net_income": 80,
        "eps": 100,
    }
    result = FundamentalAnalysis().analyze(
        AnalysisRequest(symbol="7203.T", datasets={"fundamental": _snapshot(record)})
    )
    assert result.signal in (Signal.bullish, Signal.neutral, Signal.bearish)
    assert result.confidence > 0
    assert "10項目・4領域" in result.summary
    assert result.metrics["revenue"] == 1000
    assert any("営業利益前年同期比" in item for item in result.evidence)
    assert any("PER/PBR" in item for item in result.risks)
    assert -1 <= result.score <= 1


def test_fundamental_analysis_uses_only_available_metrics_and_excludes_per_pb():
    record = {"revenue_growth": 0.10, "net_income_growth": -0.10, "pe": 8, "pb": 0.8}
    result = FundamentalAnalysis().analyze(
        AnalysisRequest(symbol="7203.T", datasets={"fundamental": _snapshot(record)})
    )
    assert "2項目・1領域" in result.summary
    assert result.metrics["pe"] == 8
    assert result.metrics["pb"] == 0.8
    assert result.score == pytest.approx((0.2 * 0.15 + -0.15 * 0.15) / 0.30)


def test_fundamental_analysis_is_unavailable_when_only_raw_financials_exist():
    result = FundamentalAnalysis().analyze(
        AnalysisRequest(
            symbol="7203.T",
            datasets={"fundamental": _snapshot({"revenue": 1000, "net_income": 100})},
        )
    )
    assert result.signal == Signal.unavailable
    assert result.confidence == 0
