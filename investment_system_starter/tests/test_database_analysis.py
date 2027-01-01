from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from investment_system.data.database import Base, get_db
from investment_system.data.models import DatasetSnapshotRecord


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
            assert body["saved_records"] == 8
            assert body["decision"]["symbol"] == "TEST"
            results = {item["department"]: item for item in body["decision"]["department_results"]}
            assert results["market"]["metrics"]["observations"] == 30
            assert results["flows"]["metrics"]["net_flow"] == 2_000_000_000
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()



def test_department_runner_preserves_market_and_timeframe_metadata():
    from datetime import datetime, timezone
    from types import SimpleNamespace

    from investment_system.departments.runner import run_department_analysis

    now = datetime(2026, 12, 31, tzinfo=timezone.utc)
    records = [
        {
            "date": f"2026-12-{day:02d}",
            "open": 100 + day,
            "high": 102 + day,
            "low": 99 + day,
            "close": 101 + day,
            "volume": 1000 + day,
        }
        for day in range(1, 31)
    ]
    snapshot = SimpleNamespace(
        id="metadata-runner-test",
        dataset_type="market",
        subject="META-TEST",
        provider="ci-test",
        payload={"records": records},
        warnings=[],
        status="available",
        quality="high",
        fetched_at=now,
        data_as_of=now,
        unit="shares",
        currency="JPY",
        timezone_name="Asia/Tokyo",
        market="JP",
        timeframe="1d",
    )

    result, request = run_department_analysis("market", "META-TEST", [snapshot])

    assert result.symbol == "META-TEST"
    assert request.market == "JP"
    assert request.timeframe == "1d"
    assert request.datasets["market"].market == "JP"
    assert request.datasets["market"].timeframe == "1d"


def test_department_runner_marks_conflicting_market_metadata_as_mixed():
    from datetime import datetime, timezone
    from types import SimpleNamespace

    from investment_system.departments.runner import run_department_analysis

    now = datetime(2026, 12, 31, tzinfo=timezone.utc)

    def snapshot(dataset_type, market, timeframe):
        return SimpleNamespace(
            id=f"metadata-{dataset_type}",
            dataset_type=dataset_type,
            subject=None,
            provider="ci-test",
            payload={"records": [{"date": "2026-12-31", "value": 1.0}]},
            warnings=[],
            status="available",
            quality="high",
            fetched_at=now,
            data_as_of=now,
            unit=None,
            currency=None,
            timezone_name="UTC",
            market=market,
            timeframe=timeframe,
        )

    _, request = run_department_analysis(
        "macro",
        "META-MIXED",
        [snapshot("macro", "JP", "1d"), snapshot("news", "US", "1w")],
    )

    assert request.market == "mixed"
    assert request.timeframe == "mixed"


def test_init_db_adds_market_and_timeframe_to_existing_snapshot_table(monkeypatch):
    from sqlalchemy import create_engine, inspect, text

    import investment_system.data.database as database

    legacy_engine = create_engine("sqlite://")
    with legacy_engine.begin() as connection:
        connection.execute(text(
            "CREATE TABLE dataset_snapshots (id VARCHAR(36) PRIMARY KEY, dataset_type VARCHAR(64))"
        ))
    monkeypatch.setattr(database, "engine", legacy_engine)

    try:
        database.init_db()
        columns = {column["name"] for column in inspect(legacy_engine).get_columns("dataset_snapshots")}
        assert {"market", "timeframe"}.issubset(columns)
    finally:
        legacy_engine.dispose()



def test_department_runner_normalizes_registry_dataset_aliases():
    from datetime import datetime, timezone
    from types import SimpleNamespace

    from investment_system.departments.runner import run_department_analysis

    now = datetime(2026, 12, 31, tzinfo=timezone.utc)

    def snapshot(dataset_type):
        return SimpleNamespace(
            id=f"alias-{dataset_type}",
            dataset_type=dataset_type,
            subject="ALIAS-TEST",
            provider="ci-test",
            payload={"records": [{"date": "2026-12-31", "close": 100.0}]},
            warnings=[],
            status="available",
            quality="high",
            fetched_at=now,
            data_as_of=now,
            unit=None,
            currency=None,
            timezone_name=None,
            market="JP",
            timeframe="1d",
        )

    cases = [
        ("market", "market_ohlcv", "market"),
        ("market", "indices", "market"),
        ("company", "fundamentals", "fundamental"),
        ("flows", "investor_flows", "flows"),
    ]
    for department_id, source_type, expected_key in cases:
        _, request = run_department_analysis(
            department_id, "ALIAS-TEST", [snapshot(source_type)]
        )
        assert expected_key in request.datasets, (source_type, request.datasets.keys())
        assert source_type not in request.datasets


def test_saved_market_structure_dataset_can_be_loaded_into_analysis():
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
        db = TestingSession()
        db.add(DatasetSnapshotRecord(
            dataset_type="futures",
            subject="7203.T",
            provider="manual-test",
            quality="high",
            status="available",
            market="JP",
            payload={"records": [{
                "date": "2026-12-25",
                "contract": "TOYOTA-202703",
                "expiry": "2027-03-12",
                "close": 3000,
                "open_interest": 120,
                "volume": 40,
            }]},
            warnings=[],
        ))
        db.commit()
        db.close()

        with TestClient(app) as client:
            response = client.post(
                "/api/v1/analysis/run-from-db",
                json={"symbol": "7203.T", "datasets": ["futures"]},
            )
            assert response.status_code == 200, response.text
            body = response.json()
            assert body["loaded_datasets"] == ["futures"]
            results = {
                item["department"]: item
                for item in body["decision"]["department_results"]
            }
            assert results["market_structure"]["metrics"]["futures_contracts"][0]["contract"] == "TOYOTA-202703"
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


