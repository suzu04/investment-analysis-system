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
