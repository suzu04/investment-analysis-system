from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.main import app
from investment_system.data.services import market_data_service


class FakeProvider:
    name = "fake_provider"
    last_warnings = []

    def fetch_prices(self, symbol, start, end, interval="1d"):
        assert symbol == "7203.T"
        assert start == date(2026, 1, 1)
        assert end == date(2026, 1, 4)
        assert interval == "1d"
        return [
            {
                "date": "2026-01-02",
                "open": 1000.0,
                "high": 1050.0,
                "low": 990.0,
                "close": 1030.0,
                "adjusted_close": 1025.0,
                "volume": 100000,
            },
            {
                "date": "2026-01-03",
                "open": 1030.0,
                "high": 1060.0,
                "low": 1020.0,
                "close": 1040.0,
                "adjusted_close": 1035.0,
                "volume": 120000,
            },
        ]


class MixedQualityProvider:
    name = "mixed_quality_provider"
    last_warnings = []

    def fetch_prices(self, symbol, start, end, interval="1d"):
        return [
            {
                "date": "2026-01-01", "open": 100.0, "high": 110.0,
                "low": 95.0, "close": 105.0, "adjusted_close": 105.0,
                "volume": 900,
            },
            {
                "date": "2026-01-02", "open": 100.0, "high": 110.0,
                "low": 95.0, "close": 105.0, "adjusted_close": 105.0,
                "volume": 1000,
            },
            {
                "date": "2026-01-02", "open": 101.0, "high": 112.0,
                "low": 96.0, "close": 108.0, "adjusted_close": 108.0,
                "volume": 1200,
            },
            {
                "date": "2026-01-03", "open": 100.0, "high": 90.0,
                "low": 95.0, "close": 105.0, "adjusted_close": 105.0,
                "volume": 1000,
            },
            {
                "date": "2026-01-05", "open": 100.0, "high": 110.0,
                "low": 95.0, "close": 105.0, "adjusted_close": 105.0,
                "volume": 1000,
            },
        ]


@pytest.fixture()
def client():
    with TestClient(app) as test_client:
        yield test_client


