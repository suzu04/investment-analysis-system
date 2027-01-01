import pytest
from investment_system.common.schemas import AnalysisRequest, DatasetSnapshot, DataQuality, DataStatus, Signal
from investment_system.departments.sector_analysis import SectorAnalysis
from investment_system.departments.runner import run_department_analysis, supported_analysis_departments
from types import SimpleNamespace
from datetime import datetime, timezone


def snap(dataset, records, currency=None, unit=None):
    return DatasetSnapshot(dataset=dataset, symbol="JP_SECTORS", records=records,
        source="manual", quality=DataQuality.high, status=DataStatus.available,
        currency=currency, unit=unit)


def test_sector_analysis_compares_momentum_and_constituent_breadth():
    request = AnalysisRequest(symbol="JP_SECTORS", datasets={
        "sector_membership": snap("sector_membership", [
            {"symbol": "AAA", "sector": "Technology"},
            {"symbol": "BBB", "sector": "Technology"},
            {"symbol": "CCC", "sector": "Banks"},
        ]),
        "market": snap("market", [
            *[{"symbol": "AAA", "date": f"2026-01-{i:02d}", "close": 100 + i} for i in range(1, 23)],
            *[{"symbol": "BBB", "date": f"2026-01-{i:02d}", "close": 100 - i * .2} for i in range(1, 23)],
            *[{"symbol": "CCC", "date": f"2026-01-{i:02d}", "close": 100 + i * .1} for i in range(1, 23)],
        ]),
    })
    result = SectorAnalysis().analyze(request)
    assert result.signal == Signal.neutral
    sectors = result.metrics["sectors"]
    assert sectors["Technology"]["constituent_count"] == 2
    assert sectors["Technology"]["momentum_20_median"] > sectors["Banks"]["momentum_20_median"]
    assert sectors["Technology"]["momentum_20_positive_ratio"] == 0.5
    assert result.metrics["relative_strength_ranking"][0]["sector"] == "Technology"


def test_sector_analysis_keeps_same_sector_names_separate_by_region():
    request = AnalysisRequest(symbol="GLOBAL_SECTORS", datasets={
        "sector_membership": snap("sector_membership", [
            {"symbol": "JPA", "sector": "Technology", "region": "JP"},
            {"symbol": "USA", "sector": "Technology", "region": "US"},
        ]),
        "market": snap("market", [
            *[{"symbol": "JPA", "date": f"2026-01-{i:02d}", "close": 100 + i} for i in range(1, 23)],
            *[{"symbol": "USA", "date": f"2026-01-{i:02d}", "close": 100 - i} for i in range(1, 23)],
        ]),
    })

    result = SectorAnalysis().analyze(request)
    sectors = result.metrics["sectors"]
    assert set(sectors) == {"JP / Technology", "US / Technology"}
    assert sectors["JP / Technology"]["constituent_count"] == 1
    assert sectors["US / Technology"]["constituent_count"] == 1
    assert sectors["JP / Technology"]["momentum_20_median"] > 0
    assert sectors["US / Technology"]["momentum_20_median"] < 0


def test_sector_market_medians_require_same_final_observation_date():
    request = AnalysisRequest(symbol="JP_SECTORS", datasets={
        "sector_membership": snap("sector_membership", [
            {"symbol": "AAA", "sector": "Industrials"},
            {"symbol": "BBB", "sector": "Industrials"},
        ]),
        "market": snap("market", [
            *[{"symbol": "AAA", "date": f"2026-01-{i:02d}", "close": 100 + i} for i in range(1, 23)],
            *[{"symbol": "BBB", "date": f"2026-01-{i:02d}", "close": 100 - i}
              for i in range(1, 22)],
        ]),
    })

    result = SectorAnalysis().analyze(request)
    sector = result.metrics["sectors"]["Industrials"]
    assert sector["market_period_aligned"] is False
    assert sector["market_as_of_dates"] == ["2026-01-21", "2026-01-22"]
    assert sector["momentum_20_median"] is None
    assert sector["daily_return_median"] is None
    assert any("最終観測日が揃わない" in risk for risk in result.risks)


