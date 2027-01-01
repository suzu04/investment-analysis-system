from datetime import datetime, timezone

from investment_system.common.schemas import (
    AnalysisRequest, DataQuality, DataStatus, DatasetSnapshot, Signal,
)
from investment_system.departments.flows import FlowAnalysis


def snapshot(records, symbol=None):
    return DatasetSnapshot(
        dataset="flows", symbol=symbol, records=records, source="test",
        data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )


def test_flow_analysis_filters_common_snapshot_to_requested_symbol():
    result = FlowAnalysis().analyze(AnalysisRequest(
        symbol="7203.T",
        datasets={"flows": snapshot([
            {"symbol": "6758.T", "date": "2026-12-31", "net_flow": 999},
            {"symbol": "7203.T", "date": "2026-12-30", "net_flow": 120},
            {"symbol": "7203.T", "date": "2026-12-31", "net_flow": 200},
        ])},
    ))

    assert result.signal == Signal.neutral
    assert result.metrics["net_flow"] == 200
    assert result.metrics["observation_date"] == "2026-12-31"
    assert result.metrics["symbol_filter_applied"] is True


def test_flow_analysis_does_not_substitute_other_symbols_when_target_missing():
    result = FlowAnalysis().analyze(AnalysisRequest(
        symbol="7203.T",
        datasets={"flows": snapshot([
            {"symbol": "6758.T", "date": "2026-12-31", "net_flow": 999},
        ])},
    ))

    assert result.signal == Signal.unavailable
    assert result.confidence == 0


def test_flow_analysis_rejects_mixed_dated_and_undated_records():
    result = FlowAnalysis().analyze(AnalysisRequest(
        symbol="7203.T",
        datasets={"flows": snapshot([
            {"date": "2026-12-31", "net_flow": 100},
            {"net_flow": 200},
        ])},
    ))

    assert result.signal == Signal.unavailable
    assert result.metrics["dated_record_count"] == 1
    assert result.metrics["undated_record_count"] == 1


def test_flow_analysis_normalizes_timestamp_dates_before_selecting_latest():
    result = FlowAnalysis().analyze(AnalysisRequest(
        symbol="7203.T",
        datasets={"flows": snapshot([
            {"date": "2026-12-30T23:00:00Z", "net_flow": 100},
            {"date": "2026-12-31", "net_flow": 200},
        ])},
    ))

    assert result.metrics["net_flow"] == 200
    assert result.metrics["observation_date"] == "2026-12-31"


def test_flow_analysis_rejects_untagged_records_from_another_snapshot_symbol():
    result = FlowAnalysis().analyze(AnalysisRequest(
        symbol="7203.T",
        datasets={"flows": snapshot([
            {"date": "2026-12-31", "net_flow": 999},
        ], symbol="6758.T")},
    ))
    assert result.signal == Signal.unavailable
    assert result.metrics["symbol_scope_rejected"] is True



def test_flow_metrics_count_untagged_rows_excluded_from_mixed_symbol_snapshot():
    result = FlowAnalysis().analyze(AnalysisRequest(
        symbol="7203.T",
        datasets={"flows": snapshot([
            {"symbol": "7203.T", "date": "2026-12-31", "net_flow": 100},
            {"symbol": "6758.T", "date": "2026-12-31", "net_flow": 999},
            {"date": "2026-12-31", "net_flow": 500},
        ])},
    ))

    assert result.signal == Signal.neutral
    assert result.metrics["net_flow"] == 100
    assert result.metrics["excluded_untagged_or_other_symbol_records"] == 2



def test_flow_without_supported_metrics_remains_unavailable_with_reliability_metadata():
    result = FlowAnalysis().analyze(AnalysisRequest(
        symbol="7203.T",
        datasets={"flows": snapshot([
            {"date": "2026-12-31", "unrelated_value": 123},
        ])},
    ))

    assert result.signal == Signal.unavailable
    assert result.metrics["input_data_reliability"] == 1.0
    assert result.metrics["method_confidence"] == 0.0
