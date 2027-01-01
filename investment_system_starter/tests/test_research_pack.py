from datetime import datetime, timezone

from investment_system.departments.research_pack import (
    dataset_freshness, review_research_package,
)


def test_review_flags_opposing_signals_without_resolving_them():
    package = {"reports": [
        {"report_id": "r1", "department_id": "market", "subject": "7203.T", "status": "available",
         "body": {"analysis": {"signal": "bullish"}}, "limitations": []},
        {"report_id": "r2", "department_id": "flows", "subject": "7203.T", "status": "available",
         "body": {"analysis": {"signal": "bearish"}}, "limitations": []},
    ], "datasets": []}
    result = review_research_package(package)
    assert result["signal_distribution"] == {"bullish": 1, "bearish": 1}
    assert any(x["type"] == "directional_disagreement" for x in result["issues"])


def test_review_flags_mixed_subjects_and_duplicate_departments():
    package = {"reports": [
        {"report_id": "r1", "department_id": "market", "subject": "7203.T", "status": "available", "body": {}},
        {"report_id": "r2", "department_id": "market", "subject": "AAPL", "status": "partial", "body": {}},
    ], "datasets": []}
    result = review_research_package(package)
    types = {x["type"] for x in result["issues"]}
    assert "mixed_subjects" in types and "multiple_reports_same_department" in types
    assert result["unverified_items"][0]["type"] == "report_status"


def test_review_preserves_limitations_and_dataset_warnings():
    package = {"reports": [{"report_id": "r1", "department_id": "company", "subject": "7203.T",
        "status": "available", "body": {}, "limitations": ["財務データは四半期ベース"]}],
        "datasets": [{"dataset_id": "d1", "dataset_type": "market", "status": "partial",
                      "quality": "low", "warnings": ["一部欠損"]}]}
    result = review_research_package(package)
    assert result["limitations"][0]["text"] == "財務データは四半期ベース"
    assert any(x["type"] == "dataset_warning" for x in result["unverified_items"])
    assert any(x["type"] == "dataset_quality_or_status" for x in result["unverified_items"])


def test_review_handles_empty_package():
    result = review_research_package({"reports": [], "datasets": []})
    assert result["report_count"] == 0 and result["issues"] == []


def test_review_detects_different_coverage_periods_for_same_dataset_type():
    datasets = [
        {"dataset_id": "m1", "dataset_type": "market", "quality": "high", "status": "available",
         "payload": {"records": [{"date": "2026-01-01"}, {"date": "2026-01-31"}]}},
        {"dataset_id": "m2", "dataset_type": "market", "quality": "high", "status": "available",
         "payload": {"records": [{"date": "2026-02-01"}, {"date": "2026-02-28"}]}},
    ]
    reports = [
        {"report_id": "r1", "department_id": "market", "status": "available",
         "input_dataset_ids": ["m1"], "body": {}},
        {"report_id": "r2", "department_id": "technical", "status": "available",
         "input_dataset_ids": ["m2"], "body": {}},
    ]
    result = review_research_package({"reports": reports, "datasets": datasets})
    issue = next(x for x in result["issues"] if x["type"] == "inconsistent_data_periods")
    assert issue["details"][0]["dataset_type"] == "market"
    assert len(issue["details"][0]["ranges"]) == 2
    assert {item["start"] for item in result["period_coverage"]} == {
        "2026-01-01", "2026-02-01"
    }


def test_review_does_not_flag_shared_identical_periods():
    dataset = {"dataset_id": "m1", "dataset_type": "market", "quality": "high", "status": "available",
               "payload": {"records": [{"date": "2026-01-01"}, {"date": "2026-01-31"}]}}
    reports = [
        {"report_id": "r1", "department_id": "market", "status": "available",
         "input_dataset_ids": ["m1"], "body": {}},
        {"report_id": "r2", "department_id": "technical", "status": "available",
         "input_dataset_ids": ["m1"], "body": {}},
    ]
    result = review_research_package({"reports": reports, "datasets": [dataset]})
    assert not any(x["type"] == "inconsistent_data_periods" for x in result["issues"])



