from datetime import datetime, timezone
from types import SimpleNamespace

from investment_system.common.schemas import (
    AnalysisRequest, DatasetSnapshot, DataQuality, DataStatus, Signal,
)
from investment_system.departments.runner import (
    run_department_analysis, supported_analysis_departments,
)
from investment_system.departments.trade_planning import TradePlanningAnalysis


def _snapshot(dataset, records):
    return DatasetSnapshot(
        dataset=dataset,
        symbol="7203.T",
        records=records,
        source="manual",
        quality=DataQuality.high,
        status=DataStatus.available,
    )


def _scenario(**overrides):
    row = {
        "symbol": "7203.T",
        "side": "long",
        "entry_price": 100,
        "stop_price": 95,
        "target_price": 115,
        "capital": 1_000_000,
        "risk_budget_pct": 0.01,
        "max_allocation_pct": 0.20,
        "lot_size": 100,
        "fee_rate": 0.001,
        "slippage_rate": 0.0005,
    }
    row.update(overrides)
    return row


def test_trade_planning_calculates_cost_aware_quantity_and_pnl():
    request = AnalysisRequest(
        symbol="7203.T",
        datasets={
            "trade_planning_input": _snapshot("trade_planning_input", [_scenario()]),
            "market": _snapshot("market", [{"date": "2026-12-30", "close": 101}]),
        },
    )
    result = TradePlanningAnalysis().analyze(request)

    assert result.signal == Signal.neutral
    assert result.metrics["quantity"] == 1800
    assert result.metrics["notional"] == 180000
    assert result.metrics["estimated_stop_loss"] < result.metrics["risk_budget_amount"]
    assert result.metrics["estimated_target_profit"] > 0
    assert result.metrics["latest_market_close"] == 101


def test_trade_planning_short_side_and_runner_registration():
    assert "trade_planning" in supported_analysis_departments()
    row = _scenario(
        side="short",
        entry_price=100,
        stop_price=105,
        target_price=90,
    )
    request = AnalysisRequest(
        symbol="7203.T",
        datasets={"trade_planning_input": _snapshot("trade_planning_input", [row])},
    )
    stored_snapshot = SimpleNamespace(
        dataset_type="trade_planning_input",
        subject="7203.T",
        provider="manual",
        payload={"records": [row]},
        fetched_at=datetime.now(timezone.utc),
        data_as_of=None,
        quality="high",
        status="available",
        unit="JPY",
        warnings=[],
    )
    result, _ = run_department_analysis("trade_planning", "7203.T", [stored_snapshot])
    assert result.metrics["side"] == "short"
    assert result.metrics["quantity"] > 0


def test_trade_planning_rejects_invalid_price_order():
    request = AnalysisRequest(
        symbol="7203.T",
        datasets={
            "trade_planning_input": _snapshot(
                "trade_planning_input",
                [_scenario(stop_price=105)],
            )
        },
    )
    result = TradePlanningAnalysis().analyze(request)
    assert result.signal == Signal.unavailable
    assert any("longでは" in message for message in result.risks)



def test_trade_planning_rejects_boolean_numeric_inputs():
    numeric_fields = (
        "entry_price", "stop_price", "target_price", "capital",
        "risk_budget_pct", "max_allocation_pct", "lot_size",
        "fee_rate", "slippage_rate",
    )
    for field in numeric_fields:
        row = _scenario(**{field: True})
        result = TradePlanningAnalysis().analyze(
            AnalysisRequest(
                symbol="7203.T",
                datasets={"trade_planning_input": _snapshot("trade_planning_input", [row])},
            )
        )
        assert result.signal == Signal.unavailable, field
        assert any("入力不足" in message and field in message for message in result.risks), field

def test_trade_planning_rejects_overflowing_numeric_inputs():
    row = _scenario(capital=10**400)
    result = TradePlanningAnalysis().analyze(
        AnalysisRequest(
            symbol="7203.T",
            datasets={"trade_planning_input": _snapshot("trade_planning_input", [row])},
        )
    )
    assert result.signal == Signal.unavailable
    assert any("capital" in message for message in result.risks)


def test_trade_planning_missing_input_does_not_invent_values():
    result = TradePlanningAnalysis().analyze(
        AnalysisRequest(symbol="7203.T", datasets={})
    )
    assert result.signal == Signal.unavailable
    assert result.metrics == {}



def test_trade_planning_selects_latest_scenario_by_date_not_input_order():
    older = _scenario(entry_price=100, date="2026-12-01")
    latest = _scenario(entry_price=110, stop_price=105, target_price=125, date="2026-12-30")
    request = AnalysisRequest(
        symbol="7203.T",
        datasets={"trade_planning_input": _snapshot("trade_planning_input", [latest, older])},
    )

    result = TradePlanningAnalysis().analyze(request)

    assert result.signal == Signal.neutral
    assert result.metrics["entry_price"] == 110


def test_trade_planning_rejects_conflicting_scenarios_on_latest_date():
    first = _scenario(entry_price=100, date="2026-12-30")
    second = _scenario(entry_price=105, stop_price=100, target_price=120, date="2026-12-30")
    request = AnalysisRequest(
        symbol="7203.T",
        datasets={"trade_planning_input": _snapshot("trade_planning_input", [first, second])},
    )

    result = TradePlanningAnalysis().analyze(request)

    assert result.signal == Signal.unavailable
    assert any("最新シナリオ日付" in message for message in result.risks)


def test_trade_planning_uses_latest_market_date_not_last_input_row():
    request = AnalysisRequest(
        symbol="7203.T",
        datasets={
            "trade_planning_input": _snapshot("trade_planning_input", [_scenario()]),
            "market": _snapshot("market", [
                {"symbol": "7203.T", "date": "2026-12-30", "close": 101},
                {"symbol": "7203.T", "date": "2026-12-29", "close": 90},
            ]),
        },
    )

    result = TradePlanningAnalysis().analyze(request)

    assert result.metrics["latest_market_close"] == 101
    assert result.metrics["market_observation_date"] == "2026-12-30"


def test_trade_planning_does_not_choose_conflicting_latest_market_close():
    request = AnalysisRequest(
        symbol="7203.T",
        datasets={
            "trade_planning_input": _snapshot("trade_planning_input", [_scenario()]),
            "market": _snapshot("market", [
                {"symbol": "7203.T", "date": "2026-12-30", "close": 101},
                {"symbol": "7203.T", "date": "2026-12-30", "close": 102},
            ]),
        },
    )

    result = TradePlanningAnalysis().analyze(request)

    assert result.metrics["latest_market_close"] is None
    assert any("異なる終値が複数" in message for message in result.risks)


def test_trade_planning_rejects_overflowing_intermediate_cost_calculation():
    row = _scenario(
        entry_price=1e308,
        stop_price=9e307,
        target_price=1.7e308,
        capital=1e308,
    )
    result = TradePlanningAnalysis().analyze(
        AnalysisRequest(
            symbol="7203.T",
            datasets={"trade_planning_input": _snapshot("trade_planning_input", [row])},
        )
    )

    assert result.signal == Signal.unavailable
    assert "数値範囲を超えました" in result.summary
