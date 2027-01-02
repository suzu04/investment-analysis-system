from datetime import datetime, timezone

from investment_system.common.data_reliability import (
    input_data_reliability,
    input_data_reliability_for_snapshots,
)
from investment_system.common.schemas import DataQuality, DataStatus, DatasetSnapshot


def _snapshot(*, quality=DataQuality.high, status=DataStatus.available):
    return DatasetSnapshot(
        dataset="market",
        source="test",
        records=[{"date": "2026-12-31", "close": 100}],
        quality=quality,
        status=status,
        data_as_of=datetime(2026, 12, 31, tzinfo=timezone.utc),
    )


def test_reliability_separates_quality_status_and_integrity():
    result = input_data_reliability(
        _snapshot(quality=DataQuality.medium, status=DataStatus.partial),
        {
            "raw_records": 100,
            "invalid_close_rows": 2,
            "invalid_date_rows": 1,
            "duplicate_date_rows": 4,
            "conflicting_duplicate_date_rows": 2,
        },
    )

    assert result["input_data_quality_score"] == 0.8
    assert result["input_data_status_score"] == 0.75
    assert result["input_data_integrity_score"] == 0.95
    assert result["input_data_reliability"] == 0.57
    assert result["input_data_excluded_record_ratio"] == 0.05
    assert result["input_data_freshness_included"] is False


def test_low_quality_and_partial_status_reduce_input_reliability():
    high = input_data_reliability(_snapshot())
    low = input_data_reliability(
        _snapshot(quality=DataQuality.low, status=DataStatus.partial)
    )

    assert high["input_data_reliability"] == 1.0
    assert low["input_data_reliability"] == 0.375


def test_missing_diagnostics_do_not_invent_excluded_records():
    result = input_data_reliability(_snapshot(), {})

    assert result["input_data_integrity_score"] == 1.0
    assert result["input_data_excluded_record_ratio"] == 0.0



def test_multi_dataset_reliability_preserves_inputs_and_uses_conservative_minimum():
    result = input_data_reliability_for_snapshots({
        "market": _snapshot(),
        "macro": _snapshot(quality=DataQuality.medium, status=DataStatus.partial),
    })

    assert result["input_data_reliability"] == 0.6
    assert result["input_data_reliability_aggregation"] == "minimum"
    assert result["input_data_reliability_input_count"] == 2
    assert result["input_data_reliability_by_dataset"]["market"]["input_data_reliability"] == 1.0
    assert result["input_data_reliability_by_dataset"]["macro"]["input_data_reliability"] == 0.6
    assert result["input_data_freshness_included"] is False


def test_multi_dataset_reliability_empty_inputs_is_unknown_not_zero():
    result = input_data_reliability_for_snapshots({})

    assert result["input_data_reliability"] is None
    assert result["input_data_reliability_input_count"] == 0



def test_stale_status_is_reported_but_not_double_counted_as_reliability():
    result = input_data_reliability(
        _snapshot(quality=DataQuality.high, status=DataStatus.stale)
    )

    assert result["input_data_reliability"] == 1.0
    assert result["input_data_status_score"] == 1.0
    assert result["input_data_stale_status"] is True
    assert result["input_data_freshness_included"] is False



def test_exact_duplicate_rows_do_not_reduce_integrity_score():
    result = input_data_reliability(
        _snapshot(),
        {"raw_records": 10, "duplicate_date_rows": 4},
    )

    assert result["input_data_integrity_score"] == 1.0
    assert result["input_data_excluded_record_ratio"] == 0.0


def test_conflicting_duplicate_rows_reduce_integrity_score():
    result = input_data_reliability(
        _snapshot(),
        {"raw_records": 10, "conflicting_duplicate_date_rows": 2},
    )

    assert result["input_data_integrity_score"] == 0.8
    assert result["input_data_excluded_record_ratio"] == 0.2



def test_empty_snapshot_has_zero_input_reliability_even_if_metadata_says_available():
    snapshot = DatasetSnapshot(
        dataset="macro",
        source="test",
        records=[],
        quality=DataQuality.high,
        status=DataStatus.available,
    )

    result = input_data_reliability(snapshot)

    assert result["input_data_reliability"] == 0.0
    assert result["input_data_status_score"] == 0.0
    assert result["input_data_observation_count"] == 0
    assert result["input_data_no_observations"] is True
