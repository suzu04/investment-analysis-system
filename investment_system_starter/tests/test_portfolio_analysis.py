from investment_system.common.schemas import AnalysisRequest, DatasetSnapshot, DataQuality, DataStatus, Signal
from investment_system.departments.portfolio_analysis import PortfolioAnalysis
from investment_system.departments.runner import supported_analysis_departments, run_department_analysis


def _snapshot(records):
    return DatasetSnapshot(
        dataset="portfolio_input",
        symbol="sample",
        records=records,
        source="manual",
        quality=DataQuality.high,
        status=DataStatus.available,
    )


def test_portfolio_analysis_calculates_weights_and_concentration():
    request = AnalysisRequest(
        symbol="sample",
        datasets={
            "portfolio_input": _snapshot([
                {"symbol": "7203.T", "market_value": 600000, "asset_class": "equity", "sector": "auto", "region": "JP", "currency": "JPY"},
                {"symbol": "AAPL", "quantity": 10, "price": 40000, "asset_class": "equity", "sector": "tech", "region": "US", "currency": "JPY"},
            ])
        },
    )
    result = PortfolioAnalysis().analyze(request)

    assert result.signal == Signal.neutral
    assert result.metrics["holding_count"] == 2
    assert result.metrics["total_market_value"] == 1000000
    assert result.metrics["holdings"][0]["symbol"] == "7203.T"
    assert result.metrics["holdings"][0]["weight"] == 0.6
    assert result.metrics["hhi"] == 0.52
    assert "asset_class" in result.metrics["exposures"]


def test_portfolio_runner_is_registered_and_supports_explicit_weights():
    assert "portfolio" in supported_analysis_departments()
    request = AnalysisRequest(
        symbol="sample",
        datasets={
            "portfolio_input": _snapshot([
                {"symbol": "AAA", "weight": 0.25},
                {"symbol": "BBB", "weight": 0.75},
            ])
        },
    )
    result = PortfolioAnalysis().analyze(request)
    assert result.metrics["total_market_value"] is None
    assert "annualized_volatility" not in result.metrics
    assert any("為替変動を含まないdaily_returns" in risk for risk in result.risks)
    assert result.metrics["top_holding_weight"] == 0.75


def test_portfolio_without_usable_valuation_returns_unavailable():
    request = AnalysisRequest(
        symbol="sample",
        datasets={
            "portfolio_input": _snapshot([
                {"symbol": "AAA", "quantity": 10},
                {"symbol": "BBB", "market_value": 100},
            ])
        },
    )
    result = PortfolioAnalysis().analyze(request)
    assert result.signal == Signal.unavailable
    assert result.metrics["missing_valuation_symbols"] == ["AAA"]



def test_portfolio_skips_returns_without_explicit_aligned_dates():
    request = AnalysisRequest(
        symbol="sample",
        datasets={
            "portfolio_input": _snapshot([
                {"symbol": "AAA", "weight": 0.5, "currency": "JPY", "daily_returns": [0.01, -0.01]},
                {"symbol": "BBB", "weight": 0.5, "currency": "JPY", "daily_returns": [0.02, -0.02]},
            ])
        },
    )
    result = PortfolioAnalysis().analyze(request)
    assert "annualized_volatility" not in result.metrics
    assert any("return_dates" in risk for risk in result.risks)


def test_portfolio_skips_returns_when_observation_dates_do_not_align():
    request = AnalysisRequest(
        symbol="sample",
        datasets={
            "portfolio_input": _snapshot([
                {"symbol": "AAA", "weight": 0.5, "currency": "JPY",
                 "daily_returns": [0.01, -0.01], "return_dates": ["2026-12-30", "2026-12-31"]},
                {"symbol": "BBB", "weight": 0.5, "currency": "JPY",
                 "daily_returns": [0.02, -0.02], "return_dates": ["2026-12-29", "2026-12-31"]},
            ])
        },
    )
    result = PortfolioAnalysis().analyze(request)
    assert "annualized_volatility" not in result.metrics
    assert any("return_dates" in risk for risk in result.risks)


def test_portfolio_skips_return_matrix_for_duplicate_holding_symbols():
    request = AnalysisRequest(
        symbol="sample",
        datasets={
            "portfolio_input": _snapshot([
                {"symbol": "AAA", "weight": 0.3, "currency": "JPY",
                 "daily_returns": [0.01, -0.01], "return_dates": ["2026-12-30", "2026-12-31"]},
                {"symbol": "AAA", "weight": 0.2, "currency": "JPY",
                 "daily_returns": [0.02, -0.02], "return_dates": ["2026-12-30", "2026-12-31"]},
                {"symbol": "BBB", "weight": 0.5, "currency": "JPY",
                 "daily_returns": [0.03, -0.03], "return_dates": ["2026-12-30", "2026-12-31"]},
            ])
        },
    )
    result = PortfolioAnalysis().analyze(request)
    assert "annualized_volatility" not in result.metrics
    assert any("同一symbol" in risk for risk in result.risks)


def test_portfolio_rejects_mixed_currency_valuations_without_fx_conversion():
    request = AnalysisRequest(
        symbol="sample",
        datasets={
            "portfolio_input": _snapshot([
                {"symbol": "7203.T", "market_value": 600000, "currency": "JPY"},
                {"symbol": "AAPL", "market_value": 4000, "currency": "USD"},
            ])
        },
    )

    result = PortfolioAnalysis().analyze(request)

    assert result.signal == Signal.unavailable
    assert result.confidence == 0
    assert result.metrics["currencies"] == ["JPY", "USD"]
    assert "通貨換算未実装" in result.risks[0]


def test_portfolio_allows_explicit_weights_across_currencies():
    request = AnalysisRequest(
        symbol="sample",
        datasets={
            "portfolio_input": _snapshot([
                {"symbol": "7203.T", "weight": 0.6, "currency": "JPY", "daily_returns": [0.01, -0.01]},
                {"symbol": "AAPL", "weight": 0.4, "currency": "USD", "daily_returns": [0.02, -0.02]},
            ])
        },
    )

    result = PortfolioAnalysis().analyze(request)

    assert result.signal == Signal.neutral
    assert result.metrics["top_holding_weight"] == 0.6
    assert result.metrics["total_market_value"] is None


def test_portfolio_rejects_overflowing_total_market_value():
    request = AnalysisRequest(
        symbol="sample",
        datasets={
            "portfolio_input": _snapshot([
                {"symbol": "AAA", "market_value": 1e308, "currency": "JPY"},
                {"symbol": "BBB", "market_value": 1e308, "currency": "JPY"},
            ])
        },
    )

    result = PortfolioAnalysis().analyze(request)

    assert result.signal == Signal.unavailable
    assert "数値範囲外" in result.summary


def test_portfolio_rejects_overflowing_quantity_price_and_weight_totals():
    valuation_request = AnalysisRequest(
        symbol="sample",
        datasets={
            "portfolio_input": _snapshot([
                {"symbol": "AAA", "quantity": 1e308, "price": 1e308, "currency": "JPY"},
            ])
        },
    )
    weight_request = AnalysisRequest(
        symbol="sample",
        datasets={
            "portfolio_input": _snapshot([
                {"symbol": "AAA", "weight": 1e308},
                {"symbol": "BBB", "weight": 1e308},
            ])
        },
    )

    valuation_result = PortfolioAnalysis().analyze(valuation_request)
    weight_result = PortfolioAnalysis().analyze(weight_request)

    assert valuation_result.signal == Signal.unavailable
    assert weight_result.signal == Signal.unavailable
