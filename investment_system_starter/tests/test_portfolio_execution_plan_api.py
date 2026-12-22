from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from investment_system.data.database import Base, get_db
from investment_system.data.models import AnalysisRecord


def test_portfolio_execution_plan_uses_latest_analysis_and_market_data():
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
        with TestClient(app) as client:
            saved = client.post("/api/v1/data/market", json={
                "symbol": "PLAN1", "market": "JP", "timeframe": "1d",
                "source": "test-provider", "quality": "high", "status": "available",
                "data_as_of": "2026-01-02T00:00:00Z",
                "payload": {"records": [
                    {"date": "2026-01-01", "open": 1000, "high": 1010, "low": 990, "close": 1000},
                    {"date": "2026-01-02", "open": 1100, "high": 1110, "low": 1090, "close": 1100},
                ]},
            })
            assert saved.status_code == 200, saved.text

            db = testing_session()
            db.add(AnalysisRecord(
                symbol="PLAN1", department="integrated", signal="bullish",
                score=0.8, confidence=0.9,
                payload={"signal": "bullish", "score": 0.8, "confidence": 0.9},
            ))
            db.commit()
            db.close()

            response = client.post("/api/v1/portfolio/execution-plan", json={
                "symbols": ["plan1"], "portfolio_value": 1_100_000,
                "max_weight": 0.10, "lot_size": 100, "holdings": {},
            })
            assert response.status_code == 200, response.text
            body = response.json()
            assert body["positions"][0]["symbol"] == "PLAN1"
            assert body["positions"][0]["price"] == 1100
            assert body["positions"][0]["target_weight"] == 0.10
            assert body["automatic_order_execution"] is False
            assert body["execution_authorized"] is False
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()



def test_execution_plan_requires_integrated_analysis_history():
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
        with TestClient(app) as client:
            saved = client.post("/api/v1/data/market", json={
                "symbol": "NOANALYSIS", "market": "JP", "timeframe": "1d",
                "source": "test-provider", "quality": "high", "status": "available",
                "data_as_of": "2026-01-02T00:00:00Z",
                "payload": {"records": [{"date": "2026-01-02", "open": 100, "high": 101, "low": 99, "close": 100}]},
            })
            assert saved.status_code == 200, saved.text
            response = client.post("/api/v1/portfolio/execution-plan", json={
                "symbols": ["NOANALYSIS"], "portfolio_value": 100000,
                "holdings": {"NOANALYSIS": 100},
            })
            assert response.status_code == 404
            assert "統合分析履歴" in response.json()["detail"]
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def test_portfolio_plan_rejects_analysis_and_market_snapshot_date_mismatch():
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
        with TestClient(app) as client:
            saved = client.post("/api/v1/data/market", json={
                "symbol": "STALE-DECISION", "market": "JP", "timeframe": "1d",
                "source": "test-provider", "quality": "high", "status": "available",
                "data_as_of": "2026-01-02T00:00:00Z",
                "payload": {"records": [
                    {"date": "2026-01-02", "open": 100, "high": 101, "low": 99, "close": 100},
                ]},
            })
            assert saved.status_code == 200, saved.text

            db = testing_session()
            db.add(AnalysisRecord(
                symbol="STALE-DECISION", department="integrated", signal="bullish",
                score=0.8, confidence=0.9,
                payload={
                    "signal": "bullish", "score": 0.8, "confidence": 0.9,
                    "department_results": [{
                        "department": "market",
                        "data_as_of": "2026-01-01T00:00:00+00:00",
                    }],
                },
            ))
            db.commit()
            db.close()

            response = client.post("/api/v1/portfolio/execution-plan", json={
                "symbols": ["STALE-DECISION"], "portfolio_value": 100_000,
                "holdings": {},
            })
            assert response.status_code == 409
            assert "基準日が一致しません" in response.json()["detail"]
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def test_portfolio_plan_rejects_stale_market_snapshot():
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
        with TestClient(app) as client:
            saved = client.post("/api/v1/data/market", json={
                "symbol": "STALE-MARKET", "market": "JP", "timeframe": "1d",
                "source": "test-provider", "quality": "high", "status": "stale",
                "data_as_of": "2026-01-02T00:00:00Z",
                "payload": {"records": [
                    {"date": "2026-01-02", "open": 100, "high": 101, "low": 99, "close": 100},
                ]},
            })
            assert saved.status_code == 200, saved.text

            db = testing_session()
            db.add(AnalysisRecord(
                symbol="STALE-MARKET", department="integrated", signal="bullish",
                score=0.8, confidence=0.9,
                payload={"signal": "bullish", "score": 0.8, "confidence": 0.9},
            ))
            db.commit()
            db.close()

            response = client.post("/api/v1/portfolio/execution-plan", json={
                "symbols": ["STALE-MARKET"], "portfolio_value": 100_000,
                "holdings": {},
            })
            assert response.status_code == 409
            assert "市場データの状態" in response.json()["detail"]
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()
