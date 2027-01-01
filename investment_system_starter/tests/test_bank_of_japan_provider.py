from datetime import datetime, timezone

import pytest

from investment_system.data.providers.bank_of_japan import BankOfJapanProvider


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


def test_boj_provider_maps_series_observations(monkeypatch):
    payload = {
        "STATUS": 200,
        "DATE": "2027-01-01T10:00:00+09:00",
        "NEXTPOSITION": None,
        "RESULTSET": [{
            "SERIES_CODE": "TEST_RATE",
            "NAME_OF_TIME_SERIES_J": "テスト金利",
            "UNIT_J": "%",
            "FREQUENCY": "MONTHLY",
            "CATEGORY_J": "金利",
            "LAST_UPDATE": 20261230,
            "VALUES": {"SURVEY_DATES": [202610, 202611], "VALUES": [0.5, 0.75]},
        }],
    }
    captured = {}

    def fake_get(url, params, timeout, headers):
        captured.update(params)
        return FakeResponse(payload)

    monkeypatch.setattr(
        "investment_system.data.providers.bank_of_japan.requests.get", fake_get
    )
    result = BankOfJapanProvider().fetch_series(
        db_name="fm01",
        series_codes=["TEST_RATE"],
        frequency="M",
        start_period="202610",
        end_period="202611",
    )

    assert captured["db"] == "FM01"
    assert captured["code"] == "TEST_RATE"
    assert result["records"] == [
        {
            "date": "2026-10-01",
            "period": "202610",
            "value": 0.5,
            "series_code": "TEST_RATE",
            "series_name": "テスト金利",
            "unit": "%",
            "frequency": "MONTHLY",
        },
        {
            "date": "2026-11-01",
            "period": "202611",
            "value": 0.75,
            "series_code": "TEST_RATE",
            "series_name": "テスト金利",
            "unit": "%",
            "frequency": "MONTHLY",
        },
    ]
    assert result["data_as_of"] == datetime(2026, 11, 1, tzinfo=timezone.utc)


def test_boj_provider_rejects_invalid_period_and_duplicate_codes():
    provider = BankOfJapanProvider()
    with pytest.raises(ValueError, match="形式"):
        provider.fetch_series(
            db_name="FM01", series_codes=["A"], frequency="M",
            start_period="2026-01", end_period="202612",
        )
    with pytest.raises(ValueError, match="重複"):
        provider.fetch_series(
            db_name="FM01", series_codes=["A", "A"], frequency="M",
            start_period="202601", end_period="202612",
        )


def test_boj_provider_rejects_truncated_result(monkeypatch):
    payload = {
        "STATUS": 200,
        "NEXTPOSITION": 2,
        "RESULTSET": [],
    }
    monkeypatch.setattr(
        "investment_system.data.providers.bank_of_japan.requests.get",
        lambda *args, **kwargs: FakeResponse(payload),
    )
    with pytest.raises(ValueError, match="取得上限"):
        BankOfJapanProvider().fetch_series(
            db_name="FM01", series_codes=["A"], frequency="M",
            start_period="202601", end_period="202612",
        )


def test_macro_fetch_api_returns_saved_dataset(monkeypatch):
    from datetime import datetime, timezone
    from types import SimpleNamespace

    from fastapi.testclient import TestClient
    from app.main import app
    from app.routes import MacroDataService

    saved = SimpleNamespace(
        id="macro-api-test-id",
        shared_dataset_id="macro-shared-test-id",
        symbol=None,
        market="JP",
        timeframe="M",
        unit="series_specific",
        currency=None,
        timezone_name="Asia/Tokyo",
        data_as_of=datetime(2026, 11, 1, tzinfo=timezone.utc),
        fetched_at=datetime(2027, 1, 1, tzinfo=timezone.utc),
        source="bank_of_japan:timeseries_api",
        quality="high",
        status="available",
        payload={"records": [{"date": "2026-11-01", "value": 0.75}]},
        warnings=[],
    )
    monkeypatch.setattr(
        MacroDataService,
        "fetch_and_store",
        lambda self, **kwargs: (saved, ["test warning"]),
    )

    with TestClient(app) as client:
        response = client.post("/api/v1/data/fetch/macro", json={
            "db_name": "FM01",
            "series_codes": ["TEST_RATE"],
            "frequency": "M",
            "start_period": "202610",
            "end_period": "202611",
        })
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["dataset"]["source"] == "bank_of_japan:timeseries_api"
        assert body["saved_records"] == 1
        assert body["warnings"] == ["test warning"]


def test_boj_provider_accepts_daily_eight_digit_period(monkeypatch):
    payload = {
        "STATUS": 200,
        "DATE": "2027-01-01T10:00:00+09:00",
        "NEXTPOSITION": None,
        "RESULTSET": [{
            "SERIES_CODE": "FXERD05",
            "NAME_OF_TIME_SERIES_J": "東京市場 ドル・円 スポット 中心相場",
            "UNIT_J": "￥／＄",
            "FREQUENCY": "DAILY",
            "CATEGORY_J": "為替",
            "LAST_UPDATE": 20261228,
            "VALUES": {
                "SURVEY_DATES": [20261225, 20261228],
                "VALUES": [156.2, 156.8],
            },
        }],
    }
    captured = {}

    def fake_get(url, params, timeout, headers):
        captured.update(params)
        return FakeResponse(payload)

    monkeypatch.setattr(
        "investment_system.data.providers.bank_of_japan.requests.get", fake_get
    )
    result = BankOfJapanProvider().fetch_series(
        db_name="FM08",
        series_codes=["FXERD05"],
        frequency="D",
        start_period="20261225",
        end_period="20261228",
    )

    assert captured["startDate"] == "20261225"
    assert captured["endDate"] == "20261228"
    assert [row["date"] for row in result["records"]] == [
        "2026-12-25", "2026-12-28"
    ]