def test_sector_analysis_aggregates_flow_fundamental_and_earnings_by_symbol():
    request = AnalysisRequest(symbol="JP_SECTORS", datasets={
        "sector_membership": snap("sector_membership", [
            {"symbol": "AAA", "sector": "Industrials"},
            {"symbol": "BBB", "sector": "Industrials"},
        ]),
        "fundamental": snap("fundamental", [
            {"symbol": "AAA", "date": "2026-09-30", "revenue_growth": .1, "roe": .12, "pe": 15},
            {"symbol": "BBB", "date": "2026-09-30", "revenue_growth": .2, "roe": .16, "pe": 20},
        ]),
        "flows": snap("flows", [
            {"symbol": "AAA", "date": "2026-12-20", "net_flow": 100},
            {"symbol": "BBB", "date": "2026-12-20", "net_flow": -20},
        ]),
        "earnings": snap("earnings", [
            {"symbol": "AAA", "date": "2026-12-20", "surprise_pct": .05},
            {"symbol": "BBB", "date": "2026-12-20", "surprise_pct": .15},
        ]),
    })
    result = SectorAnalysis().analyze(request)
    sector = result.metrics["sectors"]["Industrials"]
    assert sector["revenue_growth_median"] == pytest.approx(.15)
    assert sector["flow_medians"]["net_flow_median"] == 40
    assert sector["flow_period_aligned"] is True
    assert sector["earnings_surprise_pct_median"] == .1



def test_sector_flow_aggregation_is_suppressed_when_latest_dates_differ():
    request = AnalysisRequest(symbol="JP_SECTORS", datasets={
        "sector_membership": snap("sector_membership", [
            {"symbol": "AAA", "sector": "Industrials"},
            {"symbol": "BBB", "sector": "Industrials"},
        ]),
        "flows": snap("flows", [
            {"symbol": "AAA", "date": "2026-12-20", "net_flow": 100},
            {"symbol": "BBB", "date": "2026-12-19", "net_flow": -20},
        ]),
    })
    sector = SectorAnalysis().analyze(request).metrics["sectors"]["Industrials"]
    assert sector["flow_period_aligned"] is False
    assert sector["flow_medians"] == {}
    assert sector["flow_as_of_dates"] == ["2026-12-19", "2026-12-20"]


def test_sector_analysis_excludes_conflicting_latest_records_per_symbol():
    request = AnalysisRequest(symbol="JP_SECTORS", datasets={
        "sector_membership": snap("sector_membership", [
            {"symbol": "AAA", "sector": "Industrials"},
            {"symbol": "BBB", "sector": "Industrials"},
        ]),
        "fundamental": snap("fundamental", [
            {"symbol": "AAA", "date": "2026-09-30", "revenue_growth": 0.1},
            {"symbol": "AAA", "date": "2026-09-30", "revenue_growth": 0.3},
            {"symbol": "BBB", "date": "2026-09-30", "revenue_growth": 0.2},
        ]),
        "flows": snap("flows", [
            {"symbol": "AAA", "date": "2026-12-20", "participant": "foreign", "net_flow": 100},
            {"symbol": "AAA", "date": "2026-12-20", "participant": "domestic", "net_flow": -50},
            {"symbol": "BBB", "date": "2026-12-20", "net_flow": 20},
        ]),
        "earnings": snap("earnings", [
            {"symbol": "AAA", "date": "2026-12-20", "period": "Q2", "surprise_pct": 0.1},
            {"symbol": "AAA", "date": "2026-12-20", "period": "Q3", "surprise_pct": 0.2},
            {"symbol": "BBB", "date": "2026-12-20", "surprise_pct": 0.3},
        ]),
    })
    result = SectorAnalysis().analyze(request)
    sector = result.metrics["sectors"]["Industrials"]
    assert sector["revenue_growth_median"] == pytest.approx(0.2)
    assert sector["flow_medians"]["net_flow_median"] == 20
    assert sector["earnings_surprise_pct_median"] == pytest.approx(0.3)
    assert result.metrics["ambiguous_latest_record_symbols"] == {
        "fundamental": ["AAA"], "flows": ["AAA"], "earnings": ["AAA"],
    }
    assert any("同一最新日付" in risk for risk in result.risks)


def test_sector_analysis_deduplicates_identical_latest_records():
    request = AnalysisRequest(symbol="JP_SECTORS", datasets={
        "sector_membership": snap("sector_membership", [
            {"symbol": "AAA", "sector": "Industrials"},
        ]),
        "fundamental": snap("fundamental", [
            {"symbol": "AAA", "date": "2026-09-30", "revenue_growth": 0.1},
            {"symbol": "AAA", "date": "2026-09-30", "revenue_growth": 0.1},
        ]),
    })
    result = SectorAnalysis().analyze(request)
    sector = result.metrics["sectors"]["Industrials"]
    assert sector["revenue_growth_median"] == pytest.approx(0.1)
    assert result.metrics["ambiguous_latest_record_symbols"]["fundamental"] == []


