from fastapi.testclient import TestClient
from app.main import app
from investment_system.portfolio.allocator import equal_weight
from investment_system.backtesting.metrics import max_drawdown

client = TestClient(app)

def test_health():
    assert client.get("/health").json()["status"] == "ok"

def test_modules():
    assert "integrated_decision" in client.get("/api/v1/system/modules").json()["modules"]

def test_demo_analysis():
    response = client.post("/api/v1/analysis/demo", json={"symbol": "7203"})
    assert response.status_code == 200
    assert response.json()["symbol"] == "7203"

def test_equal_weight():
    assert equal_weight(["A", "B"]) == {"A": 0.5, "B": 0.5}

def test_max_drawdown():
    assert max_drawdown([0.1, -0.2]) < 0



def test_portfolio_risk_endpoint_is_registered():
    schema = client.get("/openapi.json")
    assert schema.status_code == 200
    assert "/api/v1/portfolio/risk" in schema.json()["paths"]
    response = client.post("/api/v1/portfolio/risk", json={
        "symbols": ["7203.T"],
        "portfolio_value": 1_000_000,
        "holdings": {"7203.T": 100},
    })
    # 404 means the route itself is missing; 409/400 are valid business/data guards
    # when the isolated test database has no fresh market history.
    assert response.status_code != 404, response.text
