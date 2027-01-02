from datetime import datetime, timezone
from types import SimpleNamespace
import pytest

from investment_system.common.schemas import AnalysisRequest, DatasetSnapshot, DataQuality, DataStatus, Signal
from investment_system.departments.market_structure import MarketStructureAnalysis
from investment_system.departments.runner import run_department_analysis, supported_analysis_departments


def _snapshot(dataset, records):
    return DatasetSnapshot(dataset=dataset, symbol="^N225", records=records,
                           source="manual_feed", quality=DataQuality.high,
                           status=DataStatus.available)


def test_futures_basis_uses_comparable_market_close():
    request = AnalysisRequest(symbol="^N225", datasets={
        "market": _snapshot("market", [{"date": "2026-12-30", "close": 40000}]),
        "futures": _snapshot("futures", [{"contract": "NK225-202703", "date": "2026-12-30",
            "expiry": "2027-03-12", "close": 40100, "open_interest": 12000, "volume": 5000}]),
    })
    result = MarketStructureAnalysis().analyze(request)
    contract = result.metrics["futures_contracts"][0]
    assert result.signal == Signal.neutral
    assert contract["basis"] == 100
    assert contract["basis_pct"] == pytest.approx(0.0025)


def test_options_put_call_ratios_iv_and_matched_delta_skew():
    request = AnalysisRequest(symbol="^N225", datasets={
        "options_surface": _snapshot("options_surface", [
            {"expiry": "2027-02-12", "call_put": "call", "iv": 0.20,
             "open_interest": 100, "volume": 20, "delta": 0.5},
            {"expiry": "2027-02-12", "call_put": "put", "iv": 0.25,
             "open_interest": 150, "volume": 30, "delta": -0.5},
        ])
    })
    result = MarketStructureAnalysis().analyze(request)
    assert result.metrics["options_totals_by_expiry"]["2027-02-12"]["open_interest"]["put_call_ratio"] == 1.5
    assert result.metrics["options_totals_by_expiry"]["2027-02-12"]["volume"]["put_call_ratio"] == 1.5
    assert result.metrics["options_iv_by_expiry"]["2027-02-12"]["mean"] == pytest.approx(0.225)
    assert result.metrics["options_delta_skew"][0]["put_iv_minus_call_iv"] == pytest.approx(0.05)


def test_positioning_keeps_provider_participant_labels_and_compares_periods():
    request = AnalysisRequest(symbol="^N225", datasets={
        "positioning": _snapshot("positioning", [
            {"date": "2026-12-01", "participant": "Leveraged Funds", "long": 120, "short": 80},
            {"date": "2026-12-08", "participant": "Leveraged Funds", "long": 150, "short": 90},
        ])
    })
    result = MarketStructureAnalysis().analyze(request)
    item = result.metrics["positioning_by_participant"]["Leveraged Funds | unspecified | unspecified"]
    assert item["latest_net_position"] == 60
    assert item["change_net"] == 20


def test_runner_registers_department_and_marks_missing_input_categories():
    assert "market_structure" in supported_analysis_departments()
    row = {"expiry": "2027-03-12", "close": 40100}
    stored = SimpleNamespace(
        dataset_type="futures", subject="^N225", provider="manual_feed",
        payload={"records": [row]}, fetched_at=datetime.now(timezone.utc),
        data_as_of=None, quality="high", status="available", unit=None, warnings=[],
    )
    result, request = run_department_analysis("market_structure", "^N225", [stored])
    assert result.department == "market_structure"
    assert result.signal == Signal.neutral
    assert "options_surface" not in request.datasets
    assert any("未登録データ種別" in warning for warning in result.risks)


def test_market_structure_includes_jpx_market_wide_flow_as_separate_context():
    request = AnalysisRequest(symbol="7203.T", datasets={
        "futures": DatasetSnapshot(
            dataset="futures", symbol="7203.T",
            records=[{"date": "2026-12-25", "contract": "7203-202703",
                      "expiry": "2027-03-12", "close": 3000, "open_interest": 100}],
            source="test", quality=DataQuality.high, status=DataStatus.available,
        ),
        "flows": DatasetSnapshot(
            dataset="flows", symbol=None,
            records=[
                {"date": "2026-12-25", "market_segment": "TSE_PRIME",
                 "participant": "海外投資家", "net_flow": 1200,
                 "buy_value": 1500, "sell_value": 300},
                {"date": "2026-12-25", "market_segment": "TSE_PRIME",
                 "participant": "個人", "net_flow": -400,
                 "buy_value": 600, "sell_value": 1000},
            ],
            source="jpx:investor_type_weekly", unit="thousand_jpy",
            currency="JPY", quality=DataQuality.high, status=DataStatus.available,
        ),
    })
    result = MarketStructureAnalysis().analyze(request)
    flow_context = result.metrics["jpx_investor_flows"]
    assert flow_context["scope"] == "market_wide"
    assert flow_context["market_segment"] == "TSE_PRIME"
    assert flow_context["participants"]["海外投資家"]["net_flow"] == 1200
    assert any("個別銘柄" in item for item in result.limitations)
    assert result.signal == Signal.neutral
    assert result.score == 0.0


