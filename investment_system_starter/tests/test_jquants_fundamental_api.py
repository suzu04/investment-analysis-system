from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.routes as routes
from app.main import app
from investment_system.data.database import Base, get_db
from investment_system.data.models import FundamentalDataRecord
from investment_system.data.providers.jquants_fundamental import JQuantsDataError


def _database():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    return engine, factory, override_get_db


def test_jquants_fundamental_route_saves_shared_dataset(monkeypatch):
    engine, factory, override = _database()
    fake = {
        "symbol": "7203.T",
        "code": "72030",
        "source": "jquants_api_v2",
        "quality": "medium",
        "status": "available",
        "data_as_of": "2026-05-10",
        "records": [{"DiscDate": "2026-05-10"}],
        "latest": {
            "disclosure_date": "2026-05-10",
            "period_type": "FY",
            "revenue": 1200.0,
            "operating_profit": 150.0,
            "net_income": 100.0,
            "revenue_growth": 0.2,
            "earnings_growth": 0.5,
            "roe": 0.12,
            "eps": 100.5,
            "equity_ratio": 0.5,
            "comparison_basis": "same_period_type_previous_fiscal_year_cumulative",
        },
        "warnings": ["Free plan delay warning"],
    }
    monkeypatch.setattr(routes, "fetch_latest_financials", lambda **kwargs: fake)
    app.dependency_overrides[get_db] = override
    try:
        with TestClient(app) as client:
            response = client.post("/api/v1/data/fetch/fundamental/jquants")
            assert response.status_code == 200, response.text
            body = response.json()
            assert body["symbol"] == "7203.T"
            assert body["code"] == "72030"
            assert body["raw_record_count"] == 1
            assert body["dataset"]["source"] == "jquants_api_v2"
            assert body["dataset"]["quality"] == "medium"

            db = factory()
            saved = db.query(FundamentalDataRecord).one()
            assert saved.symbol == "7203.T"
            assert saved.data_as_of.date().isoformat() == "2026-05-10"
            assert saved.payload["records"][0]["revenue_growth"] == 0.2
            assert saved.warnings == ["Free plan delay warning"]
            db.close()
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def test_jquants_route_reports_missing_api_key_as_service_unavailable(monkeypatch):
    engine, _, override = _database()

    def missing_key(**kwargs):
        raise JQuantsDataError("JQUANTS_API_KEYが未設定です。")

    monkeypatch.setattr(routes, "fetch_latest_financials", missing_key)
    app.dependency_overrides[get_db] = override
    try:
        with TestClient(app) as client:
            response = client.post("/api/v1/data/fetch/fundamental/jquants")
            assert response.status_code == 503
            assert "未設定" in response.json()["detail"]
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()
