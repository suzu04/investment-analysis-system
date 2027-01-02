from datetime import datetime, timezone

from investment_system.common.schemas import (
    AnalysisRequest, DataQuality, DataStatus, DatasetSnapshot,
)
from investment_system.departments.market_structure import MarketStructureAnalysis


def snapshot(dataset, records, symbol=None, currency=None, unit=None):
    return DatasetSnapshot(
        dataset=dataset,
        symbol=symbol,
        records=records,
        source="test",
        data_as_of=datetime(2026, 12, 31, tzinfo=timezone.utc),
        quality=DataQuality.high,
        status=DataStatus.available,
        currency=currency,
        unit=unit,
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


def test_market_structure_rejects_conflicting_identifiers_within_one_row():
    result = MarketStructureAnalysis().analyze(AnalysisRequest(
        symbol="7203.T",
        datasets={"futures": snapshot("futures", [
            {"symbol": "7203.T", "underlying": "6758.T", "date": "2026-12-31",
             "contract": "bad", "price": 3000, "open_interest": 10},
            {"symbol": "7203.T", "underlying": "7203.T", "date": "2026-12-31",
             "contract": "good", "price": 3100, "open_interest": 20},
        ])},
    ))
    assert [x["contract"] for x in result.metrics["futures_contracts"]] == ["good"]
    assert result.metrics["symbol_scope_exclusions"]["futures"] == 1


def test_market_structure_rejects_untagged_records_from_other_snapshot_symbol():
    result = MarketStructureAnalysis().analyze(AnalysisRequest(
        symbol="7203.T",
        datasets={"futures": snapshot("futures", [
            {"date": "2026-12-31", "contract": "foreign", "price": 3000},
        ], symbol="6758.T")},
    ))
    assert result.metrics["futures_contracts"] == []
    assert result.metrics["symbol_scope_exclusions"]["futures"] == 1


def test_futures_basis_requires_matching_dataset_currency_and_unit():
    result = MarketStructureAnalysis().analyze(AnalysisRequest(
        symbol="^N225",
        datasets={
            "market": snapshot("market", [{"date": "2026-12-30", "close": 40000}],
                               symbol="^N225", currency="JPY", unit="index_point"),
            "futures": snapshot("futures", [{"date": "2026-12-30", "close": 40100,
                                             "contract": "NK", "expiry": "2027-03"}],
                                symbol="^N225", currency="USD", unit="index_point"),
        },
    ))
    assert "basis" not in result.metrics["futures_contracts"][0]
    assert any("通貨または価格単位" in item for item in result.limitations)


def test_positioning_does_not_compare_different_units_or_currencies():
    result = MarketStructureAnalysis().analyze(AnalysisRequest(
        symbol="ES",
        datasets={"positioning": snapshot("positioning", [
            {"symbol": "ES", "date": "2026-12-24", "participant": "funds",
             "instrument": "ES", "source": "CFTC", "net_position": 100,
             "currency": "USD", "unit": "contracts"},
            {"symbol": "ES", "date": "2026-12-31", "participant": "funds",
             "instrument": "ES", "source": "CFTC", "net_position": 150,
             "currency": "USD", "unit": "thousand_contracts"},
        ])},
    ))
    groups = result.metrics["positioning_by_participant"]
    assert len(groups) == 2
    assert all(item["change_net"] is None for item in groups.values())
