from datetime import datetime, timezone

from investment_system.common.schemas import (
    AnalysisRequest, DataQuality, DataStatus, DatasetSnapshot, Signal,
)
from investment_system.departments.fundamental import FundamentalAnalysis


def snapshot(records):
    return DatasetSnapshot(
        dataset="fundamental",
        symbol="JP_UNIVERSE",
        records=records,
        source="test",
        data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high,
        status=DataStatus.available,
    )


def test_fundamental_analysis_filters_common_snapshot_to_requested_symbol():
    result = FundamentalAnalysis().analyze(AnalysisRequest(
        symbol="7203.T",
        datasets={"fundamental": snapshot([
            {"symbol": "7203.T", "date": "2026-09-30", "revenue_growth": 0.1},
            {"symbol": "6758.T", "date": "2026-12-31", "revenue_growth": 0.9},
        ])},
    ))

    assert result.signal != Signal.unavailable
    assert result.metrics["revenue_growth"] == 0.1
    assert result.metrics["symbol_filter_applied"] is True
    assert result.metrics["excluded_other_or_untagged_record_count"] == 1


def test_fundamental_analysis_does_not_substitute_another_symbol_when_target_missing():
    result = FundamentalAnalysis().analyze(AnalysisRequest(
        symbol="7203.T",
        datasets={"fundamental": snapshot([
            {"symbol": "6758.T", "date": "2026-12-31", "revenue_growth": 0.9},
        ])},
    ))

    assert result.signal == Signal.unavailable
    assert result.metrics["symbol_filter_applied"] is True
    assert "7203.T" in result.risks[0]


def test_fundamental_analysis_excludes_untagged_rows_from_tagged_common_snapshot():
    result = FundamentalAnalysis().analyze(AnalysisRequest(
        symbol="7203.T",
        datasets={"fundamental": snapshot([
            {"symbol": "7203.T", "date": "2026-09-30", "revenue_growth": 0.1},
            {"date": "2026-12-31", "revenue_growth": 0.9},
        ])},
    ))

    assert result.signal != Signal.unavailable
    assert result.metrics["revenue_growth"] == 0.1
    assert result.metrics["excluded_other_or_untagged_record_count"] == 1


def test_fundamental_analysis_rejects_untagged_rows_from_another_subject():
    result = FundamentalAnalysis().analyze(AnalysisRequest(
        symbol="7203.T",
        datasets={"fundamental": DatasetSnapshot(
            dataset="fundamental",
            symbol="JP_UNIVERSE",
            records=[{"date": "2026-12-31", "revenue_growth": 0.9}],
            source="test",
            data_as_of=datetime.now(timezone.utc),
            quality=DataQuality.high,
            status=DataStatus.available,
        )},
    ))

    assert result.signal == Signal.unavailable
    assert result.metrics["symbol_scope_rejected"] is True
