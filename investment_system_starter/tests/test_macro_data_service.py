from datetime import datetime, timezone
from types import SimpleNamespace

from investment_system.data.services import macro_data_service as module


def test_macro_service_merges_latest_snapshots_across_boj_databases(monkeypatch):
    old = SimpleNamespace(
        payload={
            "db_names": ["FM01"],
            "db_snapshots": {
                "FM01": {
                    "frequency": "D",
                    "api_date": "2027-01-01",
                    "records": [{
                        "date": "2026-12-28", "period": "20261228",
                        "value": 1.477, "series_code": "STRDCLUCON",
                    }],
                    "series": [{"series_code": "STRDCLUCON", "name": "call rate"}],
                }
            },
            "records": [{
                "date": "2026-12-28", "period": "20261228",
                "value": 1.477, "series_code": "STRDCLUCON", "db_name": "FM01",
            }],
            "series": [{"series_code": "STRDCLUCON", "name": "call rate", "db_name": "FM01"}],
        },
        fetched_at=datetime(2027, 1, 1, tzinfo=timezone.utc),
    )
    captured = {}

    class FakeProvider:
        name = "bank_of_japan"

        def fetch_series(self, **kwargs):
            return {
                "records": [{
                    "date": "2026-12-01", "period": "202612",
                    "value": 3.2, "series_code": "MAM1YAM2M2MO",
                }],
                "series": [{"series_code": "MAM1YAM2M2MO", "name": "M2 yoy"}],
                "data_as_of": datetime(2026, 12, 1, tzinfo=timezone.utc),
                "api_date": "2027-01-01",
                "warnings": ["official"],
            }

    class FakeDataService:
        def __init__(self, session):
            pass

        def search_dataset(self, **kwargs):
            return [old]

        def save_dataset(self, *, dataset, record):
            captured.update(dataset=dataset, record=record)
            return SimpleNamespace(payload=record["payload"])

    monkeypatch.setattr(module, "BankOfJapanProvider", FakeProvider)
    monkeypatch.setattr(module, "DataService", FakeDataService)

    saved, warnings = module.MacroDataService(object()).fetch_and_store(
        db_name="MD02",
        series_codes=["MAM1YAM2M2MO"],
        frequency="M",
        start_period="202501",
        end_period="202612",
    )

    payload = saved.payload
    assert captured["dataset"] == "macro"
    assert payload["db_names"] == ["FM01", "MD02"]
    assert {row["series_code"] for row in payload["records"]} == {
        "STRDCLUCON", "MAM1YAM2M2MO",
    }
    assert all("db_name" in row for row in payload["records"])
    assert captured["record"]["timeframe"] == "MIXED"
    assert "複数の日本銀行統計DB" in warnings[-1]


def test_macro_service_replaces_same_database_without_dropping_other_databases(monkeypatch):
    old_fm01 = SimpleNamespace(
        payload={"db_name": "FM01", "records": [{"date": "2026-12-28", "series_code": "STRDCLUCON", "value": 1.4}], "series": []},
        fetched_at=datetime(2027, 1, 1, tzinfo=timezone.utc),
    )
    old_md02 = SimpleNamespace(
        payload={"db_name": "MD02", "records": [{"date": "2026-12-01", "series_code": "MAM1YAM2M2MO", "value": 3.1}], "series": []},
        fetched_at=datetime(2027, 1, 1, tzinfo=timezone.utc),
    )
    captured = {}

    class FakeProvider:
        name = "bank_of_japan"

        def fetch_series(self, **kwargs):
            return {
                "records": [{"date": "2026-12-29", "series_code": "STRDCLUCON", "value": 1.5}],
                "series": [],
                "data_as_of": datetime(2026, 12, 29, tzinfo=timezone.utc),
                "api_date": "2027-01-01",
                "warnings": [],
            }

    class FakeDataService:
        def __init__(self, session):
            pass

        def search_dataset(self, **kwargs):
            return [old_fm01, old_md02]

        def save_dataset(self, *, dataset, record):
            captured.update(record)
            return SimpleNamespace(payload=record["payload"])

    monkeypatch.setattr(module, "BankOfJapanProvider", FakeProvider)
    monkeypatch.setattr(module, "DataService", FakeDataService)

    module.MacroDataService(object()).fetch_and_store(
        db_name="FM01", series_codes=["STRDCLUCON"], frequency="D",
        start_period="20261201", end_period="20261231",
    )

    rows = captured["payload"]["records"]
    assert captured["payload"]["db_names"] == ["FM01", "MD02"]
    assert len([row for row in rows if row["series_code"] == "STRDCLUCON"]) == 1
    assert next(row for row in rows if row["series_code"] == "STRDCLUCON")["value"] == 1.5
    assert any(row["series_code"] == "MAM1YAM2M2MO" for row in rows)
