from datetime import datetime, timedelta, timezone

import pytest

from investment_system.common.schemas import (
    AnalysisRequest, AnalysisResult, DataQuality, DataStatus, DatasetSnapshot, Signal,
)
from investment_system.departments.flows import FlowAnalysis
from investment_system.departments.quant import QuantAnalysis
from investment_system.departments.market import MarketAnalysis
from investment_system.departments.risk_analysis import RiskAnalysis
from investment_system.engines.integrator import IntegratedDecisionEngine
from investment_system.engines.risk import RiskManagementEngine
from investment_system.portfolio.allocator import capped_equal_weight
from investment_system.backtesting.metrics import (
    total_return, annualized_return, annualized_volatility, sharpe_ratio, max_drawdown,
)


def test_flow_analysis_uses_flow_dataset():
    snapshot = DatasetSnapshot(
        dataset="flows", symbol="TEST",
        records=[{"net_flow": 2_000_000_000, "flow_pct": 1.2, "positioning_change": 3}],
        source="test", data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    result = FlowAnalysis().analyze(AnalysisRequest(symbol="TEST", datasets={"flows": snapshot}))
    assert result.signal == Signal.neutral
    assert result.confidence == pytest.approx(0.25)
    assert "net_flow" in result.metrics



def test_flow_analysis_rejects_multiple_records_on_latest_date():
    snapshot = DatasetSnapshot(
        dataset="flows", symbol="TEST",
        records=[
            {"date": "2026-12-31", "participant": "foreign", "net_flow": 100},
            {"date": "2026-12-31", "participant": "domestic", "net_flow": -50},
            {"date": "2026-12-30", "participant": "foreign", "net_flow": 20},
        ],
        source="test", data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    result = FlowAnalysis().analyze(
        AnalysisRequest(symbol="TEST", datasets={"flows": snapshot})
    )
    assert result.signal == Signal.unavailable
    assert result.confidence == 0
    assert "複数の資金フローレコード" in result.summary


def test_flow_analysis_preserves_distinct_participant_flows_without_summing_them():
    snapshot = DatasetSnapshot(
        dataset="flows", symbol=None,
        records=[
            {"date": "2026-12-25", "participant": "foreign", "net_flow": 1200,
             "buy_value": 1500, "sell_value": 300},
            {"date": "2026-12-25", "participant": "individual", "net_flow": -450,
             "buy_value": 200, "sell_value": 650},
            {"date": "2026-12-25", "participant": "trust_bank", "net_flow": -300,
             "buy_value": 400, "sell_value": 700},
        ],
        source="jpx:investor_type", unit="JPY_100M",
        data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    result = FlowAnalysis().analyze(
        AnalysisRequest(symbol="7203.T", datasets={"flows": snapshot})
    )
    assert result.signal == Signal.neutral
    assert result.score == 0
    assert result.metrics["participant_net_flows"] == {
        "foreign": 1200.0, "individual": -450.0, "trust_bank": -300.0
    }
    assert result.metrics["participant_count"] == 3
    assert result.metrics["participant_buy_values"] == {
        "foreign": 1500.0, "individual": 200.0, "trust_bank": 400.0
    }
    assert result.metrics["participant_sell_values"] == {
        "foreign": 300.0, "individual": 650.0, "trust_bank": 700.0
    }
    assert result.metrics["gross_buy_value_total"] == 2100.0
    assert result.metrics["gross_sell_value_total"] == 1650.0
    assert result.metrics["scope"] == "market_wide_or_unspecified"
    assert "市場全体の参考情報" in result.limitations[0]
    assert "net_flow" not in result.metrics


def test_flow_analysis_keeps_same_jpx_participant_separate_by_market_segment():
    snapshot = DatasetSnapshot(
        dataset="flows", symbol=None,
        records=[
            {"date": "2026-12-25", "market_segment": "TSE_PRIME",
             "participant": "foreign", "net_flow": 1200,
             "buy_value": 1500, "sell_value": 300},
            {"date": "2026-12-25", "market_segment": "TSE_STANDARD",
             "participant": "foreign", "net_flow": -100,
             "buy_value": 200, "sell_value": 300},
        ],
        source="jpx:investor_type_weekly", unit="thousand_jpy",
        data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    result = FlowAnalysis().analyze(
        AnalysisRequest(symbol="7203.T", datasets={"flows": snapshot})
    )
    assert result.signal == Signal.neutral
    assert result.metrics["participant_net_flows"] == {
        "TSE_PRIME::foreign": 1200.0,
        "TSE_STANDARD::foreign": -100.0,
    }
    assert result.metrics["gross_buy_value_total"] == 1700.0
    assert result.metrics["gross_sell_value_total"] == 600.0


def test_flow_analysis_rejects_duplicate_or_unlabeled_participant_rows():
    snapshot = DatasetSnapshot(
        dataset="flows", symbol=None,
        records=[
            {"date": "2026-12-25", "participant": "foreign", "net_flow": 1200},
            {"date": "2026-12-25", "participant": "foreign", "net_flow": -450},
        ],
        source="jpx:investor_type", data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    result = FlowAnalysis().analyze(
        AnalysisRequest(symbol="7203.T", datasets={"flows": snapshot})
    )
    assert result.signal == Signal.unavailable
    assert result.confidence == 0


def test_flow_analysis_does_not_combine_incompatible_metrics_into_a_signal():
    snapshot = DatasetSnapshot(
        dataset="flows", symbol="TEST",
        records=[
            {"date": "2026-12-20", "net_flow": 2_000_000_000,
             "flow_pct": -1.2, "positioning_change": 3},
            {"date": "2026-12-19", "net_flow": -9_000_000_000,
             "flow_pct": 4.0, "positioning_change": -100},
        ],
        source="test", unit="JPY", data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    result = FlowAnalysis().analyze(AnalysisRequest(symbol="TEST", datasets={"flows": snapshot}))
    assert result.signal == Signal.neutral
    assert result.score == 0
    assert result.metrics["observation_date"] == "2026-12-20"
    assert result.metrics["net_flow"] == 2_000_000_000
    assert result.metrics["positioning_change"] == 3
    assert "単純平均" in result.limitations[-2]


def test_quant_analysis_requires_real_history():
    result = QuantAnalysis().analyze(AnalysisRequest(symbol="TEST"))
    assert result.signal == Signal.unavailable
    assert result.confidence == 0


def test_integrator_returns_unavailable_when_no_department_has_data():
    result = IntegratedDecisionEngine().analyze(AnalysisRequest(symbol="TEST"))
    assert result.signal == Signal.unavailable
    assert result.confidence == 0
    assert len(result.department_results) == 7



def test_integrator_marks_all_available_scoring_departments_as_available():
    from investment_system.engines import integrator as module

    class FixedDepartment:
        def __init__(self, department, signal=Signal.neutral):
            self.department = department
            self.signal = signal

        def analyze(self, request):
            return AnalysisResult(
                department=self.department,
                symbol=request.symbol,
                signal=self.signal,
                score=0.0,
                confidence=0.8,
                summary="test",
                data_quality=DataQuality.high,
                data_status=DataStatus.available,
            )

    engine = IntegratedDecisionEngine()
    engine.departments = [
        FixedDepartment("market"),
        FixedDepartment("macro"),
        FixedDepartment("flows"),
        FixedDepartment("technical"),
        FixedDepartment("fundamental"),
        FixedDepartment("quant"),
        FixedDepartment("market_structure"),
    ]
    result = engine.analyze(AnalysisRequest(symbol="7203.T"))
    assert result.data_status == DataStatus.available
    assert result.confidence == pytest.approx(0.8)


def test_integrated_decision_carries_market_structure_without_scoring_it_directionally():
    request = AnalysisRequest(
        symbol="7203.T",
        datasets={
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
                quality=DataQuality.high, status=DataStatus.available,
            ),
            "futures": DatasetSnapshot(
                dataset="futures", symbol="7203.T",
                records=[{"date": "2026-12-25", "contract": "7203-202703",
                          "expiry": "2027-03-12", "close": 3000, "open_interest": 100}],
                source="test", quality=DataQuality.high, status=DataStatus.available,
            ),
        },
    )
    decision = IntegratedDecisionEngine().analyze(request)
    market_structure = next(
        item for item in decision.department_results
        if item.department == "market_structure"
    )
    assert market_structure.metrics["jpx_investor_flows"]["scope"] == "market_wide"
    assert market_structure.score == 0.0
    assert market_structure.signal == Signal.neutral


def test_risk_engine_flags_concentration_and_invalid_weight():
    engine = RiskManagementEngine(max_single_weight=.1)
    concentration = engine.assess("TEST", .15)
    assert not concentration.approved_for_review
    assert concentration.flags
    invalid = engine.assess("TEST", 1.5)
    assert not invalid.approved_for_review



def test_risk_engine_blocks_weight_and_volatility_limit_breaches():
    engine = RiskManagementEngine(
        max_single_weight=0.10,
        max_portfolio_volatility=0.20,
    )
    weight_breach = engine.assess("TEST", 0.15)
    assert not weight_breach.approved_for_review
    assert any("単一銘柄比率" in flag for flag in weight_breach.flags)

    volatility_breach = engine.assess(
        "TEST", 0.05, annualized_volatility=0.25
    )
    assert not volatility_breach.approved_for_review
    assert any("ボラティリティ" in flag for flag in volatility_breach.flags)

    within_limits = engine.assess(
        "TEST", 0.05, annualized_volatility=0.15
    )
    assert within_limits.approved_for_review
    assert not within_limits.flags

def test_capped_equal_weight_respects_cap_and_budget():
    weights = capped_equal_weight(["A", "B", "C"], max_weight=.4)
    assert weights == {"A": pytest.approx(1/3), "B": pytest.approx(1/3), "C": pytest.approx(1/3)}
    capped = capped_equal_weight(["A", "B", "C"], max_weight=.2)
    assert all(value <= .2 for value in capped.values())
    assert sum(capped.values()) == pytest.approx(.6)


def test_backtest_metrics():
    returns = [0.1, -0.2, 0.05]
    assert total_return(returns) == pytest.approx(1.1 * .8 * 1.05 - 1)
    assert max_drawdown(returns) == pytest.approx(-.2)
    assert annualized_volatility(returns) > 0
    assert isinstance(annualized_return(returns), float)
    assert isinstance(sharpe_ratio(returns), float)

def test_registered_department_workspaces_and_analysis_runner_stay_in_sync():
    from investment_system.departments.registry import (
        DEPARTMENTS, DEPARTMENT_DATASET_REQUIREMENTS,
    )
    from investment_system.departments.runner import supported_analysis_departments

    registered_ids = {item["department_id"] for item in DEPARTMENTS}
    assert len(registered_ids) == 14
    assert set(DEPARTMENT_DATASET_REQUIREMENTS) == registered_ids
    assert set(supported_analysis_departments()).issubset(registered_ids)
    assert registered_ids - set(supported_analysis_departments()) == {
        "overall", "research_pack",
    }

def test_department_dataset_requirements_match_actual_analyzer_inputs():
    from investment_system.departments.registry import (
        DEPARTMENT_DATASET_REQUIREMENTS,
        DEPARTMENT_REQUIRED_DATASET_GROUPS,
        DEPARTMENT_OPTIONAL_DATASET_TYPES,
    )
    from investment_system.departments.runner import DATASET_ALIASES

    expected_inputs = {
        "market": {"market"},
        "macro": {"macro"},
        "market_structure": {"market", "derivatives", "options_surface", "futures", "positioning", "flows"},
        "flows": {"flows"},
        "sector": {"sector_membership", "market", "fundamental", "flows", "earnings"},
        "discovery": {"market", "flows", "derivatives", "news"},
        "company": {"fundamental"},
        "technical": {"market"},
        "quant": {"market"},
        "risk": {"market"},
        "portfolio": {"portfolio_input"},
        "trade_planning": {"trade_planning_input", "market"},
    }
    for department_id, actual_inputs in expected_inputs.items():
        declared_inputs = (
            list(DEPARTMENT_DATASET_REQUIREMENTS[department_id])
            + list(DEPARTMENT_OPTIONAL_DATASET_TYPES[department_id])
            + [
                dataset_type
                for group in DEPARTMENT_REQUIRED_DATASET_GROUPS.get(department_id, [])
                for dataset_type in group
            ]
        )
        normalized_requirements = {
            DATASET_ALIASES.get(dataset_type, dataset_type)
            for dataset_type in declared_inputs
        }
        assert normalized_requirements == actual_inputs, department_id




def test_flow_analysis_discloses_expected_input_units():
    snapshot = DatasetSnapshot(
        dataset="flows", symbol="TEST",
        records=[{"net_flow": 2_000_000_000, "flow_pct": 1.2}],
        source="test", unit="JPY",
        data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    result = FlowAnalysis().analyze(AnalysisRequest(symbol="TEST", datasets={"flows": snapshot}))
    assert any("パーセントポイント" in item for item in result.limitations)
    assert any("通貨・倍率" in item for item in result.limitations)


def test_fundamental_analysis_discloses_ratio_and_multiple_units():
    from investment_system.departments.fundamental import FundamentalAnalysis

    snapshot = DatasetSnapshot(
        dataset="fundamental", symbol="TEST",
        records=[{
            "revenue_growth": 0.12, "earnings_growth": 0.08,
            "roe": 0.15, "pe": 15, "pb": 1.4, "debt_to_equity": 0.8,
        }],
        source="test", unit="mixed",
        data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    result = FundamentalAnalysis().analyze(
        AnalysisRequest(symbol="TEST", datasets={"fundamental": snapshot})
    )
    assert any("小数比率" in item for item in result.limitations)
    assert any("倍率" in item for item in result.limitations)



def test_fundamental_analysis_selects_latest_dated_record_not_last_input():
    from investment_system.departments.fundamental import FundamentalAnalysis

    snapshot = DatasetSnapshot(
        dataset="fundamental", symbol="TEST",
        records=[
            {"date": "2026-12-31", "period_end": "2026-09-30", "roe": 0.15, "pe": 12},
            {"date": "2026-09-30", "period_end": "2026-06-30", "roe": 0.05, "pe": 30},
        ],
        source="test", data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    result = FundamentalAnalysis().analyze(
        AnalysisRequest(symbol="TEST", datasets={"fundamental": snapshot})
    )
    assert result.signal != Signal.unavailable
    assert result.metrics["observation_date"] == "2026-12-31"
    assert result.metrics["period_end"] == "2026-09-30"
    assert result.metrics["roe"] == pytest.approx(0.15)


def test_fundamental_analysis_compares_calendar_dates_not_lexical_strings():
    from investment_system.departments.fundamental import FundamentalAnalysis

    snapshot = DatasetSnapshot(
        dataset="fundamental", symbol="TEST",
        records=[
            {"date": "12/31/2025", "roe": 0.15},
            {"date": "01/01/2026", "roe": 0.05},
        ],
        source="test", data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    result = FundamentalAnalysis().analyze(
        AnalysisRequest(symbol="TEST", datasets={"fundamental": snapshot})
    )
    assert result.signal == Signal.unavailable
    assert "日付形式を解釈できない" in result.summary


def test_fundamental_analysis_rejects_mixed_dated_and_undated_records():
    from investment_system.departments.fundamental import FundamentalAnalysis

    snapshot = DatasetSnapshot(
        dataset="fundamental", symbol="TEST",
        records=[
            {"date": "2026-12-31", "roe": 0.15},
            {"roe": 0.05},
        ],
        source="test", data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    result = FundamentalAnalysis().analyze(
        AnalysisRequest(symbol="TEST", datasets={"fundamental": snapshot})
    )
    assert result.signal == Signal.unavailable
    assert result.metrics["undated_record_count"] == 1


def test_fundamental_analysis_normalizes_iso_dates_and_timestamps():
    from investment_system.departments.fundamental import FundamentalAnalysis

    snapshot = DatasetSnapshot(
        dataset="fundamental", symbol="TEST",
        records=[
            {"date": "2026-12-30", "roe": 0.05},
            {"date": "2026-12-31T12:00:00Z", "roe": 0.15},
        ],
        source="test", data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    result = FundamentalAnalysis().analyze(
        AnalysisRequest(symbol="TEST", datasets={"fundamental": snapshot})
    )
    assert result.signal != Signal.unavailable
    assert result.metrics["observation_date"] == "2026-12-31"


def test_fundamental_analysis_rejects_conflicting_records_on_latest_date():
    from investment_system.departments.fundamental import FundamentalAnalysis

    snapshot = DatasetSnapshot(
        dataset="fundamental", symbol="TEST",
        records=[
            {"date": "2026-12-31", "period_end": "2026-09-30", "roe": 0.15},
            {"date": "2026-12-31", "period_end": "2026-06-30", "roe": 0.08},
            {"date": "2026-09-30", "period_end": "2026-06-30", "roe": 0.05},
        ],
        source="test", data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    result = FundamentalAnalysis().analyze(
        AnalysisRequest(symbol="TEST", datasets={"fundamental": snapshot})
    )
    assert result.signal == Signal.unavailable
    assert result.confidence == 0
    assert result.metrics["ambiguous_record_count"] == 2
    assert "同一最新日付" in result.risks[0]


def test_fundamental_analysis_allows_exact_duplicate_latest_records():
    from investment_system.departments.fundamental import FundamentalAnalysis

    row = {"date": "2026-12-31", "period_end": "2026-09-30", "roe": 0.15}
    snapshot = DatasetSnapshot(
        dataset="fundamental", symbol="TEST", records=[row, dict(row)],
        source="test", data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    result = FundamentalAnalysis().analyze(
        AnalysisRequest(symbol="TEST", datasets={"fundamental": snapshot})
    )
    assert result.signal != Signal.unavailable
    assert result.metrics["roe"] == pytest.approx(0.15)


def test_fundamental_analysis_rejects_multiple_undated_records():
    from investment_system.departments.fundamental import FundamentalAnalysis

    snapshot = DatasetSnapshot(
        dataset="fundamental", symbol="TEST",
        records=[{"roe": 0.15}, {"roe": 0.08}],
        source="test", data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    result = FundamentalAnalysis().analyze(
        AnalysisRequest(symbol="TEST", datasets={"fundamental": snapshot})
    )
    assert result.signal == Signal.unavailable
    assert "日付がなく" in result.summary


def test_fundamental_score_balances_metric_groups_and_reports_coverage():
    from investment_system.departments.fundamental import FundamentalAnalysis

    snapshot = DatasetSnapshot(
        dataset="fundamental", symbol="TEST",
        records=[{
            "revenue_growth": 0.12, "earnings_growth": 0.08,
            "roe": 0.15, "pe": 15, "pb": 1.4, "debt_to_equity": 0.8,
        }],
        source="test", data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    result = FundamentalAnalysis().analyze(
        AnalysisRequest(symbol="TEST", datasets={"fundamental": snapshot})
    )

    # 成長性2項目が、単独指標の2倍の重みにならないことを確認する。
    growth_score = (0.12 * 3 + 0.08 * 2) / 2
    profitability_score = (0.15 - 0.08) * 5
    valuation_score = (((18 - 15) / 18) + ((2 - 1.4) / 2)) / 2
    leverage_score = (1 - 0.8) / 2
    expected = (growth_score + profitability_score + valuation_score + leverage_score) / 4
    assert result.score == round(expected, 4)
    assert result.metrics["available_metric_count"] == 6
    assert result.metrics["available_group_count"] == 4
    assert result.metrics["metric_coverage"] == pytest.approx(1.0)
    assert result.metrics["missing_metrics"] == []
    assert set(result.metrics["group_scores"]) == {
        "growth", "profitability", "valuation", "leverage",
    }
    assert result.confidence == pytest.approx(0.8)


def test_fundamental_confidence_reflects_available_metric_groups():
    from investment_system.departments.fundamental import FundamentalAnalysis

    snapshot = DatasetSnapshot(
        dataset="fundamental", symbol="TEST",
        records=[{"revenue_growth": 0.12, "earnings_growth": 0.08}],
        source="test", data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    result = FundamentalAnalysis().analyze(
        AnalysisRequest(symbol="TEST", datasets={"fundamental": snapshot})
    )

    assert result.metrics["available_metric_count"] == 2
    assert result.metrics["available_group_count"] == 1
    assert result.metrics["metric_coverage"] == round(2 / 6, 4)
    assert result.metrics["missing_metrics"] == [
        "roe", "pe", "pb", "debt_to_equity",
    ]
    # 同じ成長性分類内の指標数だけで信頼度を過大評価しない。
    assert result.confidence == pytest.approx(0.35)


def test_negative_debt_to_equity_is_not_scored_as_positive():
    from investment_system.departments.fundamental import FundamentalAnalysis

    snapshot = DatasetSnapshot(
        dataset="fundamental", symbol="TEST",
        records=[{"debt_to_equity": -0.5}],
        source="test", data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    result = FundamentalAnalysis().analyze(
        AnalysisRequest(symbol="TEST", datasets={"fundamental": snapshot})
    )
    assert result.signal == Signal.bearish
    assert result.score == -1.0
    assert "debt_to_equity" in result.metrics


def test_market_and_quant_use_normalized_price_history():
    dates = [datetime(2026, 1, 1) + timedelta(days=i) for i in range(23)]
    records = [
        {"date": d.strftime("%Y-%m-%d"), "close": 100 + i, "volume": 1000 + i}
        for i, d in enumerate(dates)
    ]
    records = list(reversed(records))
    records.append({"date": dates[5].strftime("%Y-%m-%d"), "close": 150, "volume": 1500})
    records.append({"date": "2026-02-01", "close": 0, "volume": 2000})
    snapshot = DatasetSnapshot(
        dataset="market", symbol="TEST", records=records, source="test",
        data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    request = AnalysisRequest(symbol="TEST", datasets={"market": snapshot})

    market = MarketAnalysis().analyze(request)
    quant = QuantAnalysis().analyze(request)

    assert market.data_status == DataStatus.partial
    assert quant.data_status == DataStatus.partial
    assert market.metrics["observations"] == 22
    assert quant.metrics["observations"] == 22
    assert market.metrics["duplicate_date_rows"] == 1
    assert quant.metrics["invalid_close_rows"] == 1


def test_risk_analysis_uses_normalized_price_history():
    dates = [datetime(2026, 1, 1) + timedelta(days=i) for i in range(25)]
    records = [
        {"date": d.strftime("%Y-%m-%d"), "close": 100 + i}
        for i, d in enumerate(dates)
    ]
    records.append({"date": dates[10].strftime("%Y-%m-%d"), "close": 500})
    records.append({"date": "2026-02-01", "close": -10})
    snapshot = DatasetSnapshot(
        dataset="market", symbol="TEST", records=records, source="test",
        data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    result = RiskAnalysis().analyze(
        AnalysisRequest(symbol="TEST", datasets={"market": snapshot})
    )
    assert result.data_status == DataStatus.partial
    assert result.metrics["duplicate_date_rows"] == 1
    assert result.metrics["invalid_close_rows"] == 1
    assert result.metrics["price_observations"] == 24


def test_market_volume_ratio_is_not_computed_from_compressed_missing_rows():
    records = [
        {"date": (datetime(2026, 1, 1) + timedelta(days=i)).strftime("%Y-%m-%d"),
         "close": 100 + i, "volume": None if i == 12 else 1000 + i}
        for i in range(21)
    ]
    snapshot = DatasetSnapshot(
        dataset="market", symbol="TEST", records=records, source="test",
        data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    result = MarketAnalysis().analyze(
        AnalysisRequest(symbol="TEST", datasets={"market": snapshot})
    )
    assert result.metrics["volume_ratio_5d_20d"] is None


def test_macro_department_is_registered_and_executable():
    from investment_system.departments.registry import get_department_dataset_requirements
    from investment_system.departments.runner import run_department_analysis

    snapshot = DatasetSnapshot(
        dataset="macro", symbol=None,
        records=[{
            "date": "2026-12-31", "gdp_growth": 1.5, "inflation": 2.0,
            "policy_rate_change": 0.0, "unemployment_change": -0.1,
            "fx_change_pct": 0.5,
        }],
        source="test", data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    result, request = run_department_analysis("macro", "7203.T", [type(
        "SnapshotRecord", (), {
            "dataset_type": "macro", "payload": {"records": snapshot.records},
            "warnings": [], "status": DataStatus.available, "quality": DataQuality.high,
            "data_as_of": snapshot.data_as_of, "fetched_at": datetime.now(timezone.utc),
            "provider": "test", "unit": None, "subject": None, "id": "macro-1",
        }
    )()])
    assert "macro" in get_department_dataset_requirements("macro")
    assert result.department == "macro"
    assert result.signal != Signal.unavailable
    assert "gdp_growth" in result.metrics
    assert result.metrics["observation_date"] == "2026-12-31"
    assert any("パーセントポイント" in item for item in result.limitations)
    assert request.datasets["macro"].source == "test"


def test_macro_fx_change_is_not_assumed_to_be_bullish_or_bearish():
    from investment_system.departments.macro import MacroAnalysis

    snapshot = DatasetSnapshot(
        dataset="macro", symbol=None,
        records=[{"date": "2026-12-31", "fx_change_pct": 2.0}],
        source="test", data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    result = MacroAnalysis().analyze(
        AnalysisRequest(symbol="7203.T", datasets={"macro": snapshot})
    )
    assert result.signal == Signal.unavailable
    assert result.confidence == 0
    assert result.metrics["fx_change_pct"] == 2.0
    assert any("総合スコア対象外" in item for item in result.evidence)


def test_macro_inflation_requires_explicit_region_target_for_scoring():
    from investment_system.departments.macro import MacroAnalysis

    without_target = DatasetSnapshot(
        dataset="macro", symbol=None,
        records=[{"date": "2026-12-31", "inflation": 3.0}],
        source="test", data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    result = MacroAnalysis().analyze(
        AnalysisRequest(symbol="7203.T", datasets={"macro": without_target})
    )
    assert result.signal == Signal.unavailable
    assert result.metrics["inflation"] == 3.0
    assert any("目標値未設定" in item for item in result.evidence)

    with_target = DatasetSnapshot(
        dataset="macro", symbol=None,
        records=[{"date": "2026-12-31", "inflation": 3.0, "inflation_target": 2.0}],
        source="test", data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    scored = MacroAnalysis().analyze(
        AnalysisRequest(symbol="7203.T", datasets={"macro": with_target})
    )
    assert scored.signal == Signal.bearish
    assert scored.metrics["inflation_target"] == 2.0


def test_macro_analysis_refuses_mixed_regions_on_latest_observation_date():
    from investment_system.departments.macro import MacroAnalysis

    snapshot = DatasetSnapshot(
        dataset="macro", symbol=None,
        records=[
            {"date": "2026-12-31", "region": "Japan", "gdp_growth": 1.2},
            {"date": "2026-12-31", "region": "United States", "gdp_growth": 2.1},
        ],
        source="test", data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    result = MacroAnalysis().analyze(
        AnalysisRequest(symbol="7203.T", datasets={"macro": snapshot})
    )
    assert result.signal == Signal.unavailable
    assert result.confidence == 0
    assert "複数の国・地域" in result.summary
    assert any("地域ごと" in risk for risk in result.risks)


def test_runner_preserves_currency_and_timezone_metadata():
    from investment_system.departments.runner import run_department_analysis

    fetched = datetime.now(timezone.utc)
    record = type(
        "SnapshotRecord", (), {
            "dataset_type": "market", "payload": {"records": [
                {"date": f"2026-12-{day:02d}", "close": 100 + day}
                for day in range(1, 22)
            ]},
            "warnings": [], "status": DataStatus.available, "quality": DataQuality.high,
            "data_as_of": fetched, "fetched_at": fetched, "provider": "test",
            "unit": "shares", "currency": "JPY", "timezone_name": "Asia/Tokyo",
            "subject": "7203.T", "id": "market-jpy-1",
        }
    )()
    _, request = run_department_analysis("market", "7203.T", [record])
    snapshot = request.datasets["market"]
    assert snapshot.currency == "JPY"
    assert snapshot.timezone_name == "Asia/Tokyo"


def test_macro_analysis_rejects_region_mixing_across_observation_history():
    from investment_system.departments.macro import MacroAnalysis

    snapshot = DatasetSnapshot(
        dataset="macro", symbol=None,
        records=[
            {"date": "2026-12-30", "region": "United States", "gdp_growth": 2.1},
            {"date": "2026-12-31", "region": "Japan", "gdp_growth": 1.2},
        ],
        source="test", data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    result = MacroAnalysis().analyze(
        AnalysisRequest(symbol="7203.T", datasets={"macro": snapshot})
    )
    assert result.signal == Signal.unavailable
    assert result.confidence == 0
    assert "複数の国・地域" in result.summary


def test_macro_analysis_rejects_mixed_currencies_across_observation_history():
    from investment_system.departments.macro import MacroAnalysis

    snapshot = DatasetSnapshot(
        dataset="macro", symbol=None,
        records=[
            {"date": "2026-12-30", "region": "Japan", "currency": "JPY", "inflation": 2.0},
            {"date": "2026-12-31", "region": "Japan", "currency": "USD", "inflation": 2.1},
        ],
        source="test", data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    result = MacroAnalysis().analyze(
        AnalysisRequest(symbol="7203.T", datasets={"macro": snapshot})
    )
    assert result.signal == Signal.unavailable
    assert result.confidence == 0
    assert any("通貨=" in item for item in result.evidence)


def test_shared_input_quality_metadata_does_not_change_method_confidence():
    from investment_system.departments.runner import apply_input_evidence_metadata

    result = AnalysisResult(
        department="market", symbol="TEST", signal=Signal.bullish,
        score=0.5, confidence=0.8, summary="test",
        data_quality=DataQuality.low, data_status=DataStatus.partial,
    )
    adjusted = apply_input_evidence_metadata(result)
    assert adjusted.confidence == pytest.approx(0.8)
    assert adjusted.metrics["method_confidence"] == pytest.approx(0.8)
    assert adjusted.data_status == DataStatus.partial
    assert adjusted.data_quality == DataQuality.low
    assert any("status=partial" in item and "quality=low" in item for item in adjusted.risks)


def test_shared_input_metadata_uses_weakest_dataset_without_changing_confidence():
    from investment_system.departments.runner import apply_input_evidence_metadata

    request = AnalysisRequest(
        symbol="TEST",
        datasets={
            "derivatives": DatasetSnapshot(
                dataset="derivatives", records=[{"open_interest": 100}],
                source="test", quality=DataQuality.high, status=DataStatus.available,
            ),
            "futures": DatasetSnapshot(
                dataset="futures", records=[{"close": 100}],
                source="test", quality=DataQuality.low, status=DataStatus.stale,
                warnings=["限月情報の一部が欠損"],
            ),
        },
    )
    result = AnalysisResult(
        department="market_structure", symbol="TEST", signal=Signal.neutral,
        score=0.0, confidence=0.8, summary="test",
        data_quality=DataQuality.high, data_status=DataStatus.available,
    )

    adjusted = apply_input_evidence_metadata(result, request)

    assert adjusted.confidence == pytest.approx(0.8)
    assert adjusted.metrics["method_confidence"] == pytest.approx(0.8)
    assert adjusted.data_quality == DataQuality.low
    assert adjusted.data_status == DataStatus.stale
    assert any("futures" in item and "限月情報" in item for item in adjusted.risks)


def test_shared_input_metadata_preserves_high_quality_available_confidence():
    from investment_system.departments.runner import apply_input_evidence_metadata

    result = AnalysisResult(
        department="market", symbol="TEST", signal=Signal.bullish,
        score=0.5, confidence=0.8, summary="test",
        data_quality=DataQuality.high, data_status=DataStatus.available,
    )
    adjusted = apply_input_evidence_metadata(result)
    assert adjusted.confidence == pytest.approx(0.8)
    assert adjusted.risks == []


def test_shared_input_metadata_does_not_rewrite_confidence_for_unavailable_status():
    from investment_system.departments.runner import apply_input_evidence_metadata

    result = AnalysisResult(
        department="market", symbol="TEST", signal=Signal.bullish,
        score=0.5, confidence=0.8, summary="test",
        data_quality=DataQuality.high, data_status=DataStatus.unavailable,
    )
    adjusted = apply_input_evidence_metadata(result)
    assert adjusted.confidence == pytest.approx(0.8)
    assert adjusted.data_status == DataStatus.unavailable
    assert adjusted.metrics["method_confidence"] == pytest.approx(0.8)
    assert any("status=unavailable" in item for item in adjusted.risks)



def test_risk_maximum_drawdown_includes_initial_capital_peak():
    from investment_system.departments.risk_analysis import RiskAnalysis

    dates = [datetime(2026, 1, 1) + timedelta(days=i) for i in range(22)]
    closes = [100.0, 90.0] + [90.0] * 20
    snapshot = DatasetSnapshot(
        dataset="market",
        symbol="TEST",
        records=[
            {"date": date.strftime("%Y-%m-%d"), "close": close}
            for date, close in zip(dates, closes)
        ],
        source="test",
        data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high,
        status=DataStatus.available,
    )

    result = RiskAnalysis().analyze(
        AnalysisRequest(symbol="TEST", datasets={"market": snapshot})
    )

    assert result.signal != Signal.unavailable
    assert result.metrics["maximum_drawdown"] == pytest.approx(-0.10)



def test_runner_never_uses_unscoped_global_prices_as_security_prices():
    from types import SimpleNamespace
    from investment_system.departments.runner import run_department_analysis

    records = [
        {"date": f"2026-01-{day:02d}", "close": 100 + day}
        for day in range(1, 26)
    ]
    snapshot = SimpleNamespace(
        dataset_type="market", payload={"records": records}, warnings=[],
        status=DataStatus.available, quality=DataQuality.high,
        data_as_of=datetime.now(timezone.utc), fetched_at=datetime.now(timezone.utc),
        provider="test", unit=None, currency=None, timezone_name=None,
        subject=None, id="global-market",
    )

    for department in ("market", "technical", "quant", "risk"):
        result, request = run_department_analysis(department, "7203.T", [snapshot])
        assert result.signal == Signal.unavailable
        assert result.confidence == 0
        assert request.datasets["market"].records == []
        assert any("対象銘柄 7203.T" in warning
                   for warning in request.datasets["market"].warnings)


def test_runner_filters_global_market_rows_to_exact_symbol_and_keeps_index_symbols():
    from types import SimpleNamespace
    from investment_system.departments.runner import run_department_analysis

    now = datetime.now(timezone.utc)
    records = [
        {"date": f"2026-01-{day:02d}", "close": 100 + day, "symbol": "7203.T"}
        for day in range(1, 26)
    ] + [
        {"date": f"2026-01-{day:02d}", "close": 200 + day, "symbol": "^N225"}
        for day in range(1, 26)
    ]
    snapshot = SimpleNamespace(
        dataset_type="market", payload={"records": records}, warnings=[],
        status=DataStatus.available, quality=DataQuality.high,
        data_as_of=now, fetched_at=now, provider="test", unit=None,
        currency=None, timezone_name=None, subject=None, id="mixed-market",
    )

    stock_result, stock_request = run_department_analysis("market", "7203.T", [snapshot])
    index_result, index_request = run_department_analysis("market", "^N225", [snapshot])

    assert stock_result.signal != Signal.unavailable
    assert len(stock_request.datasets["market"].records) == 25
    assert {row["symbol"] for row in stock_request.datasets["market"].records} == {"7203.T"}
    assert index_result.signal != Signal.unavailable
    assert len(index_request.datasets["market"].records) == 25
    assert {row["symbol"] for row in index_request.datasets["market"].records} == {"^N225"}



def test_fundamental_analysis_rejects_explicit_percent_units_from_ratio_scores():
    from investment_system.departments.fundamental import FundamentalAnalysis

    snapshot = DatasetSnapshot(
        dataset="fundamental", symbol="TEST",
        records=[{
            "revenue_growth": 12, "revenue_growth_unit": "percent",
            "roe": 0.15, "roe_unit": "decimal_ratio",
            "pe": 15, "pe_unit": "multiple",
            "accounting_scope": "consolidated",
        }],
        source="test", data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    result = FundamentalAnalysis().analyze(
        AnalysisRequest(symbol="TEST", datasets={"fundamental": snapshot})
    )
    assert result.signal != Signal.unavailable
    assert "revenue_growth" not in result.metrics
    assert result.metrics["roe"] == pytest.approx(0.15)
    assert result.metrics["pe"] == pytest.approx(15)
    assert result.metrics["invalid_metric_units"] == {"revenue_growth": "percent"}
    assert result.metrics["accounting_scope"] == "consolidated"


def test_fundamental_analysis_records_unknown_accounting_scope():
    from investment_system.departments.fundamental import FundamentalAnalysis

    snapshot = DatasetSnapshot(
        dataset="fundamental", symbol="TEST",
        records=[{"roe": 0.15}],
        source="test", data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    result = FundamentalAnalysis().analyze(
        AnalysisRequest(symbol="TEST", datasets={"fundamental": snapshot})
    )
    assert result.metrics["accounting_scope"] == "unspecified"


def test_macro_analysis_rejects_region_metadata_missing_from_part_of_history():
    from investment_system.departments.macro import MacroAnalysis

    snapshot = DatasetSnapshot(
        dataset="macro", symbol=None,
        records=[
            {"date": "2026-12-30", "region": "Japan", "gdp_growth": 1.1},
            {"date": "2026-12-31", "gdp_growth": 1.2},
        ],
        source="test", data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    result = MacroAnalysis().analyze(AnalysisRequest(
        symbol="7203.T", datasets={"macro": snapshot}
    ))
    assert result.signal == Signal.unavailable
    assert any("未設定あり" in item for item in result.evidence)


def test_macro_analysis_rejects_mixed_dated_and_undated_history():
    from investment_system.departments.macro import MacroAnalysis

    snapshot = DatasetSnapshot(
        dataset="macro", symbol=None,
        records=[
            {"date": "2026-12-31", "gdp_growth": 1.2},
            {"gdp_growth": 2.0},
        ],
        source="test", data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    result = MacroAnalysis().analyze(AnalysisRequest(
        symbol="7203.T", datasets={"macro": snapshot}
    ))
    assert result.signal == Signal.unavailable
    assert "日付付き・日付なしが混在" in result.summary


def test_macro_analysis_rejects_conflicting_latest_rows_instead_of_taking_last():
    from investment_system.departments.macro import MacroAnalysis

    snapshot = DatasetSnapshot(
        dataset="macro", symbol=None,
        records=[
            {"date": "2026-12-31T09:00:00Z", "region": "Japan", "gdp_growth": 1.2},
            {"date": "2026-12-31T18:00:00+09:00", "region": "Japan", "gdp_growth": 2.2},
        ],
        source="test", data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    result = MacroAnalysis().analyze(AnalysisRequest(
        symbol="7203.T", datasets={"macro": snapshot}
    ))
    assert result.signal == Signal.unavailable
    assert "複数の異なるレコード" in result.summary



def test_boj_macro_series_are_normalized_and_scored_as_market_rate_proxy():
    from datetime import date, timedelta
    from investment_system.departments.macro import MacroAnalysis

    records = []
    start = date(2026, 1, 1)
    for i in range(70):
        day = (start + timedelta(days=i)).isoformat()
        # 緩やかな金利上昇を模した値。4系列は単位を混ぜず個別に保持する。
        rate = 0.25 + i * 0.005
        records.extend([
            {"date": day, "value": rate, "series_code": "STRDCLUCON"},
            {"date": day, "value": rate + 0.01, "series_code": "STRDCLUCONH"},
            {"date": day, "value": rate - 0.01, "series_code": "STRDCLUCONL"},
            {"date": day, "value": 30000 + i, "series_code": "STRDCLUCV"},
        ])

    snapshot = DatasetSnapshot(
        dataset="macro", symbol=None, records=records,
        source="bank_of_japan:timeseries_api",
        data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    result = MacroAnalysis().analyze(
        AnalysisRequest(symbol="7203.T", datasets={"macro": snapshot})
    )

    assert result.signal != Signal.unavailable
    assert result.metrics["money_market_rate_change_3m"] > 0
    assert result.metrics["money_market_rate_level_pct"] > 0
    assert result.metrics["observation_date"] == (start + timedelta(days=69)).isoformat()
    assert any("代理指標" in item for item in result.evidence)
    assert any("政策金利そのものではなく" in item for item in result.limitations)
    assert "policy_rate_change" not in result.metrics


def test_macro_method_confidence_matches_analyzer_confidence():
    from investment_system.departments.macro import MacroAnalysis

    snapshot = DatasetSnapshot(
        dataset="macro",
        records=[{"gdp_growth": 2.0, "policy_rate_change": 0.25}],
        source="test",
        quality=DataQuality.high,
        status=DataStatus.available,
    )
    result = MacroAnalysis().analyze(
        AnalysisRequest(symbol="GLOBAL", datasets={"macro": snapshot})
    )

    assert result.metrics["method_confidence"] == pytest.approx(result.confidence)


def test_boj_macro_combines_daily_monthly_and_quarterly_series_without_date_alignment():
    from datetime import date, timedelta
    from investment_system.departments.macro import MacroAnalysis

    records = []
    # 日次のドル円（70観測点）と、月次M2・企業物価、四半期短観を混在させる。
    for i in range(70):
        day = (date(2026, 1, 1) + timedelta(days=i)).isoformat()
        records.append({
            "date": day, "value": 150 + i * 0.1,
            "series_code": "FXERD05", "db_name": "FM08",
        })
    records.extend([
        {"date": "2026-11-01", "value": 3.2, "series_code": "MAM1YAM2M2MO", "db_name": "MD02"},
        {"date": "2026-11-01", "value": 2.4, "series_code": "PRCG20_2200000000%", "db_name": "PR01"},
        {"date": "2026-12-01", "value": 14, "series_code": "TK99F1000601GCQ01000", "db_name": "CO"},
        {"date": "2026-12-01", "value": 23, "series_code": "TK99F2000601GCQ01000", "db_name": "CO"},
    ])
    snapshot = DatasetSnapshot(
        dataset="macro", symbol=None, records=records,
        source="bank_of_japan:timeseries_api",
        data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    result = MacroAnalysis().analyze(
        AnalysisRequest(symbol="7203.T", datasets={"macro": snapshot})
    )

    assert result.signal != Signal.unavailable
    assert result.metrics["usd_jpy_spot"] == pytest.approx(156.9)
    assert result.metrics["money_supply_m2_yoy_pct"] == pytest.approx(3.2)
    assert result.metrics["corporate_goods_price_yoy_pct"] == pytest.approx(2.4)
    assert result.metrics["tankan_large_manufacturing_di"] == pytest.approx(14)
    assert result.metrics["tankan_large_nonmanufacturing_di"] == pytest.approx(23)
    assert result.metrics["usd_jpy_change_3m_pct"] > 0
    assert "inflation" not in result.metrics
    assert "policy_rate_change" not in result.metrics
    assert len(result.metrics["series_observation_dates"]) == 5

def test_risk_engine_rejects_invalid_configuration_and_symbol():
    with pytest.raises(ValueError):
        RiskManagementEngine(max_single_weight=0)
    with pytest.raises(ValueError):
        RiskManagementEngine(max_portfolio_volatility=float("nan"))
    result = RiskManagementEngine().assess(" ", 0.05)
    assert not result.approved_for_review
    assert any("symbol" in flag for flag in result.flags)


def test_risk_engine_rejects_non_finite_risk_inputs():
    engine = RiskManagementEngine()
    result = engine.assess(
        "TEST", 0.05,
        annualized_volatility=float("inf"),
        portfolio_weight=float("nan"),
        liquidity_value=-1,
    )
    assert not result.approved_for_review
    assert len(result.flags) == 3


def test_allocator_normalizes_symbols_and_rejects_invalid_inputs():
    from investment_system.portfolio.allocator import equal_weight

    assert equal_weight([" a ", "A", "b"]) == {"A": 0.5, "B": 0.5}
    assert capped_equal_weight(["A", "B"], max_weight=0.25) == {
        "A": 0.25, "B": 0.25,
    }
    with pytest.raises(ValueError):
        capped_equal_weight(["A"], max_weight=float("nan"))
    with pytest.raises(TypeError):
        equal_weight(["A", 1])


@pytest.mark.parametrize(
    "kwargs",
    [
        {"proposed_weight": "not-a-number"},
        {"proposed_weight": None},
        {"proposed_weight": True},
        {"proposed_weight": 0.05, "annualized_volatility": "invalid"},
        {"proposed_weight": 0.05, "portfolio_weight": float("nan")},
        {"proposed_weight": 0.05, "liquidity_value": float("inf")},
    ],
)
def test_risk_engine_rejects_non_numeric_or_boolean_inputs_without_raising(kwargs):
    proposed_weight = kwargs.pop("proposed_weight")
    result = RiskManagementEngine().assess(
        "7203.T", proposed_weight=proposed_weight, **kwargs
    )
    assert result.approved_for_review is False
    assert result.flags


@pytest.mark.parametrize("kwargs", [
    {"max_single_weight": True},
    {"max_portfolio_volatility": False},
])
def test_risk_engine_rejects_boolean_configuration(kwargs):
    with pytest.raises(ValueError):
        RiskManagementEngine(**kwargs)


def test_allocator_rejects_boolean_weight_cap():
    with pytest.raises(ValueError):
        capped_equal_weight(["AAA", "BBB"], max_weight=True)


@pytest.mark.parametrize("values", [[True, False], ["0.1", "0.2"], [0.1, "bad"]])
def test_backtest_metrics_reject_non_numeric_return_values(values):
    with pytest.raises(ValueError):
        total_return(values)


@pytest.mark.parametrize("periods", [0, -1, float("nan"), float("inf"), True, "252"])
def test_backtest_metrics_reject_invalid_annualization_periods(periods):
    with pytest.raises(ValueError):
        annualized_volatility([0.01, -0.01], periods_per_year=periods)



@pytest.mark.parametrize("periods_per_year", [True, 0, -1, float("nan"), float("inf"), "252"])
def test_sharpe_rejects_invalid_annualization_periods(periods_per_year):
    with pytest.raises(ValueError, match="periods_per_year"):
        sharpe_ratio([0.01, -0.01], periods_per_year=periods_per_year)


@pytest.mark.parametrize("risk_free_rate", [True, float("nan"), float("inf"), -1.0, "0.02"])
def test_sharpe_rejects_invalid_risk_free_rate(risk_free_rate):
    with pytest.raises(ValueError):
        sharpe_ratio([0.01, -0.01], risk_free_rate=risk_free_rate)
