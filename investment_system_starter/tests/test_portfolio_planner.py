import pytest

from investment_system.portfolio.planner import allocate_by_decision, build_execution_plan


def test_decision_weighting_only_allocates_to_confident_bullish_signals():
    decisions = {
        "AAA": {"signal": "bullish", "score": 0.8, "confidence": 0.9},
        "BBB": {"signal": "bullish", "score": 0.5, "confidence": 0.8},
        "CCC": {"signal": "neutral", "score": 0.7, "confidence": 1.0},
        "DDD": {"signal": "bearish", "score": -0.4, "confidence": 0.9},
    }
    weights = allocate_by_decision(decisions, max_weight=0.10)
    assert weights["AAA"] == pytest.approx(0.10)
    assert weights["BBB"] == pytest.approx(0.10)
    assert weights["CCC"] == 0
    assert weights["DDD"] == 0
    assert sum(weights.values()) == pytest.approx(0.20)


def test_execution_plan_rounds_to_lot_and_generates_review_only_orders():
    decisions = {
        "AAA": {"signal": "bullish", "score": 0.8, "confidence": 0.9},
        "BBB": {"signal": "bearish", "score": -0.3, "confidence": 0.8},
    }
    plan = build_execution_plan(
        decisions=decisions, prices={"AAA": 1000, "BBB": 500},
        holdings={"AAA": 0, "BBB": 100}, portfolio_value=1_000_000,
        max_weight=0.10, lot_size=100,
    )
    positions = {item["symbol"]: item for item in plan["positions"]}
    assert positions["AAA"]["target_shares"] == 100
    assert positions["AAA"]["action"] == "buy"
    assert positions["BBB"]["target_shares"] == 0
    assert positions["BBB"]["action"] == "sell"
    assert plan["automatic_order_execution"] is False
    assert plan["execution_authorized"] is False
    assert plan["estimated_cash_after_plan"] >= 0


def test_execution_plan_rejects_invalid_portfolio_and_holdings():
    decisions = {"AAA": {"signal": "bullish", "score": 0.5, "confidence": 0.8}}
    with pytest.raises(ValueError):
        build_execution_plan(decisions=decisions, prices={"AAA": 100},
            holdings={"AAA": 0}, portfolio_value=1000, lot_size=0)
    with pytest.raises(ValueError):
        build_execution_plan(decisions=decisions, prices={"AAA": 100},
            holdings={"AAA": 20}, portfolio_value=1000)



def test_neutral_or_unavailable_signal_does_not_force_liquidation():
    decisions = {
        "AAA": {"signal": "neutral", "score": 0.0, "confidence": 0.2},
        "BBB": {"signal": "unavailable", "score": 0.0, "confidence": 0.0},
    }
    plan = build_execution_plan(
        decisions=decisions, prices={"AAA": 1000, "BBB": 500},
        holdings={"AAA": 100, "BBB": 200}, portfolio_value=1_000_000,
        max_weight=0.10, lot_size=100,
    )
    assert all(position["action"] == "hold" for position in plan["positions"])
    assert plan["orders"] == []



def test_retained_neutral_holdings_are_reserved_before_new_buys():
    decisions = {
        "BULL": {"signal": "bullish", "score": 0.9, "confidence": 0.9},
        "NEUTRAL": {"signal": "neutral", "score": 0.0, "confidence": 0.2},
    }
    plan = build_execution_plan(
        decisions=decisions, prices={"BULL": 1000, "NEUTRAL": 1000},
        holdings={"BULL": 0, "NEUTRAL": 500}, portfolio_value=1_500_000,
        max_weight=0.10, lot_size=100,
    )
    assert plan["positions"][0]["target_shares"] == 100
    assert plan["positions"][1]["target_shares"] == 500
    assert plan["estimated_cash_after_plan"] >= 0


def test_inconsistent_or_invalid_bullish_decision_does_not_force_liquidation():
    decisions = {
        "AAA": {"signal": "bullish", "score": float("nan"), "confidence": 0.9},
        "BBB": {"signal": "bullish", "score": 0.8, "confidence": 0.0},
    }
    plan = build_execution_plan(
        decisions=decisions,
        prices={"AAA": 1000, "BBB": 500},
        holdings={"AAA": 100, "BBB": 200},
        portfolio_value=200_000,
        max_weight=0.10,
        lot_size=100,
    )
    assert all(position["action"] == "hold" for position in plan["positions"])
    assert plan["orders"] == []
    assert plan["estimated_cash_after_plan"] == 0