def test_review_flags_metadata_conflicts_for_same_subject_and_dataset_type():
    datasets = [
        {"dataset_id": "m-jpy", "dataset_type": "market", "subject": "7203.T",
         "unit": "JPY/share", "currency": "JPY", "timezone": "Asia/Tokyo",
         "quality": "high", "status": "available", "payload": {}},
        {"dataset_id": "m-usd", "dataset_type": "market", "subject": "7203.T",
         "unit": "USD/share", "currency": "USD", "timezone": "UTC",
         "quality": "high", "status": "available", "payload": {}},
    ]
    reports = [
        {"report_id": "r1", "department_id": "market", "status": "available",
         "input_dataset_ids": ["m-jpy"], "body": {}},
        {"report_id": "r2", "department_id": "technical", "status": "available",
         "input_dataset_ids": ["m-usd"], "body": {}},
    ]
    result = review_research_package({"reports": reports, "datasets": datasets})
    issue = next(x for x in result["issues"] if x["type"] == "inconsistent_data_metadata")
    assert {item["field"] for item in issue["details"]} == {"unit", "currency", "timezone"}


def test_review_flags_market_and_timeframe_comparison_mismatches():
    datasets = [
        {"dataset_id": "daily", "dataset_type": "market", "subject": "7203.T",
         "market": "JP", "timeframe": "1d", "unit": "JPY/share"},
        {"dataset_id": "hourly", "dataset_type": "market_ohlcv", "subject": "7203.T",
         "market": "US", "timeframe": "1h", "unit": "JPY/share"},
    ]
    result = review_research_package({"reports": [], "datasets": datasets})
    issue = next(x for x in result["issues"] if x["type"] == "inconsistent_data_metadata")
    assert {item["field"] for item in issue["details"]} == {"market", "timeframe"}


def test_review_flags_missing_metadata_when_comparable_dataset_has_value():
    datasets = [
        {"dataset_id": "market-with-currency", "dataset_type": "market", "subject": "7203.T",
         "unit": "JPY/share", "currency": "JPY", "timezone": "Asia/Tokyo",
         "quality": "high", "status": "available", "payload": {}},
        {"dataset_id": "market-without-currency", "dataset_type": "market_ohlcv", "subject": "7203.T",
         "unit": "JPY/share", "timezone": "Asia/Tokyo",
         "quality": "high", "status": "available", "payload": {}},
    ]
    result = review_research_package({"reports": [], "datasets": datasets})
    issue = next(x for x in result["issues"] if x["type"] == "incomplete_data_metadata")
    detail = next(item for item in issue["details"] if item["field"] == "currency")
    assert detail["known_values"] == ["JPY"]
    assert detail["known_dataset_ids"] == ["market-with-currency"]
    assert detail["missing_dataset_ids"] == ["market-without-currency"]


def test_review_does_not_compare_metadata_across_different_subjects():
    datasets = [
        {"dataset_id": "jpy", "dataset_type": "market", "subject": "7203.T",
         "unit": "JPY/share", "currency": "JPY", "quality": "high", "status": "available"},
        {"dataset_id": "usd", "dataset_type": "market", "subject": "AAPL",
         "unit": "USD/share", "currency": "USD", "quality": "high", "status": "available"},
    ]
    result = review_research_package({"reports": [], "datasets": datasets})
    assert not any(x["type"] == "inconsistent_data_metadata" for x in result["issues"])



def test_review_flags_macro_dataset_without_declared_unit():
    package = {
        "reports": [],
        "datasets": [{
            "dataset_id": "macro-no-unit",
            "dataset_type": "macro",
            "subject": "GLOBAL",
            "quality": "medium",
            "status": "available",
            "payload": {"records": [{"date": "2026-12-31", "inflation": 2.5}]},
        }],
    }
    result = review_research_package(package)
    item = next(
        item for item in result["unverified_items"]
        if item["type"] == "missing_dataset_metadata"
    )
    assert item["dataset_id"] == "macro-no-unit"
    assert item["missing_fields"] == ["unit"]


