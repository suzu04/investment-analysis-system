import pytest

from investment_system.portfolio.risk import calculate_portfolio_risk


def _prices(symbol, values):
    return [
        {"date": f"2026-01-{index + 1:02d}", "close": value}
        for index, value in enumerate(values)
    ]


def test_portfolio_risk_uses_weighted_covariance_and_cash_residual():
    a = [100, 101, 100, 102, 101, 103, 102, 104, 103, 105,
         104, 106, 105, 107, 106, 108, 107, 109, 108, 110, 109]
    b = [100, 99, 101, 100, 102, 101, 103, 102, 104, 103,
         105, 104, 106, 105, 107, 106, 108, 107, 109, 108, 110]
    result = calculate_portfolio_risk(
        {"AAA": _prices("AAA", a), "BBB": _prices("BBB", b)},
        {"AAA": 0.4, "BBB": 0.3},
    )
    assert result["portfolio_annualized_volatility"] > 0
    assert result["observations"] == 20
    assert result["invested_weight"] == pytest.approx(0.7)
    assert result["cash_weight"] == pytest.approx(0.3)
    assert result["weight_concentration_hhi"] == pytest.approx(0.25)


def test_portfolio_risk_rejects_insufficient_common_history():
    with pytest.raises(ValueError, match="共通日付"):
        calculate_portfolio_risk(
            {"AAA": _prices("AAA", [100, 101, 102])},
            {"AAA": 0.5},
        )


@pytest.mark.parametrize("weights", [{"AAA": 1.1}, {"AAA": -0.1}, {"AAA": float("nan")}])
def test_portfolio_risk_rejects_invalid_weights(weights):
    with pytest.raises(ValueError):
        calculate_portfolio_risk({"AAA": _prices("AAA", list(range(100, 125)))}, weights)