def test_sector_financial_and_earnings_medians_require_aligned_periods():
    request = AnalysisRequest(symbol="JP_SECTORS", datasets={
        "sector_membership": snap("sector_membership", [
            {"symbol": "AAA", "sector": "Industrials"},
            {"symbol": "BBB", "sector": "Industrials"},
        ]),
        "fundamental": snap("fundamental", [
            {"symbol": "AAA", "period_end": "2026-06-30", "revenue_growth": 0.1},
            {"symbol": "BBB", "period_end": "2026-09-30", "revenue_growth": 0.3},
        ]),
        "earnings": snap("earnings", [
            {"symbol": "AAA", "period": "2026-Q2", "surprise_pct": 0.1},
            {"symbol": "BBB", "period": "2026-Q3", "surprise_pct": 0.3},
        ]),
    })
    sector = SectorAnalysis().analyze(request).metrics["sectors"]["Industrials"]
    assert sector["fundamental_period_aligned"] is False
    assert sector["revenue_growth_median"] is None
    assert sector["earnings_period_aligned"] is False
    assert sector["earnings_surprise_pct_median"] is None


def test_sector_runner_registered_and_missing_data_is_explicit():
    assert "sector" in supported_analysis_departments()
    stored = SimpleNamespace(
        dataset_type="sector_membership", subject="JP_SECTORS", provider="manual",
        payload={"records": [{"symbol": "AAA", "sector": "Tech"}]},
        fetched_at=datetime.now(timezone.utc), data_as_of=None,
        quality="high", status="available", unit=None, warnings=[],
    )
    result, request = run_department_analysis("sector", "JP_SECTORS", [stored])
    assert result.department == "sector"
    assert result.signal == Signal.neutral
    assert result.metrics["sector_count"] == 1
    assert "market" in result.risks[0]


def test_sector_without_membership_is_unavailable():
    result = SectorAnalysis().analyze(AnalysisRequest(symbol="JP_SECTORS", datasets={}))
    assert result.signal == Signal.unavailable



def test_sector_membership_deduplicates_identical_rows():
    request = AnalysisRequest(symbol="JP_SECTORS", datasets={
        "sector_membership": snap("sector_membership", [
            {"symbol": "AAA", "sector": "Industrials", "region": "JP"},
            {"symbol": "AAA", "sector": "Industrials", "region": "JP"},
        ]),
    })
    result = SectorAnalysis().analyze(request)
    assert result.metrics["constituent_count"] == 1
    assert result.metrics["ambiguous_membership_symbols"] == []


def test_sector_membership_excludes_conflicting_latest_rows():
    request = AnalysisRequest(symbol="JP_SECTORS", datasets={
        "sector_membership": snap("sector_membership", [
            {"symbol": "AAA", "sector": "Industrials", "region": "JP", "effective_date": "2026-01-01"},
            {"symbol": "AAA", "sector": "Technology", "region": "JP", "effective_date": "2026-01-01"},
            {"symbol": "BBB", "sector": "Industrials", "region": "JP", "effective_date": "2026-01-01"},
            {"symbol": "BBB", "sector": "Technology", "region": "JP", "effective_date": "2025-01-01"},
        ]),
    })
    result = SectorAnalysis().analyze(request)
    assert result.metrics["constituent_count"] == 1
    assert result.metrics["ambiguous_membership_symbols"] == ["AAA"]
    assert result.metrics["sectors"]["JP / Industrials"]["symbols"] == ["BBB"]
    assert any("所属データ" in risk for risk in result.risks)



def test_sector_fundamental_latest_record_uses_same_observation_date_priority_as_company():
    request = AnalysisRequest(symbol="JP_SECTORS", datasets={
        "sector_membership": snap("sector_membership", [
            {"symbol": "AAA", "sector": "Industrials"},
            {"symbol": "BBB", "sector": "Industrials"},
        ]),
        "fundamental": snap("fundamental", [
            {
                "symbol": "AAA", "as_of": "2026-12-01", "period_end": "2026-09-30",
                "revenue_growth": 0.1,
            },
            {
                "symbol": "AAA", "as_of": "2026-11-01", "period_end": "2026-12-31",
                "revenue_growth": 0.9,
            },
            {
                "symbol": "BBB", "as_of": "2026-11-30", "period_end": "2026-09-30",
                "revenue_growth": 0.2,
            },
        ]),
    })
    sector = SectorAnalysis().analyze(request).metrics["sectors"]["Industrials"]
    assert sector["fundamental_period_aligned"] is True
    assert sector["fundamental_periods"] == ["2026-09-30"]
    assert sector["revenue_growth_median"] == pytest.approx(0.15)



