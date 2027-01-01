import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_risk_api_never_authorizes_execution():
    response = client.post(
        "/api/v1/risk/assess",
        json={"symbol": "TEST", "proposed_weight": 0.15},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["approved_for_review"] is False
    assert any("単一銘柄比率" in flag for flag in body["flags"])
    assert body["flags"]
    assert body["execution_authorized"] is False


def test_portfolio_api_reports_cash_and_respects_cap():
    response = client.post(
        "/api/v1/portfolio/allocate",
        json={"symbols": ["AAA", "BBB", "CCC"], "max_weight": 0.2},
    )
    assert response.status_code == 200
    body = response.json()
    assert max(body["weights"].values()) <= 0.2
    assert body["invested_weight"] == 0.6
    assert body["cash_weight"] == 0.4


def test_backtest_api_returns_metrics():
    response = client.post(
        "/api/v1/backtesting/metrics",
        json={"returns": [0.1, -0.2, 0.05]},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["observations"] == 3
    assert body["total_return"] < 0
    assert body["max_drawdown"] == pytest.approx(-0.2)


def test_backtest_api_rejects_invalid_returns():
    response = client.post(
        "/api/v1/backtesting/metrics",
        json={"returns": [0.1, -1.2]},
    )
    assert response.status_code == 400


def test_analyze_all_request_accepts_all_independent_analysis_departments():
    from app.routes import DepartmentAnalysisBatchRequest
    from investment_system.departments.runner import supported_analysis_departments

    departments = supported_analysis_departments()
    assert len(departments) == 12
    request = DepartmentAnalysisBatchRequest(
        subject="7203.T",
        department_ids=departments,
    )
    assert request.department_ids == departments


def test_analyze_all_executes_all_12_departments_independently():
    from investment_system.departments.runner import supported_analysis_departments

    departments = supported_analysis_departments()
    response = client.post(
        "/api/v1/departments/analyze-all",
        json={"subject": "ANALYZE-ALL-12-DEPARTMENTS", "department_ids": departments},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["requested_department_ids"] == departments
    assert body["succeeded_count"] == 12
    assert body["failed_count"] == 0
    assert {item["report"]["department_id"] for item in body["results"]} == set(departments)
    for item in body["results"]:
        analysis = item["report"]["body"]["analysis"]
        assert "method_confidence" in analysis["metrics"]
        assert analysis["metrics"]["method_confidence"] == pytest.approx(analysis["confidence"])
        assert "input_data_reliability" in analysis["metrics"]


def test_overall_department_exposes_management_workflow():
    registry = client.get("/api/v1/departments")
    assert registry.status_code == 200
    overall = next(
        item for item in registry.json()["departments"]
        if item["department_id"] == "overall"
    )
    assert overall["workflow_endpoint_available"] is True
    assert overall["analysis_execution"] == "platform_overview_workflow"

    detail = client.get("/api/v1/departments/overall")
    assert detail.status_code == 200
    assert detail.json()["workflow_endpoint_available"] is True


def test_overall_report_is_saved_with_platform_inventory():
    response = client.post("/api/v1/system/overview-report")
    assert response.status_code == 200
    result = response.json()
    report = result["report"]
    overview = result["overview"]

    assert report["department_id"] == "overall"
    assert report["title"] == "システム状況レポート"
    assert report["status"] in {"available", "partial"}
    assert len(overview["departments"]) == 14
    assert "freshness_counts" in overview["datasets"]
    assert "coverage_status_counts" in overview["providers"]
    assert "registered_sources" in overview["providers"]
    assert "counts_by_status" in overview["reports"]
    assert "missing_department_inputs" in overview
    assert "recent_warnings" in overview
    assert client.get(f"/api/v1/reports/{report['report_id']}").status_code == 200
    assert "投資判断" in overview["notice"]



def _create_department_input(dataset_type, subject, *, payload=None):
    response = client.post(
        "/api/v1/datasets",
        json={
            "dataset_type": dataset_type,
            "subject": subject,
            "provider": "test-fixture",
            "quality": "high",
            "status": "available",
            "payload": payload or {"records": []},
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["dataset_id"]


def test_market_structure_standard_run_loads_required_dataset_group():
    subject = "AUTO-MKTSTRUCT-GROUP"
    futures_id = _create_department_input("futures", subject)

    response = client.post(
        "/api/v1/departments/market_structure/analyze",
        json={"subject": subject},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    manifest = body["report"]["body"]["input_dataset_manifest"]
    group_types = {"derivatives", "options_surface", "futures", "positioning"}
    assert any(item["dataset_type"] in group_types for item in manifest)
    assert body["report"]["body"]["missing_required_dataset_groups"] == []
    # グループ要件は満たすが、空レコードなので分析結果自体はpartial/unavailableになり得る。
    assert body["report"]["status"] in {"available", "partial"}


def test_market_structure_report_marks_missing_required_dataset_group():
    subject = "AUTO-MKTSTRUCT-MISSING"

    response = client.post(
        "/api/v1/departments/market_structure/analyze",
        json={"subject": subject, "dataset_ids": []},
    )

    assert response.status_code == 200, response.text
    report = response.json()["report"]
    assert report["status"] == "partial"
    assert report["body"]["missing_required_dataset_groups"] == [
        ["derivatives", "options_surface", "futures", "positioning"]
    ]


def test_sector_standard_run_loads_optional_datasets_automatically():
    subject = "AUTO-SECTOR-OPTIONAL-DATA"
    expected_ids = {
        _create_department_input("sector_membership", subject),
        _create_department_input("market", subject),
        _create_department_input("fundamental", subject),
        _create_department_input("flow", subject),
        _create_department_input("earnings", subject),
    }

    response = client.post(
        "/api/v1/departments/sector/analyze",
        json={"subject": subject},
    )

    assert response.status_code == 200, response.text
    report = response.json()["report"]
    manifest_ids = {
        item["dataset_id"]
        for item in report["body"]["input_dataset_manifest"]
    }
    assert expected_ids.issubset(manifest_ids)
    assert report["body"]["missing_required_dataset_types"] == []
    # 必須・任意データの観測期間が揃わない場合、全体期間は設定しない。
    assert report["period_start"] is None
    assert report["period_end"] is None
    assert any("レポート全体の期間は設定していません" in item for item in report["limitations"])



def test_all_department_dataset_requirements_have_coverage_catalog_entries():
    from investment_system.departments.registry import (
        list_departments,
        get_department_dataset_requirements,
        get_department_required_dataset_groups,
        get_department_optional_dataset_types,
    )

    response = client.get("/api/v1/data/providers")
    assert response.status_code == 200
    catalog_types = {
        item["dataset_type"] for item in response.json()["coverage"]
    }

    required_types = set()
    for department in list_departments():
        department_id = department["department_id"]
        required_types.update(get_department_dataset_requirements(department_id))
        required_types.update(get_department_optional_dataset_types(department_id))
        for group in get_department_required_dataset_groups(department_id):
            required_types.update(group)

    assert required_types.issubset(catalog_types), sorted(required_types - catalog_types)



def test_department_api_selects_registry_alias_dataset_types():
    subject = "API-DATASET-ALIASES"
    dataset_id = _create_department_input(
        "fundamentals",
        subject,
        payload={
            "records": [{
                "date": "2026-09-30",
                "period_end": "2026-09-30",
                "revenue_growth": 0.08,
                "roe": 0.12,
                "pe": 14.0,
                "pb": 1.4,
                "debt_to_equity": 0.5,
                "unit": "ratio",
            }]
        },
    )

    response = client.post(
        "/api/v1/departments/company/analyze",
        json={"subject": subject},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert dataset_id in body["used_dataset_ids"]
    assert "fundamentals" in body["loaded_dataset_types"]
    assert body["report"]["body"]["missing_required_dataset_types"] == []



def test_department_registry_distinguishes_implemented_and_planned_inputs():
    from investment_system.departments.registry import list_departments

    departments = {item["department_id"]: item for item in list_departments()}
    assert len(departments) == 14
    for department_id, department in departments.items():
        assert department["implemented_inputs"], department_id
        assert "planned_inputs" in department, department_id

    # These are intentional scope boundaries: do not advertise future feeds as active analyzer inputs.
    assert "portfolio_input.daily_returns+return_dates" in departments["portfolio"]["implemented_inputs"]
    assert not any("market.close" in item for item in departments["portfolio"]["implemented_inputs"])
    assert any("automated_news_feed" in item for item in departments["discovery"]["planned_inputs"])
    assert not any("automated_news_feed" in item for item in departments["discovery"]["implemented_inputs"])



def test_dashboard_uses_the_current_twelve_analyzer_count():
    from pathlib import Path

    dashboard = Path(__file__).resolve().parents[1] / "app" / "dashboard.html"
    html = dashboard.read_text(encoding="utf-8")

    assert "12部門を一括分析" in html
    assert "11部門" not in html


@pytest.mark.parametrize("payload", [
    {"symbol": "TEST", "proposed_weight": True},
    {"symbol": "TEST", "proposed_weight": "0.1"},
    {"symbol": "TEST", "proposed_weight": 0.1, "annualized_volatility": "0.2"},
])
def test_risk_api_rejects_coerced_numeric_inputs(payload):
    response = client.post("/api/v1/risk/assess", json=payload)
    assert response.status_code == 422


@pytest.mark.parametrize("payload", [
    {"returns": [0.01, True]},
    {"returns": [0.01, "0.02"]},
    {"returns": [0.01, -0.02], "periods_per_year": True},
    {"returns": [0.01, -0.02], "risk_free_rate": "0.01"},
])
def test_backtest_api_rejects_coerced_numeric_inputs(payload):
    response = client.post("/api/v1/backtesting/metrics", json=payload)
    assert response.status_code == 422


def test_portfolio_api_rejects_coerced_symbol_and_weight_types():
    response = client.post(
        "/api/v1/portfolio/allocate",
        json={"symbols": ["AAA", 123], "max_weight": True},
    )
    assert response.status_code == 422


def test_end_to_end_data_backtest_departments_research_package_and_lineage():
    from investment_system.departments.runner import supported_analysis_departments

    subject = "E2E-WORKFLOW-TEST"
    closes = [100, 99, 98, 99, 101, 102, 100, 103]
    records = [
        {
            "date": f"2026-12-{index:02d}",
            "open": close,
            "high": close + 1,
            "low": close - 1,
            "close": close,
            "volume": 10000,
        }
        for index, close in enumerate(closes, start=1)
    ]
    saved = client.post(
        "/api/v1/data/market",
        json={
            "symbol": subject,
            "market": "JP",
            "timeframe": "1d",
            "source": "e2e-test-provider",
            "quality": "high",
            "status": "available",
            "data_as_of": "2026-12-08T00:00:00Z",
            "payload": {"records": records},
        },
    )
    assert saved.status_code == 200, saved.text

    backtest = client.post(
        "/api/v1/backtesting/run",
        json={
            "symbol": subject,
            "start": "2026-12-01",
            "end": "2026-12-08",
            "short_window": 2,
            "long_window": 3,
            "initial_capital": 100000,
            "commission_rate": 0.001,
            "slippage_rate": 0.0005,
            "lot_size": 100,
        },
    )
    assert backtest.status_code == 200, backtest.text
    backtest_body = backtest.json()
    assert backtest_body["data"]["records"] == 8
    assert backtest_body["automatic_order_execution"] is False
    assert backtest_body["limitations"]

    batch = client.post(
        "/api/v1/departments/analyze-all",
        json={"subject": subject, "department_ids": supported_analysis_departments()},
    )
    assert batch.status_code == 200, batch.text
    batch_body = batch.json()
    assert batch_body["succeeded_count"] == 12
    assert batch_body["failed_count"] == 0
    report_ids = [item["report"]["report_id"] for item in batch_body["results"]]

    package = client.post(
        "/api/v1/research-packages/build",
        json={"report_ids": report_ids, "include_lineage": True},
    )
    assert package.status_code == 200, package.text
    package_body = package.json()
    assert package_body["report_count"] == 12
    assert package_body["missing_report_ids"] == []
    assert package_body["missing_dataset_ids"] == []

    lineage = client.get(
        "/api/v1/reports/lineage",
        params={"subject": subject},
    )
    assert lineage.status_code == 200, lineage.text
    lineage_body = lineage.json()
    assert lineage_body["report_count"] == 12
    assert lineage_body["missing_references"] == []

    overview = client.post("/api/v1/system/overview-report")
    assert overview.status_code == 200, overview.text
    assert len(overview.json()["overview"]["departments"]) == 14