def test_jpx_flow_alone_does_not_make_market_structure_available():
    flow = DatasetSnapshot(
        dataset="flows", symbol=None,
        records=[{"date": "2026-12-25", "market_segment": "TSE_PRIME",
                  "participant": "海外投資家", "net_flow": 1200}],
        source="jpx:investor_type_weekly", unit="thousand_jpy",
        quality=DataQuality.high, status=DataStatus.available,
    )
    result = MarketStructureAnalysis().analyze(
        AnalysisRequest(symbol="7203.T", datasets={"flows": flow})
    )
    assert result.signal == Signal.unavailable
    assert result.metrics == {}


def test_no_market_structure_data_returns_unavailable():
    result = MarketStructureAnalysis().analyze(AnalysisRequest(symbol="^N225", datasets={}))
    assert result.signal == Signal.unavailable
    assert result.metrics == {}



def test_futures_open_interest_and_volume_are_separated_by_expiry():
    request = AnalysisRequest(symbol="^N225", datasets={
        "futures": _snapshot("futures", [
            {"contract": "near", "expiry": "2027-03-12", "open_interest": 100, "volume": 20},
            {"contract": "far", "expiry": "2027-06-11", "open_interest": 300, "volume": 40},
        ])
    })
    result = MarketStructureAnalysis().analyze(request)
    by_expiry = result.metrics["futures_open_interest_by_expiry"]
    assert by_expiry["2027-03-12"]["total"] == 100
    assert by_expiry["2027-06-11"]["total"] == 300
    assert "futures_open_interest_total" not in result.metrics


def test_options_put_call_ratio_is_separated_by_expiry():
    request = AnalysisRequest(symbol="^N225", datasets={
        "options_surface": _snapshot("options_surface", [
            {"expiry": "2027-02-12", "call_put": "call", "open_interest": 100},
            {"expiry": "2027-02-12", "call_put": "put", "open_interest": 200},
            {"expiry": "2027-03-12", "call_put": "call", "open_interest": 200},
            {"expiry": "2027-03-12", "call_put": "put", "open_interest": 100},
        ])
    })
    result = MarketStructureAnalysis().analyze(request)
    ratios = result.metrics["options_totals_by_expiry"]
    assert ratios["2027-02-12"]["open_interest"]["put_call_ratio"] == 2
    assert ratios["2027-03-12"]["open_interest"]["put_call_ratio"] == 0.5


def test_positioning_does_not_mix_instruments_or_sources():
    request = AnalysisRequest(symbol="^N225", datasets={
        "positioning": _snapshot("positioning", [
            {"date": "2026-12-01", "participant": "Funds", "instrument": "Nikkei", "source": "A", "net_position": 10},
            {"date": "2026-12-08", "participant": "Funds", "instrument": "Nikkei", "source": "A", "net_position": 15},
            {"date": "2026-12-08", "participant": "Funds", "instrument": "TOPIX", "source": "B", "net_position": 900},
        ])
    })
    result = MarketStructureAnalysis().analyze(request)
    grouped = result.metrics["positioning_by_participant"]
    assert grouped["Funds | Nikkei | A"]["change_net"] == 5
    assert grouped["Funds | TOPIX | B"]["change_net"] is None



def test_futures_basis_is_not_calculated_when_observation_dates_differ():
    request = AnalysisRequest(symbol="^N225", datasets={
        "market": _snapshot("market", [{"date": "2026-12-30", "close": 40000}]),
        "futures": _snapshot("futures", [{"contract": "NK225-202703",
            "date": "2026-12-31", "expiry": "2027-03-12", "close": 40100}]),
    })
    result = MarketStructureAnalysis().analyze(request)
    assert "basis" not in result.metrics["futures_contracts"][0]
    assert "basis_pct" not in result.metrics["futures_contracts"][0]



def test_market_structure_method_confidence_excludes_reliability_metadata():
    result = MarketStructureAnalysis().analyze(AnalysisRequest(symbol="^N225", datasets={
        "futures": _snapshot("futures", [
            {"contract": "near", "expiry": "2027-03-12", "open_interest": 100, "volume": 20},
        ])
    }))

    reliability_keys = {
        "input_data_reliability",
        "input_data_reliability_aggregation",
        "input_data_reliability_by_dataset",
        "input_data_reliability_input_count",
        "input_data_freshness_included",
        "method_confidence",
    }
    analytical_metric_count = len(set(result.metrics) - reliability_keys)
    expected = min(0.8, 0.3 + 0.1 * analytical_metric_count)

    assert result.metrics["method_confidence"] == pytest.approx(expected)
    assert result.confidence == pytest.approx(expected)
    assert result.metrics["input_data_reliability"] == 1.0
