from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app.main import app
from investment_system.data.services import fundamental_data_service


class FakeFundamentalProvider:
    def fetch_fundamentals(self, symbol):
        assert symbol == "7203.T"
        return {
            "record": {
                "symbol": symbol,
                "date": "2026-09-30",
                "revenue_growth": 0.08,
                "earnings_growth": 0.12,
                "roe": 0.09,
                "pe": 11.5,
                "pb": 1.1,
                "debt_to_equity": 0.8,
            },
            "data_as_of": datetime(2026, 9, 30, tzinfo=timezone.utc),
            "currency": "JPY",
            "warnings": ["一部項目は未取得です。"],
            "is_partial": True,
        }


@pytest.fixture()
def client():
    with TestClient(app) as test_client:
        yield test_client


def test_fundamental_fetch_persists_shared_snapshot(client, monkeypatch):
    monkeypatch.setattr(
        fundamental_data_service,
        "get_fundamental_provider",
        lambda name: FakeFundamentalProvider(),
    )
    response = client.post(
        "/api/v1/data/fetch/fundamental",
        json={"symbol": "7203.T", "market": "JP", "provider": "yahoo_finance"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["saved_records"] == 1
    assert body["dataset"]["source"] == "yahoo_finance:fundamental"
    assert body["dataset"]["status"] == "partial"
    assert body["dataset"]["payload"]["records"][0]["roe"] == 0.09

    shared = client.get(
        "/api/v1/datasets",
        params={"dataset_type": "fundamental", "subject": "7203.T"},
    )
    assert shared.status_code == 200
    assert shared.json()["count"] == 1
    assert shared.json()["results"][0]["provider"] == "yahoo_finance:fundamental"


def test_fundamental_fetch_rejects_unknown_provider(client):
    response = client.post(
        "/api/v1/data/fetch/fundamental",
        json={"symbol": "7203.T", "market": "JP", "provider": "unknown_provider"},
    )
    assert response.status_code == 400


def test_yahoo_fundamental_provider_normalizes_yahoo_fields(monkeypatch):
    import sys
    from datetime import datetime, timezone
    from types import SimpleNamespace

    from investment_system.data.providers.yahoo_fundamentals import YahooFinanceFundamentalProvider

    period_end = int(datetime(2026, 9, 30, tzinfo=timezone.utc).timestamp())
    quote_time = int(datetime(2026, 12, 30, tzinfo=timezone.utc).timestamp())
    fake_info = {
        "revenueGrowth": 0.10,
        "earningsGrowth": 0.15,
        "returnOnEquity": 0.09,
        "trailingPE": 12.0,
        "priceToBook": 1.2,
        "debtToEquity": 80.0,
        "mostRecentQuarter": period_end,
        "regularMarketTime": quote_time,
        "financialCurrency": "JPY",
    }
    monkeypatch.setitem(
        sys.modules,
        "yfinance",
        SimpleNamespace(Ticker=lambda symbol: SimpleNamespace(info=fake_info)),
    )

    result = YahooFinanceFundamentalProvider().fetch_fundamentals("7203.T")
    record = result["record"]
    assert record["revenue_growth"] == 0.10
    assert record["earnings_growth"] == 0.15
    assert record["roe"] == 0.09
    assert record["pe"] == 12.0
    assert record["pb"] == 1.2
    assert record["debt_to_equity"] == 0.8
    assert record["date"] == "2026-09-30"
    assert record["valuation_as_of"] == "2026-12-30"
    assert result["currency"] == "JPY"
    assert result["is_partial"] is False


def test_yahoo_fundamental_provider_marks_missing_metrics_partial(monkeypatch):
    import sys
    from datetime import datetime, timezone
    from types import SimpleNamespace

    from investment_system.data.providers.yahoo_fundamentals import YahooFinanceFundamentalProvider

    period_end = int(datetime(2026, 9, 30, tzinfo=timezone.utc).timestamp())
    fake_info = {
        "trailingPE": 12.0,
        "mostRecentQuarter": period_end,
        "regularMarketTime": period_end,
        "financialCurrency": "JPY",
    }
    monkeypatch.setitem(
        sys.modules,
        "yfinance",
        SimpleNamespace(Ticker=lambda symbol: SimpleNamespace(info=fake_info)),
    )

    result = YahooFinanceFundamentalProvider().fetch_fundamentals("7203.T")
    assert result["record"]["pe"] == 12.0
    assert "roe" not in result["record"]
    assert result["is_partial"] is True
    assert any("returnOnEquity" in warning for warning in result["warnings"])


def test_fundamental_fetch_rejects_blank_symbol(client):
    response = client.post(
        "/api/v1/data/fetch/fundamental",
        json={"symbol": " ", "market": "JP"},
    )
    assert response.status_code == 422