def test_review_does_not_flag_macro_dataset_with_declared_unit():
    package = {
        "reports": [],
        "datasets": [{
            "dataset_id": "macro-percent",
            "dataset_type": "macro",
            "subject": "GLOBAL",
            "unit": "percentage_point",
            "quality": "medium",
            "status": "available",
            "payload": {"records": [{"date": "2026-12-31", "inflation": 2.5}]},
        }],
    }
    result = review_research_package(package)
    assert not any(
        item["type"] == "missing_dataset_metadata"
        for item in result["unverified_items"]
    )


def test_review_flags_different_observation_vintages_for_same_subject_and_type():
    datasets = [
        {"dataset_id": "market-old", "dataset_type": "market", "subject": "7203.T",
         "data_as_of": "2026-12-29T06:00:00Z", "quality": "high", "status": "available"},
        {"dataset_id": "market-new", "dataset_type": "market", "subject": "7203.T",
         "data_as_of": "2026-12-31T06:00:00Z", "quality": "high", "status": "available"},
    ]
    reports = [
        {"report_id": "r-market", "department_id": "market", "status": "available",
         "input_dataset_ids": ["market-old"], "body": {}},
        {"report_id": "r-technical", "department_id": "technical", "status": "available",
         "input_dataset_ids": ["market-new"], "body": {}},
    ]
    result = review_research_package({"reports": reports, "datasets": datasets})
    issue = next(
        item for item in result["issues"]
        if item["type"] == "inconsistent_dataset_observation_dates"
    )
    detail = issue["details"][0]
    assert detail["dataset_type"] == "market"
    assert detail["subject"] == "7203.T"
    assert len(detail["vintages"]) == 2
    assert {report["report_id"] for item in detail["datasets"] for report in item["reports"]} == {
        "r-market", "r-technical"
    }


def test_review_does_not_flag_identical_observation_vintages():
    datasets = [
        {"dataset_id": "market-a", "dataset_type": "market", "subject": "7203.T",
         "data_as_of": "2026-12-31T06:00:00Z", "quality": "high", "status": "available"},
        {"dataset_id": "market-b", "dataset_type": "market", "subject": "7203.T",
         "data_as_of": "2026-12-31T06:00:00Z", "quality": "high", "status": "available"},
    ]
    result = review_research_package({"reports": [], "datasets": datasets})
    assert not any(
        item["type"] == "inconsistent_dataset_observation_dates"
        for item in result["issues"]
    )


def test_review_treats_equivalent_timezone_observation_timestamps_as_equal():
    datasets = [
        {"dataset_id": "market-utc", "dataset_type": "market", "subject": "7203.T",
         "data_as_of": "2026-12-31T06:00:00Z", "quality": "high", "status": "available"},
        {"dataset_id": "market-jst", "dataset_type": "market", "subject": "7203.T",
         "data_as_of": "2026-12-31T15:00:00+09:00", "quality": "high", "status": "available"},
    ]
    result = review_research_package({"reports": [], "datasets": datasets})
    assert not any(
        item["type"] == "inconsistent_dataset_observation_dates"
        for item in result["issues"]
    )



def test_review_detects_duplicate_market_dates_and_invalid_ohlc():
    dataset = {
        "dataset_id": "market-bad", "dataset_type": "market", "subject": "7203.T",
        "quality": "medium", "status": "partial",
        "payload": {"records": [
            {"date": "2026-01-05", "open": 100, "high": 105, "low": 98, "close": 103},
            {"date": "2026-01-05", "open": 100, "high": 95, "low": 98, "close": 103},
            {"date": "2026-01-06", "open": 100, "high": float("nan"), "low": 98, "close": 103},
        ]},
    }
    result = review_research_package({"reports": [], "datasets": [dataset]})
    issue = next(x for x in result["issues"] if x["type"] == "dataset_integrity")
    details = issue["details"][0]
    assert details["dataset_id"] == "market-bad"
    assert details["count"] == 2
    assert {x["type"] for x in result["dataset_integrity_issues"]} == {
        "duplicate_observation_dates", "invalid_ohlc_values"
    }


