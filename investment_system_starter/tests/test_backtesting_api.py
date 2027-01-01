from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from investment_system.data.database import Base, get_db


def test_backtesting_run_uses_saved_market_data_and_never_places_orders():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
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
            closes = [100, 99, 98, 97, 98, 99, 100, 101, 102, 101, 100, 99]
            records = [
                {
                    "date": f"2026-01-{index:02d}",
                    "open": close,
                    "high": close - 1 if index == 4 else close + 1,
                    "low": close - 1,
                    "close": close,
                    "adjusted_close": close,
                    "volume": 10000,
                }
                for index, close in enumerate(closes, start=1)
            ]
            saved = client.post(
                "/api/v1/data/market",
                json={
                    "symbol": "BTTEST",
                    "market": "JP",
                    "timeframe": "1d",
                    "source": "test-provider",
                    "quality": "high",
                    "status": "available",
                    "data_as_of": "2026-01-12T00:00:00Z",
                    "payload": {"records": records},
                },
            )
            assert saved.status_code == 200, saved.text
            weekly_saved = client.post(
                "/api/v1/data/market",
                json={
                    "symbol": "BTTEST",
                    "market": "JP",
                    "timeframe": "1wk",
                    "source": "weekly-test-provider",
                    "quality": "high",
                    "status": "available",
                    "data_as_of": "2026-01-12T00:00:00Z",
                    "fetched_at": "2026-01-13T00:00:00Z",
                    "payload": {"records": [
                        {"date": "2026-01-12", "open": 500, "high": 501, "low": 499, "close": 500}
                    ]},
                },
            )
            assert weekly_saved.status_code == 200, weekly_saved.text

            response = client.post(
                "/api/v1/backtesting/run",
                json={
                    "symbol": "BTTEST",
                    "start": "2026-01-01",
                    "end": "2026-01-12",
                    "short_window": 2,
                    "long_window": 3,
                    "initial_capital": 100000,
                    "commission_rate": 0.001,
                    "slippage_rate": 0.0005,
                    "risk_free_rate": 0.02,
                    "lot_size": 100,
                },
            )
            assert response.status_code == 200, response.text
            body = response.json()
            assert body["symbol"] == "BTTEST"
            assert body["data"]["records"] == 11
            assert body["data"]["source"] == "test-provider"
            assert body["metrics"]["final_equity"] > 0
            assert len(body["equity_curve"]) == 11
            assert any("不正なOHLCV行1件" in warning for warning in body["data"]["warnings"])
            assert body["automatic_order_execution"] is False
            assert body["execution_authorized"] is False
            assert body["buy_and_hold"]["shares"] > 0
            assert body["buy_and_hold"]["entry_fee"] > 0
            assert body["buy_and_hold"]["entry_price"] == 100 * 1.0005
            assert body["strategy"]["risk_free_rate"] == 0.02
            assert body["strategy"]["periods_per_year"] == 252
            assert any("ウォームアップ" in item for item in body["limitations"])
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def test_backtesting_run_rejects_insufficient_history():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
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
            records = [
                {
                    "date": f"2026-02-{index:02d}",
                    "open": 100 + index,
                    "close": 100 + index,
                }
                for index in range(1, 4)
            ]
            saved = client.post(
                "/api/v1/data/market",
                json={
                    "symbol": "SHORT",
                    "market": "JP",
                    "timeframe": "1d",
                    "source": "test-provider",
                    "quality": "high",
                    "status": "available",
                    "data_as_of": "2026-02-03T00:00:00Z",
                    "payload": {"records": records},
                },
            )
            assert saved.status_code == 200, saved.text
            response = client.post(
                "/api/v1/backtesting/run",
                json={
                    "symbol": "SHORT",
                    "start": "2026-02-01",
                    "end": "2026-02-03",
                    "short_window": 2,
                    "long_window": 3,
                },
            )
            assert response.status_code == 422
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def test_backtesting_run_rejects_boolean_or_string_numeric_parameters():
    with TestClient(app) as client:
        for field, value in (
            ("initial_capital", True),
            ("commission_rate", "0.001"),
            ("slippage_rate", False),
            ("risk_free_rate", True),
        ):
            response = client.post(
                "/api/v1/backtesting/run",
                json={
                    "symbol": "BTTEST",
                    "start": "2026-01-01",
                    "end": "2026-01-31",
                    field: value,
                },
            )
            assert response.status_code == 422