def test_sector_financial_medians_require_matching_accounting_scope():
    request = AnalysisRequest(symbol="JP_SECTORS", datasets={
        "sector_membership": snap("sector_membership", [
            {"symbol": "AAA", "sector": "Industrials"},
            {"symbol": "BBB", "sector": "Industrials"},
        ]),
        "fundamental": snap("fundamental", [
            {"symbol": "AAA", "date": "2026-09-30", "period_end": "2026-06-30",
             "accounting_scope": "consolidated", "revenue_growth": 0.1},
            {"symbol": "BBB", "date": "2026-09-30", "period_end": "2026-06-30",
             "accounting_scope": "standalone", "revenue_growth": 0.3},
        ]),
    })
    result = SectorAnalysis().analyze(request)
    sector = result.metrics["sectors"]["Industrials"]
    assert sector["fundamental_period_aligned"] is True
    assert sector["fundamental_scope_aligned"] is False
    assert sector["revenue_growth_median"] is None
    assert any("連結/単体" in risk for risk in result.risks)


def test_sector_financial_medians_require_matching_metric_units():
    request = AnalysisRequest(symbol="JP_SECTORS", datasets={
        "sector_membership": snap("sector_membership", [
            {"symbol": "AAA", "sector": "Industrials"},
            {"symbol": "BBB", "sector": "Industrials"},
        ]),
        "fundamental": snap("fundamental", [
            {"symbol": "AAA", "date": "2026-09-30", "period_end": "2026-06-30",
             "revenue_growth": 0.1, "revenue_growth_unit": "decimal_ratio"},
            {"symbol": "BBB", "date": "2026-09-30", "period_end": "2026-06-30",
             "revenue_growth": 12, "revenue_growth_unit": "percent"},
        ]),
    })
    result = SectorAnalysis().analyze(request)
    sector = result.metrics["sectors"]["Industrials"]
    assert sector["fundamental_scope_aligned"] is True
    assert sector["fundamental_metric_unit_alignment"]["revenue_growth"]["aligned"] is False
    assert sector["revenue_growth_median"] is None
    assert any("単位が混在" in risk for risk in result.risks)



def test_sector_rejects_consistently_tagged_but_unsupported_percent_units():
    request = AnalysisRequest(symbol="JP_SECTORS", datasets={
        "sector_membership": snap("sector_membership", [
            {"symbol": "AAA", "sector": "Industrials"},
            {"symbol": "BBB", "sector": "Industrials"},
        ]),
        "fundamental": snap("fundamental", [
            {"symbol": "AAA", "date": "2026-09-30", "period_end": "2026-06-30",
             "revenue_growth": 12, "revenue_growth_unit": "percent"},
            {"symbol": "BBB", "date": "2026-09-30", "period_end": "2026-06-30",
             "revenue_growth": 15, "revenue_growth_unit": "percent"},
        ]),
    })
    result = SectorAnalysis().analyze(request)
    sector = result.metrics["sectors"]["Industrials"]
    assert sector["fundamental_metric_unit_alignment"]["revenue_growth"]["aligned"] is False
    assert sector["revenue_growth_median"] is None



def test_sector_latest_records_normalize_timestamps_and_reject_same_calendar_day_conflicts():
    request = AnalysisRequest(symbol="JP_SECTORS", datasets={
        "sector_membership": snap("sector_membership", [
            {"symbol": "AAA", "sector": "Industrials"},
            {"symbol": "BBB", "sector": "Industrials"},
        ]),
        "fundamental": snap("fundamental", [
            {"symbol": "AAA", "date": "2026-12-31T09:00:00Z", "roe": 0.1},
            {"symbol": "AAA", "date": "2026-12-31T18:00:00+09:00", "roe": 0.3},
            {"symbol": "BBB", "date": "2026-12-31T09:00:00Z", "roe": 0.2},
        ]),
    })
    result = SectorAnalysis().analyze(request)
    sector = result.metrics["sectors"]["Industrials"]
    assert sector["fundamental_coverage_count"] == 1
    assert sector["roe_median"] == pytest.approx(0.2)
    assert result.metrics["ambiguous_latest_record_symbols"]["fundamental"] == ["AAA"]


def test_sector_latest_records_reject_mixed_dated_and_undated_rows():
    request = AnalysisRequest(symbol="JP_SECTORS", datasets={
        "sector_membership": snap("sector_membership", [
            {"symbol": "AAA", "sector": "Industrials"},
            {"symbol": "BBB", "sector": "Industrials"},
        ]),
        "fundamental": snap("fundamental", [
            {"symbol": "AAA", "date": "2026-12-31", "roe": 0.1},
            {"symbol": "AAA", "roe": 0.3},
            {"symbol": "BBB", "date": "2026-12-31", "roe": 0.2},
        ]),
    })
    result = SectorAnalysis().analyze(request)
    assert result.metrics["ambiguous_latest_record_symbols"]["fundamental"] == ["AAA"]
    assert result.metrics["sectors"]["Industrials"]["fundamental_coverage_count"] == 1