def test_review_does_not_apply_ohlc_checks_to_non_market_datasets():
    dataset = {"dataset_id": "fund", "dataset_type": "fundamental", "subject": "7203.T",
               "quality": "high", "status": "available",
               "payload": {"records": [{"date": "2026-01-01", "open": -1, "high": 0}]}}
    result = review_research_package({"reports": [], "datasets": [dataset]})
    assert result["dataset_integrity_issues"] == []

def test_review_discloses_lineage_intentionally_omitted_from_package():
    package = {
        "include_lineage": False,
        "reports": [{
            "report_id": "r1",
            "department_id": "market",
            "status": "available",
            "input_dataset_ids": ["d1", "d2"],
            "upstream_report_ids": ["r0"],
            "body": {},
            "limitations": [],
        }],
        "datasets": [],
    }
    result = review_research_package(package)
    note = next(
        item["text"] for item in result["limitations"]
        if "指定により省略" in item["text"]
    )
    assert "データセット参照 2 件" in note
    assert "レポート参照 1 件" in note
    assert not any(
        item.get("type") == "missing_dataset_reference"
        for item in result["unverified_items"]
    )

def test_dataset_freshness_prefers_observation_date_over_recent_fetch_time():
    now = datetime(2027, 1, 1, tzinfo=timezone.utc)
    result = dataset_freshness({
        "dataset_type": "market",
        "data_as_of": "2026-12-20T00:00:00Z",
        "fetched_at": "2026-12-31T23:00:00Z",
        "status": "available",
    }, now=now)
    assert result["state"] == "stale"
    assert result["age_days"] == 12.0
    assert result["threshold_days"] == 3


def test_review_flags_stale_dataset_in_ai_research_package():
    package = {
        "reports": [],
        "datasets": [{
            "dataset_id": "stale-market",
            "dataset_type": "market",
            "subject": "7203.T",
            "data_as_of": "2020-01-01T00:00:00Z",
            "fetched_at": "2026-12-31T23:00:00Z",
            "quality": "high",
            "status": "available",
            "warnings": [],
        }],
    }
    result = review_research_package(package)
    freshness = next(
        item for item in result["unverified_items"]
        if item["type"] == "dataset_freshness"
    )
    assert freshness["dataset_id"] == "stale-market"
    assert freshness["state"] == "stale"
    assert result["dataset_freshness"][0]["state"] == "stale"


def test_dataset_freshness_is_unknown_without_date_or_known_policy():
    now = datetime(2027, 1, 1, tzinfo=timezone.utc)
    no_timestamp = dataset_freshness({
        "dataset_type": "market", "status": "available",
    }, now=now)
    no_policy = dataset_freshness({
        "dataset_type": "custom_vendor_metric",
        "data_as_of": "2026-12-31T00:00:00Z",
        "status": "available",
    }, now=now)
    assert no_timestamp["state"] == "unknown"
    assert no_policy["state"] == "unknown"

def test_dataset_freshness_preserves_timestamp_precision():
    now = datetime(2027, 1, 1, 0, 0, tzinfo=timezone.utc)
    result = dataset_freshness({
        "dataset_type": "market",
        "data_as_of": "2026-12-31T23:00:00Z",
        "status": "available",
    }, now=now)
    assert result["age_days"] == 0.04
    assert result["state"] == "fresh"

def test_sector_membership_has_a_configured_long_cycle_freshness_window():
    now = datetime(2027, 1, 1, tzinfo=timezone.utc)
    result = dataset_freshness({
        "dataset_type": "sector_membership",
        "data_as_of": "2026-06-01T00:00:00Z",
        "status": "available",
    }, now=now)
    assert result["threshold_days"] == 365
    assert result["state"] == "fresh"

def test_recent_import_time_alone_does_not_certify_data_freshness():
    now = datetime(2027, 1, 1, tzinfo=timezone.utc)
    result = dataset_freshness({
        "dataset_type": "market",
        "fetched_at": "2026-12-31T23:00:00Z",
        "status": "available",
    }, now=now)
    assert result["state"] == "unknown"
    assert result["reference_field"] == "fetched_at_only"
    assert result["observation_date_verified"] is False
    assert result["age_days"] == 0.04



