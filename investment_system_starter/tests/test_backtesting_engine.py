import pytest

from investment_system.backtesting.metrics import (
    annualized_return,
    annualized_volatility,
    max_drawdown,
    sharpe_ratio,
    total_return,
)
from investment_system.backtesting.simulator import run_backtest
from investment_system.backtesting.strategy import generate_signals


def test_moving_average_signals_are_generated_only_after_warmup_and_crossovers():
    records = [
        {"date": f"2026-01-{day:02d}", "close": close}
        for day, close in enumerate([10, 9, 8, 7, 8, 9, 10, 11], start=1)
    ]

    signals = generate_signals(records, short_window=2, long_window=3)

    assert signals
    assert all(item["action"] in {"buy", "sell"} for item in signals)
    assert all(item["date"] >= "2026-01-04" for item in signals)


def test_simulator_executes_next_open_with_costs_and_lot_size():
    records = [
        {"date": "2026-01-01", "open": 100, "close": 100},
        {"date": "2026-01-02", "open": 100, "close": 110},
        {"date": "2026-01-03", "open": 120, "close": 120},
        {"date": "2026-01-04", "open": 130, "close": 130},
    ]
    signals = [
        {"date": "2026-01-01", "action": "buy"},
        {"date": "2026-01-03", "action": "sell"},
    ]

    result = run_backtest(
        records,
        signals,
        initial_capital=100000,
        commission_rate=0.01,
        slippage_rate=0.01,
        lot_size=100,
    )

    assert result["trades"][0]["date"] == "2026-01-02"
    assert result["trades"][0]["price"] == pytest.approx(101)
    assert result["trades"][0]["shares"] == 900
    assert result["trades"][0]["fee"] == pytest.approx(909)
    assert result["trades"][1]["date"] == "2026-01-04"
    assert result["trades"][1]["price"] == pytest.approx(128.7)
    assert result["trades"][1]["fee"] == pytest.approx(1158.3)
    assert result["final_equity"] == pytest.approx(122862.7)
    assert result["completed_round_trips"] == 1
    assert result["open_position_shares"] == 0


def test_simulator_rejects_duplicate_dates_and_unmapped_signals():
    records = [
        {"date": "2026-01-01", "open": 100, "close": 100},
        {"date": "2026-01-01", "open": 101, "close": 101},
    ]
    with pytest.raises(ValueError, match="unique"):
        run_backtest(records, [])

    records = [
        {"date": "2026-01-01", "open": 100, "close": 100},
        {"date": "2026-01-02", "open": 100, "close": 100},
    ]
    with pytest.raises(ValueError, match="not found"):
        run_backtest(records, [{"date": "2026-01-03", "action": "buy"}])


def test_metrics_calculate_compounded_return_and_drawdown():
    returns = [0.10, -0.20, 0.10]

    assert total_return(returns) == pytest.approx(1.1 * 0.8 * 1.1 - 1)
    assert max_drawdown(returns) == pytest.approx(-0.20)
    assert annualized_return(returns, periods_per_year=3) == pytest.approx(
        total_return(returns)
    )
    assert annualized_volatility(returns, periods_per_year=3) > 0
    assert isinstance(sharpe_ratio(returns, periods_per_year=3), float)


@pytest.mark.parametrize("periods_per_year", [True, False, 0, -1, "252"])
def test_metrics_reject_invalid_annualization_periods(periods_per_year):
    with pytest.raises(ValueError):
        sharpe_ratio([0.01, -0.01], periods_per_year=periods_per_year)


def test_sharpe_ratio_converts_annual_risk_free_rate_to_periodic_rate():
    returns = [0.01, 0.02, -0.005, 0.015]
    annual_risk_free_rate = 0.04
    periods_per_year = 252

    periodic_rate = (1 + annual_risk_free_rate) ** (1 / periods_per_year) - 1
    excess = [value - periodic_rate for value in returns]
    expected = (
        sum(excess) / len(excess)
        / (sum((value - sum(excess) / len(excess)) ** 2 for value in excess) / (len(excess) - 1)) ** 0.5
        * periods_per_year ** 0.5
    )

    assert sharpe_ratio(
        returns,
        risk_free_rate=annual_risk_free_rate,
        periods_per_year=periods_per_year,
    ) == pytest.approx(expected)


@pytest.mark.parametrize("risk_free_rate", [True, False, -1, float("inf"), "0.02"])
def test_sharpe_ratio_rejects_invalid_risk_free_rate(risk_free_rate):
    with pytest.raises(ValueError):
        sharpe_ratio([0.01, -0.01], risk_free_rate=risk_free_rate)
