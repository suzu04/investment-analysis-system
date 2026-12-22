import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_risk_api_never_authorizes_execution():
    response = client.post(
        "/api/v1/risk/assess",
        json={"symbol": "TEST", "proposed_weight": 0.15},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["approved_for_review"] is False
    assert body["flags"]
    assert body["execution_authorized"] is False


def test_portfolio_api_reports_cash_and_respects_cap():
    response = client.post(
        "/api/v1/portfolio/allocate",
        json={"symbols": ["AAA", "BBB", "CCC"], "max_weight": 0.2},
    )
    assert response.status_code == 200
    body = response.json()
    assert max(body["weights"].values()) <= 0.2
    assert body["invested_weight"] == 0.6
    assert body["cash_weight"] == 0.4


def test_backtest_api_returns_metrics():
    response = client.post(
        "/api/v1/backtesting/metrics",
        json={"returns": [0.1, -0.2, 0.05]},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["observations"] == 3
    assert body["total_return"] < 0
    assert body["max_drawdown"] == pytest.approx(-0.2)


def test_backtest_api_rejects_invalid_returns():
    response = client.post(
        "/api/v1/backtesting/metrics",
        json={"returns": [0.1, -1.2]},
    )
    assert response.status_code == 400


def test_risk_api_accepts_distinct_asset_and_portfolio_volatility():
    response = client.post(
        "/api/v1/risk/assess",
        json={
            "symbol": "TEST",
            "proposed_weight": 0.05,
            "annualized_volatility": 0.15,
            "portfolio_annualized_volatility": 0.25,
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["approved_for_review"] is False
    assert any("ポートフォリオ全体" in flag for flag in body["flags"])
    assert body["metrics"]["max_asset_volatility"] == 0.20
    assert body["execution_authorized"] is False