def test_sector_membership_rejects_mixed_dated_and_undated_rows():
    request = AnalysisRequest(symbol="JP_SECTORS", datasets={
        "sector_membership": snap("sector_membership", [
            {"symbol": "AAA", "sector": "Industrials", "effective_date": "2026-12-31"},
            {"symbol": "AAA", "sector": "Technology"},
            {"symbol": "BBB", "sector": "Industrials", "effective_date": "2026-12-31"},
        ]),
    })
    result = SectorAnalysis().analyze(request)
    assert result.metrics["ambiguous_membership_symbols"] == ["AAA"]
    assert result.metrics["constituent_count"] == 1


def test_sector_flow_amount_medians_require_matching_currency_and_unit():
    request = AnalysisRequest(symbol="JP_SECTORS", datasets={
        "sector_membership": snap("sector_membership", [
            {"symbol": "AAA", "sector": "Industrials"},
            {"symbol": "BBB", "sector": "Industrials"},
        ]),
        "flows": snap("flows", [
            {"symbol": "AAA", "date": "2026-12-20", "net_flow": 100,
             "currency": "JPY", "net_flow_unit": "million"},
            {"symbol": "BBB", "date": "2026-12-20", "net_flow": -20,
             "currency": "USD", "net_flow_unit": "million"},
        ]),
    })
    result = SectorAnalysis().analyze(request)
    sector = result.metrics["sectors"]["Industrials"]
    assert sector["flow_period_aligned"] is True
    assert sector["flow_medians"] == {}
    assert sector["flow_metric_alignment"]["net_flow"]["aligned"] is False
    assert any("通貨または単位が混在" in risk for risk in result.risks)


def test_sector_flow_dates_normalize_timestamps_before_alignment():
    request = AnalysisRequest(symbol="JP_SECTORS", datasets={
        "sector_membership": snap("sector_membership", [
            {"symbol": "AAA", "sector": "Industrials"},
            {"symbol": "BBB", "sector": "Industrials"},
        ]),
        "flows": snap("flows", [
            {"symbol": "AAA", "date": "2026-12-20T09:00:00Z", "net_flow": 100},
            {"symbol": "BBB", "date": "2026-12-20T18:00:00+09:00", "net_flow": -20},
        ]),
    })
    sector = SectorAnalysis().analyze(request).metrics["sectors"]["Industrials"]
    assert sector["flow_period_aligned"] is True
    assert sector["flow_as_of_dates"] == ["2026-12-20"]
    assert sector["flow_medians"]["net_flow_median"] == 40


def test_sector_flow_amount_medians_reject_missing_currency_mixed_with_explicit():
    request = AnalysisRequest(symbol="JP_SECTORS", datasets={
        "sector_membership": snap("sector_membership", [
            {"symbol": "AAA", "sector": "Industrials"},
            {"symbol": "BBB", "sector": "Industrials"},
        ]),
        "flows": snap("flows", [
            {"symbol": "AAA", "date": "2026-12-20", "net_flow": 100, "currency": "JPY"},
            {"symbol": "BBB", "date": "2026-12-20", "net_flow": -20},
        ]),
    })
    sector = SectorAnalysis().analyze(request).metrics["sectors"]["Industrials"]
    assert sector["flow_medians"] == {}
    assert sector["flow_metric_alignment"]["net_flow"]["aligned"] is False


def test_sector_flow_uses_dataset_currency_and_unit_as_row_defaults():
    request = AnalysisRequest(symbol="JP_SECTORS", datasets={
        "sector_membership": snap("sector_membership", [
            {"symbol": "AAA", "sector": "Industrials"},
            {"symbol": "BBB", "sector": "Industrials"},
        ]),
        "flows": snap("flows", [
            {"symbol": "AAA", "date": "2026-12-20", "net_flow": 100},
            {"symbol": "BBB", "date": "2026-12-20", "net_flow": -20, "currency": "JPY"},
        ], currency="JPY", unit="million"),
    })
    sector = SectorAnalysis().analyze(request).metrics["sectors"]["Industrials"]
    assert sector["flow_medians"]["net_flow_median"] == 40
    assert sector["flow_metric_alignment"]["net_flow"]["aligned"] is True
    assert sector["flow_metric_alignment"]["net_flow"]["currencies"] == ["JPY"]
    assert sector["flow_metric_alignment"]["net_flow"]["units"] == ["million"]
