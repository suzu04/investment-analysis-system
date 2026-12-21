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