def test_review_flags_report_dataset_subject_mismatch():
    package = {
        "reports": [{
            "report_id": "r1",
            "department_id": "market",
            "subject": "7203.T",
            "status": "available",
            "input_dataset_ids": ["market-aapl"],
            "body": {},
        }],
        "datasets": [{
            "dataset_id": "market-aapl",
            "dataset_type": "market",
            "subject": "AAPL",
            "quality": "high",
            "status": "available",
            "payload": {"records": [{"date": "2026-12-31"}]},
        }],
    }
    result = review_research_package(package)
    issue = next(
        item for item in result["issues"]
        if item["type"] == "report_dataset_subject_mismatch"
    )
    assert issue["details"] == [{
        "report_id": "r1",
        "department_id": "market",
        "report_subject": "7203.T",
        "dataset_id": "market-aapl",
        "dataset_subject": "AAPL",
    }]


def test_review_allows_global_dataset_for_subject_specific_report():
    package = {
        "reports": [{
            "report_id": "r1",
            "department_id": "market",
            "subject": "7203.T",
            "status": "available",
            "input_dataset_ids": ["global-rates"],
            "body": {},
        }],
        "datasets": [{
            "dataset_id": "global-rates",
            "dataset_type": "macro",
            "subject": None,
            "quality": "high",
            "status": "available",
            "payload": {},
        }],
    }
    result = review_research_package(package)
    assert not any(
        item["type"] == "report_dataset_subject_mismatch"
        for item in result["issues"]
    )


def test_review_flags_upstream_report_subject_mismatch():
    package = {
        "reports": [
            {
                "report_id": "r-child",
                "department_id": "research_pack",
                "subject": "7203.T",
                "status": "available",
                "upstream_report_ids": ["r-parent"],
                "input_dataset_ids": [],
                "body": {},
            },
            {
                "report_id": "r-parent",
                "department_id": "market",
                "subject": "AAPL",
                "status": "available",
                "upstream_report_ids": [],
                "input_dataset_ids": [],
                "body": {},
            },
        ],
        "datasets": [],
    }
    result = review_research_package(package)
    issue = next(
        item for item in result["issues"]
        if item["type"] == "upstream_report_subject_mismatch"
    )
    assert issue["details"] == [{
        "report_id": "r-child",
        "department_id": "research_pack",
        "report_subject": "7203.T",
        "upstream_report_id": "r-parent",
        "upstream_department_id": "market",
        "upstream_subject": "AAPL",
    }]


def test_review_allows_global_upstream_report_for_subject_specific_report():
    package = {
        "reports": [
            {
                "report_id": "r-child",
                "department_id": "research_pack",
                "subject": "7203.T",
                "status": "available",
                "upstream_report_ids": ["r-parent"],
                "input_dataset_ids": [],
                "body": {},
            },
            {
                "report_id": "r-parent",
                "department_id": "macro",
                "subject": None,
                "status": "available",
                "upstream_report_ids": [],
                "input_dataset_ids": [],
                "body": {},
            },
        ],
        "datasets": [],
    }
    result = review_research_package(package)
    assert not any(
        item["type"] == "upstream_report_subject_mismatch"
        for item in result["issues"]
    )



def test_review_exposes_each_report_when_same_department_has_multiple_versions():
    reports = [
        {
            "report_id": "market-old",
            "department_id": "market",
            "subject": "7203.T",
            "period_start": "2026-01-01",
            "period_end": "2026-03-31",
            "generated_at": "2026-04-01T00:00:00Z",
            "status": "available",
            "body": {},
        },
        {
            "report_id": "market-new",
            "department_id": "market",
            "subject": "7203.T",
            "period_start": "2026-04-01",
            "period_end": "2026-06-30",
            "generated_at": "2026-07-01T00:00:00Z",
            "status": "partial",
            "body": {},
        },
    ]
    result = review_research_package({"reports": reports, "datasets": []})
    issue = next(
        item for item in result["issues"]
        if item["type"] == "multiple_reports_same_department"
    )
    details = issue["details"][0]
    assert details["department_id"] == "market"
    assert [item["report_id"] for item in details["reports"]] == [
        "market-old", "market-new"
    ]
    assert details["reports"][0]["period_end"] == "2026-03-31"
    assert details["reports"][1]["generated_at"] == "2026-07-01T00:00:00Z"
    assert details["reports"][1]["status"] == "partial"
    assert "自動選択せず" in issue["message"]



