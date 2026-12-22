from datetime import date, datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.routes as routes
from app.main import app
from investment_system.data.database import Base, get_db
from investment_system.data.models import FlowDataRecord


def test_jpx_weekly_flow_fetch_is_saved_as_market_wide_and_used_in_analysis(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    today = datetime.now(timezone.utc).date()
    period_start = today - timedelta(days=4)
    fake = {
        "source": "jpx_official_investor_type_weekly",
        "url": "https://www.jpx.co.jp/sample.xlsx",
        "period_start": period_start,
        "period_end": today,
        "records": [{
            "period_start": period_start.isoformat(),
            "period_end": today.isoformat(),
            "market_segment": "prime",
            "unit": "JPY",
            "foreign_investors_net_yen": 1_500_000_000_000,
            "individuals_net_yen": -300_000_000_000,
            "investment_trusts_net_yen": 200_000_000_000,
            "trust_banks_net_yen": 100_000_000_000,
            "business_corporations_net_yen": 50_000_000_000,
        }],
        "warnings": ["market-wide data"],
    }
    monkeypatch.setattr(routes, "fetch_latest_weekly", lambda: fake)
    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as client:
            response = client.post("/api/v1/data/fetch/flows/jpx")
            assert response.status_code == 200, response.text
            body = response.json()
            assert body["scope"] == "japan_equity_market_wide"
            assert body["records"] == 1

            db = testing_session()
            saved = db.query(FlowDataRecord).one()
            assert saved.symbol is None
            assert saved.market == "JP"
            assert saved.source == "jpx_official_investor_type_weekly"
            assert saved.payload["scope"] == "japan_equity_market_wide"
            db.close()

            analysis = client.post(
                "/api/v1/analysis/run-from-db",
                json={"symbol": "7203.T", "market": "JP", "datasets": ["flows"]},
            )
            assert analysis.status_code == 200, analysis.text
            result = analysis.json()
            assert "flows" in result["loaded_datasets"]
            flow_result = next(
                item for item in result["decision"]["department_results"]
                if item["department"] == "flows"
            )
            assert flow_result["signal"] in ("bullish", "neutral", "bearish")
            assert "市場全体" in flow_result["summary"]
            assert flow_result["confidence"] <= 0.45
            assert flow_result["metrics"]["foreign_investors_net_yen"] == 1_500_000_000_000
            assert "海外投資家純売買=15000.0億円" in flow_result["evidence"]
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()
