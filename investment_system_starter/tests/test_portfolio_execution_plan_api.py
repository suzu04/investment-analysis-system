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


def test_portfolio_risk_api_calculates_realized_volatility_from_shared_database():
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
            records = []
            prices = [100, 101, 100, 102, 101, 103, 102, 104, 103, 105,
                      104, 106, 105, 107, 106, 108, 107, 109, 108, 110,
                      109, 111, 110, 112, 111]
            for index, close in enumerate(prices, start=1):
                records.append({
                    "date": f"2026-01-{index:02d}", "open": close,
                    "high": close + 1, "low": close - 1, "close": close,
                })
            saved = client.post("/api/v1/data/market", json={
                "symbol": "RISK-API", "market": "JP", "timeframe": "1d",
                "source": "test-provider", "quality": "high", "status": "available",
                "data_as_of": "2026-01-25T00:00:00Z",
                "payload": {"records": records},
            })
            assert saved.status_code == 200, saved.text

            response = client.post("/api/v1/portfolio/risk", json={
                "symbols": ["RISK-API"], "portfolio_value": 100_000,
                "holdings": {"RISK-API": 100},
            })
            assert response.status_code == 200, response.text
            body = response.json()
            assert body["portfolio_annualized_volatility"] > 0
            assert body["observations"] == 24
            assert body["cash_weight"] == 1 - body["invested_weight"]
            assert body["automatic_order_execution"] is False
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def test_portfolio_risk_uses_one_common_valuation_date_for_all_holdings():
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
            for symbol, last_day, multiplier in [("RISK-A", 25, 1), ("RISK-B", 24, 2)]:
                records = []
                for day in range(1, last_day + 1):
                    close = (100 + day + (day % 3)) * multiplier
                    records.append({
                        "date": f"2026-01-{day:02d}", "open": close,
                        "high": close + 1, "low": close - 1, "close": close,
                    })
                saved = client.post("/api/v1/data/market", json={
                    "symbol": symbol, "market": "JP", "timeframe": "1d",
                    "source": "test-provider", "quality": "high", "status": "available",
                    "data_as_of": f"2026-01-{last_day:02d}T00:00:00Z",
                    "payload": {"records": records},
                })
                assert saved.status_code == 200, saved.text

            response = client.post("/api/v1/portfolio/risk", json={
                "symbols": ["RISK-A", "RISK-B"], "portfolio_value": 100_000,
                "holdings": {"RISK-A": 100, "RISK-B": 100},
            })
            assert response.status_code == 200, response.text
            body = response.json()
            assert body["valuation_date"] == "2026-01-24"
            assert body["data_quality"]["RISK-A"]["price_date"] == "2026-01-24"
            assert body["data_quality"]["RISK-B"]["price_date"] == "2026-01-24"
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()