def test_review_flags_duplicate_report_and_dataset_references():
    report = {
        "report_id": "r1",
        "department_id": "market",
        "subject": "7203.T",
        "status": "available",
        "upstream_report_ids": ["r0", "r0"],
        "input_dataset_ids": ["d1", "d1"],
        "body": {},
    }
    result = review_research_package({"reports": [report], "datasets": []})
    duplicates = {
        item["type"]: item
        for item in result["unverified_items"]
        if item["type"] in {
            "duplicate_upstream_report_reference",
            "duplicate_input_dataset_reference",
        }
    }
    assert duplicates["duplicate_upstream_report_reference"]["report_ids"] == ["r0"]
    assert duplicates["duplicate_input_dataset_reference"]["dataset_ids"] == ["d1"]



def test_review_flags_missing_dataset_and_report_references():
    report = {
        "report_id": "r1",
        "department_id": "market",
        "status": "available",
        "input_dataset_ids": ["missing-dataset"],
        "upstream_report_ids": ["missing-report"],
        "body": {},
    }
    result = review_research_package({
        "reports": [report],
        "datasets": [],
        "missing_dataset_ids": ["missing-dataset"],
        "missing_report_ids": ["missing-report"],
    })
    missing = {
        (item["type"], item["id"])
        for item in result["unverified_items"]
        if item["type"] in {"missing_dataset_reference", "missing_report_reference"}
    }
    assert missing == {
        ("missing_dataset_reference", "missing-dataset"),
        ("missing_report_reference", "missing-report"),
    }


def test_review_flags_different_report_periods_for_same_subject():
    reports = [
        {
            "report_id": "market-q1", "department_id": "market",
            "subject": "7203.T", "period_start": "2026-01-01",
            "period_end": "2026-03-31", "status": "available", "body": {},
        },
        {
            "report_id": "flows-q2", "department_id": "flows",
            "subject": "7203.T", "period_start": "2026-04-01",
            "period_end": "2026-06-30", "status": "available", "body": {},
        },
        {
            "report_id": "macro-global", "department_id": "macro",
            "subject": None, "period_start": "2026-04-01",
            "period_end": "2026-06-30", "status": "available", "body": {},
        },
    ]
    result = review_research_package({"reports": reports, "datasets": []})
    issue = next(
        item for item in result["issues"]
        if item["type"] == "inconsistent_report_periods"
    )
    details = issue["details"][0]
    assert details["subject"] == "7203.T"
    assert {item["report_id"] for item in details["reports"]} == {
        "market-q1", "flows-q2"
    }
    assert "単純比較しない" in issue["message"]


def test_review_flags_invalid_report_period_order():
    report = {
        "report_id": "bad-period", "department_id": "market",
        "subject": "7203.T", "period_start": "2026-07-01",
        "period_end": "2026-06-30", "status": "available", "body": {},
    }
    result = review_research_package({"reports": [report], "datasets": []})
    item = next(
        item for item in result["unverified_items"]
        if item["type"] == "invalid_report_period"
    )
    assert item["report_id"] == "bad-period"



def test_research_pack_normalizes_department_dataset_aliases():
    now = datetime(2027, 1, 1, tzinfo=timezone.utc)
    cases = [
        ("market_ohlcv", 3),
        ("indices", 3),
        ("investor_flows", 10),
        ("fundamentals", 120),
    ]
    for dataset_type, expected_days in cases:
        result = dataset_freshness({
            "dataset_type": dataset_type,
            "data_as_of": "2026-12-31T00:00:00Z",
            "status": "available",
        }, now=now)
        assert result["threshold_days"] == expected_days
        assert result["state"] == "fresh"


