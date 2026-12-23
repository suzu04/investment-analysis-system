from datetime import date
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from investment_system.data.database import Base, get_db


def test_backtesting_run_uses_saved_market_snapshot_and_never_places_orders():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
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
            closes = [100, 99, 98, 97, 98, 99, 100, 101, 102, 101, 100, 99]
            records = []
            for i, close in enumerate(closes, start=1):
                records.append({
                    "date": f"2026-01-{i:02d}", "open": close,
                    "high": close + 1, "low": close - 1, "close": close,
                    "adjusted_close": close, "volume": 10000,
                })
            saved = client.post("/api/v1/data/market", json={
                "symbol": "BTTEST", "market": "JP", "timeframe": "1d",
                "source": "test-provider", "quality": "high", "status": "available",
                "data_as_of": "2026-01-12T00:00:00Z", "payload": {"records": records},
            })
            assert saved.status_code == 200, saved.text

            response = client.post("/api/v1/backtesting/run", json={
                "symbol": "BTTEST", "start": "2026-01-01", "end": "2026-01-12",
                "short_window": 2, "long_window": 3,
                "initial_capital": 100000, "commission_rate": 0,
                "slippage_rate": 0, "lot_size": 100,
            })
            assert response.status_code == 200, response.text
            body = response.json()
            assert body["symbol"] == "BTTEST"
            assert body["data"]["records"] == 12
            assert body["metrics"]["final_equity"] > 0
            assert len(body["equity_curve"]) == 12
            assert body["automatic_order_execution"] is False
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def test_backtest_merges_older_snapshot_to_fill_history_and_uses_newer_overlap():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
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
            older_rows = [
                {"date": f"2026-02-{day:02d}", "open": 100 + day, "high": 102 + day,
                 "low": 99 + day, "close": 101 + day}
                for day in range(1, 7)
            ]
            newer_rows = [
                {"date": f"2026-02-{day:02d}", "open": 200 + day, "high": 202 + day,
                 "low": 199 + day, "close": 201 + day}
                for day in range(5, 9)
            ]
            # Snapshot基準日を超える行は、要求期間内でも採用しない。
            newer_rows.append({
                "date": "2026-02-10", "open": 210, "high": 212,
                "low": 209, "close": 211,
            })
            first = client.post("/api/v1/data/market", json={
                "symbol": "BT-MERGE", "market": "JP", "timeframe": "1d",
                "source": "older", "quality": "low", "status": "partial",
                "data_as_of": "2026-02-06T00:00:00Z",
                "fetched_at": "2026-02-06T01:00:00Z",
                "payload": {"records": older_rows},
            })
            second = client.post("/api/v1/data/market", json={
                "symbol": "BT-MERGE", "market": "JP", "timeframe": "1d",
                "source": "newer", "quality": "high", "status": "available",
                "data_as_of": "2026-02-08T00:00:00Z",
                "fetched_at": "2026-02-08T01:00:00Z",
                "payload": {"records": newer_rows},
            })
            assert first.status_code == 200, first.text
            assert second.status_code == 200, second.text

            response = client.post("/api/v1/backtesting/run", json={
                "symbol": "BT-MERGE", "start": "2026-02-01", "end": "2026-02-10",
                "short_window": 2, "long_window": 3, "initial_capital": 100000,
                "commission_rate": 0, "slippage_rate": 0, "lot_size": 100,
            })
            assert response.status_code == 200, response.text
            body = response.json()
            assert body["data"]["records"] == 8
            # 重複する5・6日は新しいsnapshotの価格を採用する。
            assert body["equity_curve"][4]["close"] == 206
            assert body["equity_curve"][5]["close"] == 207
            assert any("snapshotを統合" in warning for warning in body["data"]["warnings"])
            assert any("不正な価格行" in warning for warning in body["data"]["warnings"])
            assert body["data"]["quality"] == "low"
            assert body["data"]["status"] == "partial"
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()
