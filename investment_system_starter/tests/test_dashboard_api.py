from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from investment_system.data.database import Base, get_db
from investment_system.data.models import AnalysisRecord, MarketDataRecord


def test_dashboard_overview_exposes_data_health_and_integrated_decisions():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        db = testing_session()
        db.add(MarketDataRecord(
            symbol="7203.T", market="JP", timeframe="1d",
            source="test-provider", quality="high", status="available",
            data_as_of=datetime(2026, 12, 18, tzinfo=timezone.utc),
            payload={"records": [
                {"date": "2026-12-17", "close": 2990},
                {"date": "2026-12-18", "close": 3000},
            ]},
            warnings=[],
        ))
        # 2つ目のsnapshotには既存日付1件と新規日付1件を含める。
        # Dashboardの観測件数はsnapshot内の延べ件数ではなく、重複除外後の3件になる。
        db.add(MarketDataRecord(
            symbol="7203.T", market="JP", timeframe="1d",
            source="test-provider", quality="high", status="available",
            data_as_of=datetime(2026, 12, 19, tzinfo=timezone.utc),
            payload={"records": [
                {"date": "2026-12-18", "close": 3000},
                {"date": "2026-12-19", "close": 3010},
            ]},
            warnings=[],
        ))
        db.add(AnalysisRecord(
            symbol="7203.T", department="integrated", signal="bullish",
            score=0.45, confidence=0.72,
            payload={"signal": "bullish", "score": 0.45, "confidence": 0.72},
        ))
        db.commit()
        db.close()

        with TestClient(app) as client:
            response = client.get("/api/v1/dashboard/overview")
            assert response.status_code == 200, response.text
            body = response.json()
            assert body["latest_data"]["market"]["symbol"] == "7203.T"
            assert body["latest_data"]["market"]["status"] == "available"
            assert body["latest_data"]["market"]["freshness_max_age_days"] == 7
            assert body["latest_data"]["market"]["freshness_age_days"] is not None
            assert body["dataset_snapshot_counts"]["market"] == 2
            assert body["dataset_observation_counts"]["market"] == 3
            assert body["dataset_record_counts"]["market"] == 3
            assert body["recent_integrated_decisions"][0]["signal"] == "bullish"
            assert body["connections"]["integrated_decision_to_portfolio_plan"] is True
            assert body["connections"]["portfolio_plan_to_order_execution"] is False
            assert body["automatic_order_execution"] is False
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()