def test_research_pack_applies_market_integrity_checks_to_market_aliases():
    dataset = {
        "dataset_id": "market-alias",
        "dataset_type": "market_ohlcv",
        "quality": "medium",
        "status": "partial",
        "payload": {"records": [
            {"date": "2026-01-05", "open": 100, "high": 105, "low": 98, "close": 103},
            {"date": "2026-01-05", "open": 100, "high": 106, "low": 98, "close": 104},
        ]},
    }
    result = review_research_package({"reports": [], "datasets": [dataset]})
    assert result["dataset_integrity_issues"]
    assert result["dataset_integrity_issues"][0]["dataset_id"] == "market-alias"


def test_research_pack_groups_aliases_as_same_dataset_type_for_period_comparison():
    datasets = [
        {"dataset_id": "m1", "dataset_type": "market", "quality": "high", "status": "available",
         "payload": {"records": [{"date": "2026-01-01"}, {"date": "2026-01-31"}]}},
        {"dataset_id": "m2", "dataset_type": "market_ohlcv", "quality": "high", "status": "available",
         "payload": {"records": [{"date": "2026-02-01"}, {"date": "2026-02-28"}]}},
    ]
    reports = [
        {"report_id": "r1", "department_id": "market", "status": "available",
         "input_dataset_ids": ["m1"], "body": {}},
        {"report_id": "r2", "department_id": "technical", "status": "available",
         "input_dataset_ids": ["m2"], "body": {}},
    ]
    result = review_research_package({"reports": reports, "datasets": datasets})
    issue = next(x for x in result["issues"] if x["type"] == "inconsistent_data_periods")
    assert issue["details"][0]["dataset_type"] == "market"


def test_review_marks_intentionally_omitted_lineage_as_unverified():
    package = {
        "include_lineage": False,
        "reports": [{
            "report_id": "r1", "department_id": "market", "status": "available",
            "input_dataset_ids": ["d1"], "upstream_report_ids": ["r0"], "body": {},
        }],
        "datasets": [],
    }
    result = review_research_package(package)
    item = next(
        item for item in result["unverified_items"]
        if item["type"] == "lineage_intentionally_omitted"
    )
    assert item["dataset_reference_count"] == 1
    assert item["report_reference_count"] == 1



def test_market_integrity_does_not_treat_different_symbols_same_date_as_duplicates():
    dataset = {
        "dataset_id": "global-market",
        "dataset_type": "market",
        "quality": "high",
        "status": "available",
        "payload": {"records": [
            {"symbol": "7203.T", "date": "2026-01-05", "open": 100, "high": 105, "low": 98, "close": 103},
            {"symbol": "6758.T", "date": "2026-01-05", "open": 200, "high": 205, "low": 198, "close": 203},
        ]},
    }
    result = review_research_package({"reports": [], "datasets": [dataset]})
    assert result["dataset_integrity_issues"] == []


def test_market_integrity_still_flags_duplicate_dates_for_same_symbol():
    dataset = {
        "dataset_id": "global-market",
        "dataset_type": "market",
        "quality": "high",
        "status": "available",
        "payload": {"records": [
            {"symbol": "7203.T", "date": "2026-01-05", "open": 100, "high": 105, "low": 98, "close": 103},
            {"symbol": "7203.T", "date": "2026-01-05", "open": 101, "high": 106, "low": 99, "close": 104},
            {"symbol": "6758.T", "date": "2026-01-05", "open": 200, "high": 205, "low": 198, "close": 203},
        ]},
    }
    result = review_research_package({"reports": [], "datasets": [dataset]})
    issue = next(x for x in result["dataset_integrity_issues"] if x["type"] == "duplicate_observation_dates")
    assert issue["observations"] == [{"symbol": "7203.T", "date": "2026-01-05", "count": 2}]