def test_market_fetch_persists_to_shared_database(client, monkeypatch):
    monkeypatch.setattr(
        market_data_service,
        "get_provider",
        lambda name: FakeProvider(),
    )
    response = client.post(
        "/api/v1/data/fetch/market",
        json={
            "symbol": "7203.T",
            "market": "JP",
            "start": "2026-01-01",
            "end": "2026-01-04",
            "provider": "yahoo_finance",
            "interval": "1d",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["saved_records"] == 2
    assert body["dataset"]["symbol"] == "7203.T"
    assert body["dataset"]["source"] == "yahoo_finance:yfinance"

    found = client.get(
        "/api/v1/data/market",
        params={"symbol": "7203.T", "source": "yahoo_finance:yfinance"},
    )
    assert found.status_code == 200
    records = found.json()["results"][0]["payload"]["records"]
    assert len(records) == 2
    assert records[-1]["close"] == 1040.0

    analyzed = client.post(
        "/api/v1/analysis/run-from-db",
        json={
            "symbol": "7203.T",
            "market": "JP",
            "timeframe": "1d",
            "datasets": ["market"],
        },
    )
    assert analyzed.status_code == 200
    assert analyzed.json()["loaded_datasets"] == ["market"]


def test_market_fetch_filters_invalid_out_of_range_and_duplicate_rows(client, monkeypatch):
    monkeypatch.setattr(
        market_data_service,
        "get_provider",
        lambda name: MixedQualityProvider(),
    )
    response = client.post(
        "/api/v1/data/fetch/market",
        json={
            "symbol": "7203.T",
            "market": "JP",
            "start": "2026-01-01",
            "end": "2026-01-04",
            "provider": "yahoo_finance",
            "interval": "1d",
        },
    )

    assert response.status_code == 200
    body = response.json()
    rows = body["dataset"]["payload"]["records"]
    assert len(rows) == 1
    # 競合する重複日(1/2)は受信順で選ばず除外し、別の正常日だけを残す。
    assert rows[0]["date"] == "2026-01-01"
    assert rows[0]["close"] == 105.0
    assert body["dataset"]["status"] == "partial"
    assert any("除外しました" in warning for warning in body["warnings"])
    assert any("重複データ" in warning for warning in body["warnings"])


def test_market_fetch_rejects_reversed_dates(client):
    response = client.post(
        "/api/v1/data/fetch/market",
        json={
            "symbol": "7203.T",
            "market": "JP",
            "start": "2026-01-04",
            "end": "2026-01-01",
        },
    )
    assert response.status_code == 422


def test_market_fetch_rejects_unknown_provider(client):
    response = client.post(
        "/api/v1/data/fetch/market",
        json={
            "symbol": "7203.T",
            "market": "JP",
            "start": "2026-01-01",
            "end": "2026-01-04",
            "provider": "unknown_provider",
        },
    )
    assert response.status_code == 400


def test_provider_registry_is_exposed(client):
    response = client.get("/api/v1/data/providers")
    assert response.status_code == 200
    providers = response.json()["providers"]
    assert any(item["name"] == "yahoo_finance" for item in providers)


class BatchProvider:
    name = "batch_provider"

    def fetch_prices(self, symbol, start, end, interval="1d"):
        if symbol == "BAD":
            raise ValueError("価格データがありません。")
        return [{
            "date": "2026-01-02",
            "open": 100.0,
            "high": 110.0,
            "low": 95.0,
            "close": 105.0,
            "adjusted_close": 105.0,
            "volume": 1000,
        }]


def test_market_batch_fetch_saves_successes_and_continues_after_failure(client, monkeypatch):
    monkeypatch.setattr(
        market_data_service,
        "get_provider",
        lambda name: BatchProvider(),
    )
    response = client.post(
        "/api/v1/data/fetch/market/batch",
        json={
            "symbols": ["7203.T", "BAD", "AAPL"],
            "market": "MIXED",
            "start": "2026-01-01",
            "end": "2026-01-04",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["requested"] == 3
    assert body["succeeded"] == 2
    assert body["failed"] == 1
    assert body["saved_records"] == 2
    assert [item["status"] for item in body["results"]] == [
        "success", "failed", "success"
    ]
    assert body["results"][1]["error"] == "価格データがありません。"

    found = client.get("/api/v1/data/market", params={"market": "MIXED"})
    assert found.status_code == 200
    assert {item["symbol"] for item in found.json()["results"]} == {"7203.T", "AAPL"}


def test_market_batch_fetch_rejects_duplicate_symbols(client):
    response = client.post(
        "/api/v1/data/fetch/market/batch",
        json={
            "symbols": ["7203.T", " 7203.T "],
            "market": "JP",
            "start": "2026-01-01",
            "end": "2026-01-04",
        },
    )
    assert response.status_code == 422


def test_market_batch_fetch_rejects_more_than_50_symbols(client):
    response = client.post(
        "/api/v1/data/fetch/market/batch",
        json={
            "symbols": [f"SYM{i}" for i in range(51)],
            "market": "US",
            "start": "2026-01-01",
            "end": "2026-01-04",
        },
    )
    assert response.status_code == 422



def test_market_validation_collapses_exact_duplicate_observations():
    row = {
        "date": "2026-01-02",
        "open": 100.0,
        "high": 110.0,
        "low": 95.0,
        "close": 105.0,
        "adjusted_close": 105.0,
        "volume": 1000,
    }

    records, warnings = market_data_service.MarketDataService._validate_records(
        [row, dict(row)],
        date(2026, 1, 1),
        date(2026, 1, 4),
    )

    assert records == [row]
    assert any("重複データ" in warning for warning in warnings)
    assert not any("競合" in warning for warning in warnings)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("open", True),
        ("high", False),
        ("low", True),
        ("close", False),
        ("adjusted_close", True),
        ("volume", True),
        ("volume", 1000.5),
    ],
)
def test_market_validation_rejects_boolean_and_fractional_ohlcv(field, value):
    row = {
        "date": "2026-01-02",
        "open": 100.0,
        "high": 110.0,
        "low": 95.0,
        "close": 105.0,
        "adjusted_close": 105.0,
        "volume": 1000,
    }
    row[field] = value

    records, warnings = market_data_service.MarketDataService._validate_records(
        [row],
        date(2026, 1, 1),
        date(2026, 1, 4),
    )

    assert records == []
    assert any("除外しました" in warning for warning in warnings)
