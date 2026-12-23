from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app.main import app


def test_boj_macro_fetch_saves_and_loads_into_integrated_analysis(monkeypatch):
    import app.routes as routes

    observed_at = datetime.now(timezone.utc).replace(microsecond=0)
    record = {
        "policy_rate_level": 0.6,
        "policy_rate_change": 0.1,
        "usd_jpy": 153.0,
        "fx_change_pct": 2.0,
        "producer_price_inflation": 2.3,
        "money_supply_growth_pct": 1.4,
        "observation_dates": {
            "policy_rate": observed_at.date().isoformat(),
            "usd_jpy": observed_at.date().isoformat(),
            "producer_price_inflation": observed_at.date().isoformat(),
            "money_supply_growth_pct": observed_at.date().isoformat(),
        },
    }
    monkeypatch.setattr(
        routes,
        "fetch_latest_macro",
        lambda: {
            "source": "boj_time_series_api",
            "data_as_of": observed_at,
            "records": [record],
            "warnings": ["official source test"],
            "series_count": 4,
            "observation_dates": record["observation_dates"],
        },
    )

    with TestClient(app) as client:
        fetched = client.post("/api/v1/data/fetch/macro/boj")
        assert fetched.status_code == 200, fetched.text
        body = fetched.json()
        assert body["records"] == 1
        assert body["series_count"] == 4
        assert body["dataset"]["source"] == "boj_time_series_api"

        analyzed = client.post(
            "/api/v1/analysis/run-from-db",
            json={
                "symbol": "7203.T",
                "market": "JP",
                "timeframe": "1d",
                "datasets": ["macro"],
            },
        )
        assert analyzed.status_code == 200, analyzed.text
        result = next(
            item for item in analyzed.json()["decision"]["department_results"]
            if item["department"] == "macro"
        )
        assert analyzed.json()["loaded_datasets"] == ["macro"]
        assert result["metrics"]["producer_price_inflation"] == 2.3
        assert result["metrics"]["money_supply_growth_pct"] == 1.4
        assert result["source"] == "boj_time_series_api"
