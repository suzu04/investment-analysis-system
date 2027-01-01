from datetime import datetime, timezone

from investment_system.common.schemas import (
    AnalysisRequest, DataQuality, DataStatus, DatasetSnapshot,
)
from investment_system.departments.market_structure import MarketStructureAnalysis


def snapshot(dataset, records):
    return DatasetSnapshot(
        dataset=dataset,
        symbol=None,
        records=records,
        source="test",
        data_as_of=datetime(2026, 12, 31, tzinfo=timezone.utc),
        quality=DataQuality.high,
        status=DataStatus.available,
    )


def test_market_structure_filters_futures_and_options_to_requested_underlying():
    result = MarketStructureAnalysis().analyze(AnalysisRequest(
        symbol="7203.T",
        datasets={
            "futures": snapshot("futures", [
                {"symbol": "7203.T", "date": "2026-12-31", "contract": "near", "expiry": "2027-03", "price": 3000, "open_interest": 100},
                {"symbol": "6758.T", "date": "2026-12-31", "contract": "near", "expiry": "2027-03", "price": 9000, "open_interest": 900},
            ]),
            "options_surface": snapshot("options_surface", [
                {"underlying": "7203.T", "date": "2026-12-31", "expiry": "2027-03", "call_put": "call", "open_interest": 100, "iv": 0.2},
                {"underlying": "7203.T", "date": "2026-12-31", "expiry": "2027-03", "call_put": "put", "open_interest": 50, "iv": 0.3},
                {"underlying": "6758.T", "date": "2026-12-31", "expiry": "2027-03", "call_put": "call", "open_interest": 1000, "iv": 0.8},
                {"underlying": "6758.T", "date": "2026-12-31", "expiry": "2027-03", "call_put": "put", "open_interest": 1000, "iv": 0.9},
            ]),
        },
    ))

    assert result.metrics["futures_contracts"][0]["price"] == 3000
    assert result.metrics["futures_open_interest_by_expiry"]["2027-03"]["total"] == 100
    assert result.metrics["options_totals_by_expiry"]["2027-03"]["open_interest"]["put_call_ratio"] == 0.5
    assert result.metrics["symbol_scope_exclusions"]["futures"] == 1
    assert result.metrics["symbol_scope_exclusions"]["options_surface"] == 2


def test_market_structure_uses_latest_explicit_derivatives_observation():
    result = MarketStructureAnalysis().analyze(AnalysisRequest(
        symbol="SPX",
        datasets={"derivatives": snapshot("derivatives", [
            {"symbol": "SPX", "date": "2026-12-30", "vix": 15},
            {"symbol": "SPX", "date": "2026-12-31T12:00:00Z", "vix": 18},
            {"symbol": "SPX", "date": "2026-12-29", "vix": 12},
        ])},
    ))

    assert result.metrics["reported_derivatives_metrics"]["vix"] == 18


def test_market_structure_excludes_conflicting_latest_positioning_rows():
    result = MarketStructureAnalysis().analyze(AnalysisRequest(
        symbol="ES",
        datasets={"positioning": snapshot("positioning", [
            {"symbol": "ES", "participant": "asset_manager", "instrument": "ES", "source": "CFTC", "date": "2026-12-31", "net_position": 100},
            {"symbol": "ES", "participant": "asset_manager", "instrument": "ES", "source": "CFTC", "date": "2026-12-31", "net_position": 200},
        ])},
    ))

    assert "positioning_by_participant" not in result.metrics
    assert any("競合するポジショニング" in item for item in result.limitations)
