from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from investment_system.data.database import Base, get_db


def test_saved_market_and_flow_data_can_be_loaded_into_analysis():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as client:
            records = [
                {"date": f"2026-01-{i:02d}", "close": 100 + i, "volume": 1000 + i}
                for i in range(1, 31)
            ]
            saved_market = client.post(
                "/api/v1/data/market",
                json={
                    "symbol": "TEST",
                    "market": "US",
                    "timeframe": "1d",
                    "source": "unit-test",
                    "quality": "high",
                    "status": "available",
                    "payload": {"records": records},
                },
            )
            assert saved_market.status_code == 200

            # The plural API name must map to the shared FlowDataRecord table.
            saved_flows = client.post(
                "/api/v1/data/flows",
                json={
                    "symbol": "TEST",
                    "market": "US",
                    "source": "unit-test",
                    "quality": "high",
                    "status": "available",
                    "payload": {"records": [{"net_flow": 2_000_000_000, "flow_pct": 1.2}]},
                },
            )
            assert saved_flows.status_code == 200

            response = client.post(
                "/api/v1/analysis/run-from-db",
                json={"symbol": "TEST", "datasets": ["market", "flows"]},
            )
            assert response.status_code == 200, response.text
            body = response.json()
            assert body["loaded_datasets"] == ["flows", "market"]
            assert body["saved_records"] == 7
            assert body["decision"]["symbol"] == "TEST"
            results = {item["department"]: item for item in body["decision"]["department_results"]}
            assert results["market"]["metrics"]["observations"] == 30
            assert results["flows"]["metrics"]["net_flow"] == 2_000_000_000
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()
