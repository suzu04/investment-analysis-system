import pytest
from investment_system.engines.risk import RiskManagementEngine
from investment_system.backtesting.strategy import generate_signals
from investment_system.backtesting.simulator import run_backtest

def test_risk_hard_limits_reject_review():
    assert not RiskManagementEngine().assess("AAA",0.15).approved_for_review
    assert not RiskManagementEngine().assess("AAA",0.05,annualized_volatility=0.25).approved_for_review

def test_risk_valid_case_passes_review_but_not_execution():
    result=RiskManagementEngine().assess("AAA",0.05,annualized_volatility=0.15)
    assert result.approved_for_review and not result.flags
    assert "execution_authorized" not in result.metrics

def test_risk_rejects_nan_and_boolean():
    engine=RiskManagementEngine()
    assert not engine.assess("AAA",float("nan")).approved_for_review
    assert not engine.assess("AAA",True).approved_for_review

def test_strategy_validates_windows_and_order():
    with pytest.raises(ValueError): generate_signals([],2,2)
    with pytest.raises(ValueError):
        generate_signals([{"date":"2026-01-02","close":2},{"date":"2026-01-01","close":1}],1,2)

def test_simulator_executes_next_open_with_lot_size():
    rows=[{"date":"2026-01-01","open":100,"close":100},{"date":"2026-01-02","open":101,"close":102},{"date":"2026-01-03","open":110,"close":110}]
    result=run_backtest(rows,[{"date":"2026-01-01","action":"buy"}],100000,0,0,100)
    assert result["trades"][0]["date"]=="2026-01-02"
    assert result["trades"][0]["price"]==101
    assert result["shares"]==900
    assert all(x["cash"]>=0 for x in result["curve"])

def test_simulator_rejects_bad_signal_and_does_not_trade_on_last_day():
    rows=[{"date":"2026-01-01","open":100,"close":100}]
    with pytest.raises(ValueError): run_backtest(rows,[{"date":"2025-12-31","action":"buy"}])
    result=run_backtest(rows,[{"date":"2026-01-01","action":"buy"}])
    assert result["trades"]==[] and result["shares"]==0


def test_risk_engine_separates_asset_and_portfolio_volatility_limits():
    engine = RiskManagementEngine(
        max_asset_volatility=0.30,
        max_portfolio_volatility=0.20,
    )
    # 個別銘柄の30%未満は、ポートフォリオ上限20%とは別に判定する。
    asset_only = engine.assess("AAA", 0.05, annualized_volatility=0.25)
    assert asset_only.approved_for_review
    # ポートフォリオ全体が20%を超えれば別のハードゲートで拒否する。
    portfolio_over = engine.assess(
        "AAA", 0.05, annualized_volatility=0.15,
        portfolio_annualized_volatility=0.25,
    )
    assert not portfolio_over.approved_for_review
    assert any("ポートフォリオ全体" in flag for flag in portfolio_over.flags)


@pytest.mark.parametrize("bad_close", [float("nan"), float("inf"), 0, -1, True, "100"])
def test_strategy_rejects_invalid_close_values(bad_close):
    rows = [
        {"date": "2026-01-01", "close": 100},
        {"date": "2026-01-02", "close": bad_close},
    ]
    with pytest.raises(ValueError):
        generate_signals(rows, 1, 2)


@pytest.mark.parametrize("bad_value", [float("nan"), float("inf"), True, "100", 0, -1])
def test_simulator_rejects_invalid_initial_capital(bad_value):
    rows = [{"date": "2026-01-01", "open": 100, "close": 100}]
    with pytest.raises(ValueError):
        run_backtest(rows, [], initial_capital=bad_value)


@pytest.mark.parametrize("bad_value", [float("nan"), float("inf"), True, "0.01", -0.1, 1])
def test_simulator_rejects_invalid_cost_rates(bad_value):
    rows = [{"date": "2026-01-01", "open": 100, "close": 100}]
    with pytest.raises(ValueError):
        run_backtest(rows, [], commission_rate=bad_value)


def test_simulator_rejects_invalid_ohlc_prices():
    rows = [{"date": "2026-01-01", "open": float("nan"), "close": 100}]
    with pytest.raises(ValueError):
        run_backtest(rows, [])


@pytest.mark.parametrize("bad_periods", [0, -1, True, 252.5, "252"])
def test_backtest_metrics_reject_invalid_annualization_periods(bad_periods):
    from investment_system.backtesting.metrics import annualized_return, annualized_volatility, sharpe_ratio

    with pytest.raises(ValueError):
        annualized_return([0.01, -0.01], bad_periods)
    with pytest.raises(ValueError):
        annualized_volatility([0.01, -0.01], bad_periods)
    with pytest.raises(ValueError):
        sharpe_ratio([0.01, -0.01], periods_per_year=bad_periods)


@pytest.mark.parametrize("bad_rate", [float("nan"), float("inf"), -1, -2, True, "0.02"])
def test_sharpe_rejects_invalid_risk_free_rate(bad_rate):
    from investment_system.backtesting.metrics import sharpe_ratio

    with pytest.raises(ValueError):
        sharpe_ratio([0.01, -0.01], risk_free_rate=bad_rate)


def test_parameter_comparison_labels_in_sample_ranking_and_validates_sets():
    from investment_system.backtesting.parameter_test import compare_parameters

    rows = [
        {"date": f"2026-01-{day:02d}", "open": 100 + day,
         "close": 100 + day + (1 if day % 2 else -1)}
        for day in range(1, 11)
    ]
    results = compare_parameters(
        rows, parameter_sets=[(1, 2), (2, 3)],
        initial_capital=100_000, commission_rate=0, slippage_rate=0,
        lot_size=1,
    )
    assert len(results) == 2
    assert all(item["ranking_basis"] == "same_sample_sharpe" for item in results)
    assert all("独立した検証期間" in item["selection_warning"] for item in results)

    with pytest.raises(ValueError):
        compare_parameters(rows, parameter_sets=[])
    with pytest.raises(ValueError):
        compare_parameters(rows, parameter_sets=[(2, 3), (2, 3)])
    with pytest.raises(ValueError):
        compare_parameters(rows, parameter_sets=[(True, 3)])


def test_simulator_rejects_non_dictionary_records():
    with pytest.raises(ValueError, match="dictionary"):
        run_backtest([None], [])