def test_research_pack_compares_observation_vintages_across_all_dataset_aliases():
    datasets = [
        {"dataset_id": "m1", "dataset_type": "market", "subject": "7203.T",
         "data_as_of": "2026-12-30T00:00:00Z"},
        {"dataset_id": "m2", "dataset_type": "market_ohlcv", "subject": "7203.T",
         "data_as_of": "2026-12-31T00:00:00Z"},
        {"dataset_id": "f1", "dataset_type": "fundamental", "subject": "7203.T",
         "data_as_of": "2026-09-30T00:00:00Z"},
        {"dataset_id": "f2", "dataset_type": "fundamentals", "subject": "7203.T",
         "data_as_of": "2026-12-31T00:00:00Z"},
    ]
    result = review_research_package({"reports": [], "datasets": datasets})
    mismatches = {
        item["dataset_type"]: item["vintages"]
        for item in result["inconsistent_observation_dates"]
    }
    assert set(mismatches) == {"market", "fundamental"}
    assert len(mismatches["market"]) == 2
    assert len(mismatches["fundamental"]) == 2



def test_review_preserves_method_confidence_and_input_reliability_separately():
    package = {
        "reports": [{
            "report_id": "market-1",
            "department_id": "market",
            "subject": "7203.T",
            "status": "available",
            "body": {
                "analysis": {
                    "confidence": 0.55,
                    "metrics": {
                        "method_confidence": 0.55,
                        "input_data_reliability": 0.6,
                        "input_data_reliability_aggregation": "minimum",
                        "input_data_reliability_by_dataset": {
                            "market": {"input_data_reliability": 0.6}
                        },
                    },
                }
            },
        }],
        "datasets": [],
    }

    result = review_research_package(package)

    assert result["department_confidence"] == [{
        "report_id": "market-1",
        "department_id": "market",
        "subject": "7203.T",
        "method_confidence": 0.55,
        "input_data_reliability": 0.6,
        "input_data_reliability_aggregation": "minimum",
        "input_data_reliability_by_dataset": {
            "market": {"input_data_reliability": 0.6}
        },
    }]


def test_review_flags_missing_upstream_report_and_input_dataset_references():
    package = {
        "reports": [{
            "report_id": "r1",
            "department_id": "integrated_decision",
            "subject": "7203.T",
            "status": "available",
            "upstream_report_ids": ["missing-report"],
            "input_dataset_ids": ["missing-dataset"],
            "body": {},
        }],
        "datasets": [],
    }

    result = review_research_package(package)

    issue = next(
        item for item in result["issues"]
        if item["type"] == "missing_lineage_references"
    )
    assert {item["type"] for item in issue["details"]} == {
        "missing_upstream_report", "missing_input_dataset"
    }
    assert len([
        item for item in result["unverified_items"]
        if item["type"] in {"missing_upstream_report", "missing_input_dataset"}
    ]) == 2


def test_review_does_not_call_intentionally_omitted_lineage_broken():
    package = {
        "include_lineage": False,
        "reports": [{
            "report_id": "r1",
            "department_id": "market",
            "status": "available",
            "upstream_report_ids": ["not-collected"],
            "input_dataset_ids": ["not-collected-either"],
            "body": {},
        }],
        "datasets": [],
    }

    result = review_research_package(package)

    assert any(
        item["type"] == "lineage_intentionally_omitted"
        for item in result["unverified_items"]
    )
    assert not any(
        item["type"] == "missing_lineage_references"
        for item in result["issues"]
    )


def test_review_flags_missing_explicitly_requested_package_ids():
    result = review_research_package({
        "include_lineage": True,
        "reports": [],
        "datasets": [],
        "missing_report_ids": ["requested-report"],
        "missing_dataset_ids": ["requested-dataset"],
    })

    issue = next(
        item for item in result["issues"]
        if item["type"] == "missing_lineage_references"
    )
    assert {item["type"] for item in issue["details"]} == {
        "missing_upstream_report", "missing_input_dataset"
    }
    assert len(issue["details"]) == 2


def test_review_still_flags_missing_explicit_ids_when_lineage_is_disabled():
    result = review_research_package({
        "include_lineage": False,
        "reports": [],
        "datasets": [],
        "missing_report_ids": ["selected-report-not-found"],
        "missing_dataset_ids": ["selected-dataset-not-found"],
    })

    issue = next(
        item for item in result["issues"]
        if item["type"] == "missing_lineage_references"
    )
    assert len(issue["details"]) == 2
