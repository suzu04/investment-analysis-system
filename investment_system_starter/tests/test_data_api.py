import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture()
def client():
    # TestClientのコンテキスト内でFastAPI lifespan/startupを実行し、
    # テスト用DBのテーブルを初期化する。
    with TestClient(app) as test_client:
        yield test_client


def test_dataset_api_saves_and_searches_shared_data(client):
    payload = {
        "symbol": "API-TEST-DATA",
        "market": "US",
        "timeframe": "1d",
        "unit": "shares",
        "currency": "USD",
        "source": "ci-test",
        "quality": "high",
        "status": "available",
        "payload": {"records": [{"close": 123.45}]},
    }
    saved = client.post("/api/v1/data/market", json=payload)
    assert saved.status_code == 200
    assert saved.json()["symbol"] == "API-TEST-DATA"

    found = client.get(
        "/api/v1/data/market",
        params={"symbol": "API-TEST-DATA", "source": "ci-test"},
    )
    assert found.status_code == 200
    body = found.json()
    assert body["count"] >= 1
    assert body["results"][0]["payload"]["records"][0]["close"] == 123.45
    assert body["results"][0]["unit"] == "shares"
    assert body["results"][0]["currency"] == "USD"

    shared = client.get(
        "/api/v1/datasets",
        params={"subject": "API-TEST-DATA"},
    )
    assert shared.status_code == 200, shared.text
    shared_item = shared.json()["results"][0]
    assert shared_item["market"] == "US"
    assert shared_item["timeframe"] == "1d"
    assert shared_item["timezone"] is None


def test_dataset_search_prefers_latest_snapshot_when_data_as_of_matches(client):
    common = {
        "symbol": "SNAPSHOT-ORDER-TEST",
        "market": "US",
        "timeframe": "1d",
        "data_as_of": "2026-12-20T00:00:00+00:00",
        "source": "ci-snapshot-test",
        "quality": "high",
        "status": "available",
    }
    older = {
        **common,
        "fetched_at": "2026-12-20T01:00:00+00:00",
        "payload": {"snapshot": "older"},
    }
    newer = {
        **common,
        "fetched_at": "2026-12-20T02:00:00+00:00",
        "payload": {"snapshot": "newer"},
    }

    first = client.post("/api/v1/data/market", json=older)
    second = client.post("/api/v1/data/market", json=newer)
    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text

    found = client.get(
        "/api/v1/data/market",
        params={
            "symbol": "SNAPSHOT-ORDER-TEST",
            "source": "ci-snapshot-test",
            "limit": 1,
        },
    )
    assert found.status_code == 200, found.text
    results = found.json()["results"]
    assert len(results) == 1
    assert results[0]["payload"]["snapshot"] == "newer"


def test_dataset_api_rejects_unknown_dataset(client):
    response = client.post(
        "/api/v1/data/not-a-dataset",
        json={"source": "ci-test", "payload": {}},
    )
    assert response.status_code == 400


def test_dataset_api_rejects_reversed_date_range(client):
    response = client.get(
        "/api/v1/data/market",
        params={
            "start": "2026-12-31T00:00:00",
            "end": "2026-01-01T00:00:00",
        },
    )
    assert response.status_code == 400


def test_data_source_api_registers_and_filters_inactive_sources(client):
    name = "ci-test-inactive-source"
    registered = client.post(
        "/api/v1/data/sources",
        json={
            "source_name": name,
            "provider": "CI",
            "source_type": "test",
            "is_active": False,
        },
    )
    assert registered.status_code == 200
    assert registered.json()["is_active"] is False

    all_sources = client.get("/api/v1/data/sources")
    active_sources = client.get(
        "/api/v1/data/sources",
        params={"active_only": True},
    )
    assert name in [item["source_name"] for item in all_sources.json()["results"]]
    assert name not in [item["source_name"] for item in active_sources.json()["results"]]


def test_dashboard_overview_reports_database_and_order_safety(client):
    response = client.get("/api/v1/dashboard/overview")
    assert response.status_code == 200
    body = response.json()
    assert body["database_status"] == "connected"
    assert body["automatic_order_execution"] is False
    assert set(body["dataset_record_counts"]) == {
        "market", "fundamental", "macro", "flows"
    }
    assert "integrated_decision" in body["modules"]



def test_overall_system_report_persists_latest_operational_status(client):
    saved = client.post("/api/v1/datasets", json={
        "dataset_type": "market",
        "subject": "OVERALL-TEST",
        "provider": "ci-test",
        "data_as_of": "2026-12-31T00:00:00Z",
        "quality": "high",
        "status": "available",
        "coverage": {"records": 1},
        "payload": {"records": [{"date": "2026-12-31", "close": 100}]},
        "warnings": [],
    })
    assert saved.status_code == 200, saved.text

    response = client.post("/api/v1/system/overview-report")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["report"]["department_id"] == "overall"
    assert body["report"]["report_id"]
    assert body["overview"]["database"]["dataset_snapshot_count"] >= 1
    assert body["overview"]["datasets"]["latest_counts_by_quality"]["high"] >= 1
    assert body["overview"]["departments"]
    assert body["overview"]["status_reasons"]


def test_overall_status_uses_latest_snapshot_quality_not_old_history(client):
    base = {
        "dataset_type": "market",
        "subject": "OVERALL-HISTORY-TEST",
        "provider": "ci-test",
        "coverage": {"records": 1},
        "payload": {"records": [{"date": "2026-12-30", "close": 100}]},
    }
    old = client.post("/api/v1/datasets", json={
        **base, "fetched_at": "2026-12-20T00:00:00Z",
        "data_as_of": "2026-12-20T00:00:00Z",
        "quality": "low", "status": "partial",
        "warnings": ["過去スナップショットの警告"],
    })
    new = client.post("/api/v1/datasets", json={
        **base, "fetched_at": "2026-12-31T00:00:00Z",
        "data_as_of": "2026-12-31T00:00:00Z",
        "quality": "high", "status": "available", "warnings": [],
    })
    assert old.status_code == 200 and new.status_code == 200

    response = client.post("/api/v1/system/overview-report")
    assert response.status_code == 200, response.text
    overview = response.json()["overview"]
    assert overview["datasets"]["counts_by_quality"]["low"] >= 1
    target = [item for item in overview["datasets"]["freshness_items"] if item["subject"] == "OVERALL-HISTORY-TEST"]
    assert len(target) == 1
    assert target[0]["quality"] == "high"
    assert target[0]["status"] == "available"
    assert target[0]["warnings"] == []



def test_flows_dataset_alias_is_consistent_across_readiness_and_analysis(client):
    saved = client.post("/api/v1/datasets", json={
        "dataset_type": "flows",
        "subject": "FLOW-ALIAS-TEST",
        "provider": "ci-test",
        "data_as_of": "2026-12-31T00:00:00Z",
        "quality": "high",
        "status": "available",
        "coverage": {"records": 1},
        "payload": {"records": [{"date": "2026-12-31", "net_flow": 250000000}]},
        "warnings": [],
    })
    assert saved.status_code == 200, saved.text

    readiness = client.get(
        "/api/v1/departments/readiness",
        params={"subject": "FLOW-ALIAS-TEST"},
    )
    assert readiness.status_code == 200, readiness.text
    flows = next(item for item in readiness.json()["departments"] if item["department_id"] == "flows")
    assert "flow" not in [item["dataset_type"] for item in flows["missing"]]

    workspace = client.get(
        "/api/v1/departments/flows/workspace-data",
        params={"subject": "FLOW-ALIAS-TEST"},
    )
    assert workspace.status_code == 200, workspace.text
    assert "flow" not in workspace.json()["missing"]

    analysis = client.post(
        "/api/v1/departments/flows/analyze",
        json={"subject": "FLOW-ALIAS-TEST"},
    )
    assert analysis.status_code == 200, analysis.text
    assert "flow" not in analysis.json()["report"]["body"]["missing_required_dataset_types"]
    assert "flows" in analysis.json()["report"]["body"]["loaded_dataset_types"]



def test_batch_department_analysis_saves_independent_reports(client):
    for dataset_type, subject, records in [
        ("market", "BATCH-ANALYSIS-TEST", [{"date": "2026-12-30", "close": 100, "volume": 1000}]),
        ("flows", "BATCH-ANALYSIS-TEST", [{"date": "2026-12-30", "net_flow": 250000000}]),
    ]:
        response = client.post("/api/v1/datasets", json={
            "dataset_type": dataset_type,
            "subject": subject,
            "provider": "ci-test",
            "data_as_of": "2026-12-30T00:00:00Z",
            "quality": "high",
            "status": "available",
            "coverage": {"records": len(records)},
            "payload": {"records": records},
            "warnings": [],
        })
        assert response.status_code == 200, response.text

    response = client.post("/api/v1/departments/analyze-all", json={
        "subject": "BATCH-ANALYSIS-TEST",
        "department_ids": ["market", "flows"],
    })
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["succeeded_count"] == 2
    assert body["failed_count"] == 0
    assert {item["report"]["department_id"] for item in body["results"]} == {"market", "flows"}
    assert len({item["report"]["report_id"] for item in body["results"]}) == 2
    assert all(item["report"]["input_dataset_ids"] for item in body["results"])



def test_provider_catalog_uses_canonical_market_dataset_type(client):
    response = client.get("/api/v1/data/providers")
    assert response.status_code == 200, response.text
    provider = next(item for item in response.json()["providers"] if item["name"] == "yahoo_finance")
    assert provider["supported_dataset_types"] == ["fundamental", "market"]
    market = next(item for item in response.json()["coverage"] if item["dataset_type"] == "market")
    assert market["status"] == "available"



def test_batch_all_departments_returns_partial_reports_when_inputs_are_missing(client):
    response = client.post("/api/v1/departments/analyze-all", json={
        "subject": "NO-DATA-BATCH-TEST",
    })
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["succeeded_count"] == 12
    assert body["failed_count"] == 0
    assert len(body["results"]) == 12
    assert all(item["status"] == "partial" for item in body["results"])
    assert all(item["report"]["input_dataset_ids"] == [] for item in body["results"])
    assert all(item["report"]["body"]["notice"] for item in body["results"])



def test_workflow_only_departments_do_not_claim_full_dataset_coverage(client):
    response = client.get("/api/v1/departments/readiness")
    assert response.status_code == 200, response.text
    departments = {item["department_id"]: item for item in response.json()["departments"]}
    for department_id in ("overall", "research_pack"):
        item = departments[department_id]
        assert item["workflow_supported"] is True
        assert item["required_count"] == 0
        assert item["coverage"] is None
        assert item["readiness_state"] == "workflow_available"


def test_research_pack_endpoint_saves_conflict_review_and_exports_lineage(client):
    report_ids = []
    for department_id, signal in (("market", "bullish"), ("flows", "bearish")):
        saved = client.post("/api/v1/reports", json={
            "department_id": department_id,
            "title": f"CI {department_id} report",
            "subject": "RESEARCH-PACK-TEST",
            "status": "available",
            "input_dataset_ids": [],
            "upstream_report_ids": [],
            "body": {"analysis": {"signal": signal, "confidence": 0.55, "metrics": {
                "method_confidence": 0.55, "input_data_reliability": 0.7,
                "input_data_reliability_aggregation": "minimum",
                "input_data_reliability_by_dataset": {"market": {"input_data_reliability": 0.7}},
            }}},
            "methodology": "CI test",
            "limitations": [],
        })
        assert saved.status_code == 200, saved.text
        report_ids.append(saved.json()["report_id"])

    built = client.post("/api/v1/research-packages/analyze-and-save", json={
        "report_ids": report_ids,
        "include_lineage": True,
    })
    assert built.status_code == 200, built.text
    body = built.json()
    assert body["report"]["department_id"] == "research_pack"
    assert body["report"]["status"] == "partial"
    assert set(body["report"]["upstream_report_ids"]) == set(report_ids)
    assert any(item["type"] == "directional_disagreement" for item in body["package"]["review"]["issues"])

    exported = client.post("/api/v1/research-packages/export-markdown", json={
        "report_ids": [body["report"]["report_id"]],
        "include_lineage": True,
    })
    assert exported.status_code == 200, exported.text
    assert "CI market report" in exported.json()["content"]
    assert "CI flows report" in exported.json()["content"]
    assert "Method confidence and input data reliability" in exported.json()["content"]
    assert "input data reliability=0.7" in exported.json()["content"]



def test_workflow_only_workspace_does_not_claim_dataset_coverage(client):
    for department_id in ("overall", "research_pack"):
        response = client.get(f"/api/v1/departments/{department_id}/workspace-data")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["coverage"] is None
        assert body["readiness_state"] == "workflow_available"
        assert body["required_dataset_types"] == []



def test_department_readiness_only_requires_inputs_consumed_by_current_analyzers(client):
    response = client.get("/api/v1/departments/readiness")
    assert response.status_code == 200, response.text
    departments = {item["department_id"]: item for item in response.json()["departments"]}
    expected = {
        "market": {"market"},
        "macro": {"macro"},
        "flows": {"flow"},
        "sector": {"sector_membership"},
        "discovery": {"market"},
        "company": {"fundamental"},
        "technical": {"market"},
        "quant": {"market"},
        "risk": {"market"},
        "portfolio": {"portfolio_input"},
        "trade_planning": {"trade_planning_input"},
    }
    for department_id, required_types in expected.items():
        assert {item["dataset_type"] for item in departments[department_id]["missing"] + departments[department_id]["available"]} == required_types
    assert departments["sector"]["optional_dataset_types"] == ["market", "fundamental", "flow", "earnings"]
    assert departments["discovery"]["optional_dataset_types"] == ["flow", "derivatives", "news"]
    assert set(departments["sector"]["optional_missing"] + [x["dataset_type"] for x in departments["sector"]["optional_available"]]) == {"market", "fundamental", "flow", "earnings"}
    assert departments["market_structure"]["required_count"] == 1
    assert departments["market_structure"]["missing_count"] == 1
    assert departments["market_structure"]["missing_groups"] == [{
        "any_of": ["derivatives", "options_surface", "futures", "positioning"]
    }]

def test_department_analysis_prefers_newer_data_as_of_over_later_import_time(client):
    common = {
        "dataset_type": "market",
        "subject": "DATA-VINTAGE-ORDER-TEST",
        "provider": "ci-test",
        "quality": "high",
        "status": "available",
        "coverage": {"records": 1},
        "payload": {"records": [{"date": "2027-01-01", "close": 100, "volume": 1000}]},
        "warnings": [],
    }
    older_vintage = client.post("/api/v1/datasets", json={
        **common,
        "data_as_of": "2026-12-30T00:00:00Z",
        "fetched_at": "2027-01-02T00:00:00Z",
    })
    newer_vintage = client.post("/api/v1/datasets", json={
        **common,
        "data_as_of": "2027-01-01T00:00:00Z",
        "fetched_at": "2027-01-01T00:00:00Z",
    })
    assert older_vintage.status_code == 200, older_vintage.text
    assert newer_vintage.status_code == 200, newer_vintage.text
    older_id = older_vintage.json()["dataset_id"]
    newer_id = newer_vintage.json()["dataset_id"]

    workspace = client.get(
        "/api/v1/departments/market/workspace-data",
        params={"subject": "DATA-VINTAGE-ORDER-TEST"},
    )
    assert workspace.status_code == 200, workspace.text
    assert workspace.json()["available"][0]["dataset"]["dataset_id"] == newer_id

    readiness = client.get("/api/v1/departments/readiness")
    assert readiness.status_code == 200, readiness.text
    market_readiness = next(
        item for item in readiness.json()["departments"]
        if item["department_id"] == "market"
    )
    assert market_readiness["available"][0]["dataset_id"] == newer_id

    freshness = client.get(
        "/api/v1/datasets/status",
        params={"dataset_type": "market", "subject": "DATA-VINTAGE-ORDER-TEST"},
    )
    assert freshness.status_code == 200, freshness.text
    assert freshness.json()["results"][0]["dataset_id"] == newer_id

    analysis = client.post("/api/v1/departments/market/analyze", json={
        "subject": "DATA-VINTAGE-ORDER-TEST",
    })
    assert analysis.status_code == 200, analysis.text
    manifest = analysis.json()["report"]["body"]["input_dataset_manifest"]
    assert [item["dataset_id"] for item in manifest] == [newer_id]
    assert older_id not in [item["dataset_id"] for item in manifest]


def test_rerun_after_new_dataset_keeps_previous_report_and_uses_new_snapshot(client):
    subject = "REPORT-VINTAGE-IMMUTABILITY-TEST"

    def save_market_snapshot(data_as_of, close):
        response = client.post("/api/v1/datasets", json={
            "dataset_type": "market",
            "subject": subject,
            "provider": "ci-vintage-immutability",
            "data_as_of": data_as_of,
            "quality": "high",
            "status": "available",
            "coverage": {"records": 1},
            "payload": {"records": [
                {"date": data_as_of[:10], "open": close - 1, "high": close + 1,
                 "low": close - 2, "close": close, "volume": 1000},
            ]},
            "warnings": [],
        })
        assert response.status_code == 200, response.text
        return response.json()["dataset_id"]

    first_dataset_id = save_market_snapshot("2026-12-30T00:00:00Z", 100)
    first_run = client.post("/api/v1/departments/market/analyze", json={"subject": subject})
    assert first_run.status_code == 200, first_run.text
    first_report = first_run.json()["report"]
    assert first_report["input_dataset_ids"] == [first_dataset_id]

    second_dataset_id = save_market_snapshot("2026-12-31T00:00:00Z", 110)
    second_run = client.post("/api/v1/departments/market/analyze", json={"subject": subject})
    assert second_run.status_code == 200, second_run.text
    second_report = second_run.json()["report"]
    assert second_report["input_dataset_ids"] == [second_dataset_id]
    assert second_report["report_id"] != first_report["report_id"]

    # 追加入力後も過去レポートの根拠参照は書き換えず、履歴として残す。
    reloaded_first = client.get(f"/api/v1/reports/{first_report['report_id']}")
    assert reloaded_first.status_code == 200, reloaded_first.text
    assert reloaded_first.json()["input_dataset_ids"] == [first_dataset_id]

    listed = client.get("/api/v1/reports", params={
        "department_id": "market", "subject": subject,
    })
    assert listed.status_code == 200, listed.text
    listed_ids = [item["report_id"] for item in listed.json()["results"]]
    assert listed_ids.index(second_report["report_id"]) < listed_ids.index(first_report["report_id"])

    # 古い版と新しい版を同じResearch Packに含めても、どちらも保持し、
    # 同一部門の複数版があることを明示する。
    package_response = client.post("/api/v1/research-packages/build", json={
        "report_ids": [first_report["report_id"], second_report["report_id"]],
        "include_lineage": True,
    })
    assert package_response.status_code == 200, package_response.text
    package = package_response.json()
    packaged_ids = {item["report_id"] for item in package["reports"]}
    assert {first_report["report_id"], second_report["report_id"]}.issubset(packaged_ids)
    duplicate_issue = next(
        issue for issue in package["review"]["issues"]
        if issue["type"] == "multiple_reports_same_department"
    )
    market_versions = next(
        item for item in duplicate_issue["details"]
        if item["department_id"] == "market"
    )["reports"]
    assert {item["report_id"] for item in market_versions} >= {
        first_report["report_id"], second_report["report_id"],
    }
    assert package["missing_dataset_ids"] == []

def test_end_to_end_all_departments_to_ai_research_package(client):
    subject = "END-TO-END-RESEARCH-TEST"
    dataset_ids = []
    for dataset_type, records in [
        ("market", [
            {"date": "2026-12-29", "open": 99, "high": 102, "low": 98, "close": 100, "volume": 1000},
            {"date": "2026-12-30", "open": 100, "high": 103, "low": 99, "close": 102, "volume": 1200},
        ]),
        ("flows", [
            {"date": "2026-12-29", "net_flow": 1000000, "flow_pct": 0.01},
            {"date": "2026-12-30", "net_flow": 2000000, "flow_pct": 0.02},
        ]),
    ]:
        saved = client.post("/api/v1/datasets", json={
            "dataset_type": dataset_type,
            "subject": subject,
            "provider": "ci-end-to-end",
            "data_as_of": "2026-12-30T00:00:00Z",
            "quality": "high",
            "status": "available",
            "coverage": {"records": len(records)},
            "payload": {"records": records},
            "warnings": [],
        })
        assert saved.status_code == 200, saved.text
        dataset_ids.append(saved.json()["dataset_id"])

    batch = client.post("/api/v1/departments/analyze-all", json={"subject": subject})
    assert batch.status_code == 200, batch.text
    batch_body = batch.json()
    assert batch_body["succeeded_count"] == 12
    assert batch_body["failed_count"] == 0
    department_reports = [item["report"] for item in batch_body["results"]]
    assert len({item["department_id"] for item in department_reports}) == 12
    assert all(item["subject"] == subject for item in department_reports)

    package_saved = client.post("/api/v1/research-packages/analyze-and-save", json={
        "report_ids": [item["report_id"] for item in department_reports],
        "include_lineage": True,
    })
    assert package_saved.status_code == 200, package_saved.text
    package_body = package_saved.json()
    research_report = package_body["report"]
    package = package_body["package"]
    assert research_report["department_id"] == "research_pack"
    assert len(package["reports"]) == 12
    assert {item["department_id"] for item in package["reports"]} == {
        item["department_id"] for item in department_reports
    }
    assert set(dataset_ids).issubset({item["dataset_id"] for item in package["datasets"]})
    assert set(dataset_ids).issubset(set(research_report["input_dataset_ids"]))
    original_reports_by_id = {item["report_id"]: item for item in department_reports}
    for packaged_report in package["reports"]:
        original_report = original_reports_by_id[packaged_report["report_id"]]
        # Report body is the evidence-bearing source of truth; packaging must not
        # silently drop analysis evidence, input manifests, warnings, or diagnostics.
        assert packaged_report["body"] == original_report["body"]
        assert packaged_report["methodology"] == original_report["methodology"]
        assert packaged_report["limitations"] == original_report["limitations"]
    assert package["missing_dataset_ids"] == []
    assert package["missing_report_ids"] == []

    # 保存後の再取得・部門別集計・レポート/データの系譜まで同じ流れで確認する。
    saved_report_id = research_report["report_id"]
    reloaded = client.get(f"/api/v1/reports/{saved_report_id}")
    assert reloaded.status_code == 200, reloaded.text
    assert reloaded.json()["report_id"] == saved_report_id
    assert reloaded.json()["department_id"] == "research_pack"
    assert set(reloaded.json()["upstream_report_ids"]) == {
        item["report_id"] for item in department_reports
    }

    summary = client.get("/api/v1/reports/summary")
    assert summary.status_code == 200, summary.text
    research_summary = next(
        item for item in summary.json()["departments"]
        if item["department_id"] == "research_pack"
    )
    assert research_summary["report_count"] >= 1
    subject_reports = client.get("/api/v1/reports", params={
        "department_id": "research_pack", "subject": subject,
    })
    assert subject_reports.status_code == 200, subject_reports.text
    assert saved_report_id in {item["report_id"] for item in subject_reports.json()["results"]}
    assert research_summary["latest_report"]["report_id"] == saved_report_id

    lineage = client.get("/api/v1/reports/lineage", params={
        "subject": subject,
        "department_id": "research_pack",
    })
    assert lineage.status_code == 200, lineage.text
    lineage_body = lineage.json()
    lineage_report_ids = {
        node["id"] for node in lineage_body["nodes"]
        if node.get("node_type") == "report"
    }
    lineage_dataset_ids = {
        node["id"] for node in lineage_body["nodes"]
        if node.get("node_type") == "dataset"
    }
    assert {saved_report_id, *(item["report_id"] for item in department_reports)}.issubset(lineage_report_ids)
    assert set(dataset_ids).issubset(lineage_dataset_ids)
    assert lineage_body["missing_references"] == []

    exported = client.post("/api/v1/research-packages/export-markdown", json={
        "report_ids": [research_report["report_id"]],
        "include_lineage": True,
    })
    assert exported.status_code == 200, exported.text
    markdown = exported.json()["content"]
    assert "Investment Research Package" in markdown
    assert "Data period coverage" in markdown
    assert "2026-12-29" in markdown and "2026-12-30" in markdown
    assert "research_pack" in markdown
    assert all(item["department_id"] in markdown for item in department_reports)
    assert all(dataset_id in markdown for dataset_id in dataset_ids)
    assert "最終投資判断" in markdown

def test_dataset_freshness_collapses_flow_aliases_to_latest_snapshot(client):
    base = {
        "subject": "FLOW-FRESHNESS-ALIAS-TEST",
        "provider": "ci-test",
        "quality": "high",
        "status": "available",
        "coverage": {"records": 1},
        "payload": {"records": [{"date": "2027-01-01", "net_flow": 100}]},
        "warnings": [],
    }
    older = client.post("/api/v1/datasets", json={
        **base,
        "dataset_type": "flow",
        "data_as_of": "2026-12-30T00:00:00Z",
        "fetched_at": "2027-01-01T01:00:00Z",
    })
    newer = client.post("/api/v1/datasets", json={
        **base,
        "dataset_type": "flows",
        "data_as_of": "2027-01-01T00:00:00Z",
        "fetched_at": "2027-01-01T00:30:00Z",
    })
    assert older.status_code == 200, older.text
    assert newer.status_code == 200, newer.text

    response = client.get("/api/v1/datasets/status", params={
        "dataset_type": "flow",
        "subject": "FLOW-FRESHNESS-ALIAS-TEST",
    })
    assert response.status_code == 200, response.text
    results = response.json()["results"]
    assert len(results) == 1
    assert results[0]["dataset_id"] == newer.json()["dataset_id"]
    assert results[0]["dataset_type"] == "flows"

def test_report_lineage_endpoint_traverses_reports_and_dataset_snapshots(client):
    subject = "LINEAGE-GRAPH-TEST"
    dataset_ids = []
    for dataset_type in ("market", "flows"):
        saved = client.post("/api/v1/datasets", json={
            "dataset_type": dataset_type,
            "subject": subject,
            "provider": "ci-lineage-test",
            "data_as_of": "2026-12-31T00:00:00Z",
            "quality": "high",
            "status": "available",
            "coverage": {"records": 1},
            "payload": {"records": [{"date": "2026-12-31"}]},
            "warnings": [],
        })
        assert saved.status_code == 200, saved.text
        dataset_ids.append(saved.json()["dataset_id"])

    upstream = client.post("/api/v1/reports", json={
        "department_id": "market",
        "title": "Lineage source report",
        "subject": subject,
        "status": "available",
        "input_dataset_ids": [dataset_ids[0]],
        "upstream_report_ids": [],
        "body": {"analysis": {}},
        "methodology": "CI",
        "limitations": [],
    })
    assert upstream.status_code == 200, upstream.text
    upstream_id = upstream.json()["report_id"]

    downstream = client.post("/api/v1/reports", json={
        "department_id": "research_pack",
        "title": "Lineage downstream report",
        "subject": subject,
        "status": "available",
        "input_dataset_ids": [dataset_ids[1]],
        "upstream_report_ids": [upstream_id],
        "body": {"analysis": {}},
        "methodology": "CI",
        "limitations": [],
    })
    assert downstream.status_code == 200, downstream.text

    graph = client.get("/api/v1/reports/lineage", params={
        "subject": subject,
        "department_id": "research_pack",
    })
    assert graph.status_code == 200, graph.text
    body = graph.json()
    node_ids = {node["id"] for node in body["nodes"]}
    assert {upstream_id, downstream.json()["report_id"], *dataset_ids}.issubset(node_ids)
    assert body["report_count"] == 2
    assert body["dataset_count"] == 2
    assert body["missing_references"] == []
    # ルートが上限件数ちょうどでも、実際に追加ルートがなければ切り捨て扱いにしない。
    assert body["truncated"] is False
    assert {
        (edge["source"], edge["target"], edge["relation"])
        for edge in body["edges"]
    } == {
        (upstream_id, dataset_ids[0], "uses_dataset"),
        (downstream.json()["report_id"], dataset_ids[1], "uses_dataset"),
        (downstream.json()["report_id"], upstream_id, "derived_from_report"),
    }

def test_markdown_research_package_highlights_stale_dataset_freshness(client):
    dataset = client.post("/api/v1/datasets", json={
        "dataset_type": "market",
        "subject": "STALE-EXPORT-TEST",
        "provider": "ci-test",
        "data_as_of": "2020-01-01T00:00:00Z",
        "fetched_at": "2026-12-31T23:00:00Z",
        "quality": "high",
        "status": "available",
        "coverage": {"records": 1},
        "payload": {"records": [{"date": "2020-01-01", "close": 100}]},
        "warnings": [],
    })
    assert dataset.status_code == 200, dataset.text

    analysis = client.post("/api/v1/departments/market/analyze", json={
        "subject": "STALE-EXPORT-TEST",
    })
    assert analysis.status_code == 200, analysis.text
    assert analysis.json()["status"] == "partial"
    manifest = analysis.json()["report"]["body"]["input_dataset_manifest"]
    assert manifest[0]["freshness"]["state"] == "stale"

    freshness_status = client.get("/api/v1/datasets/status", params={
        "dataset_type": "market",
        "subject": "STALE-EXPORT-TEST",
    })
    assert freshness_status.status_code == 200, freshness_status.text
    assert freshness_status.json()["results"][0]["freshness"] == "stale"

    report = client.post("/api/v1/reports", json={
        "department_id": "market",
        "title": "Stale data report",
        "subject": "STALE-EXPORT-TEST",
        "status": "available",
        "input_dataset_ids": [dataset.json()["dataset_id"]],
        "upstream_report_ids": [],
        "body": {"analysis": {}},
        "methodology": "CI",
        "limitations": [],
    })
    assert report.status_code == 200, report.text

    exported = client.post("/api/v1/research-packages/export-markdown", json={
        "report_ids": [report.json()["report_id"]],
        "include_lineage": True,
    })
    assert exported.status_code == 200, exported.text
    markdown = exported.json()["content"]
    assert "### Dataset freshness" in markdown
    assert "stale" in markdown
    assert "observation date" in markdown
    assert "dataset_freshness" in markdown

def test_explicit_analysis_dataset_selection_reports_exclusion_reasons(client):
    subject = "EXPLICIT-SELECTION-TEST"
    base = {
        "dataset_type": "market",
        "provider": "ci-explicit-selection",
        "data_as_of": "2026-12-31T00:00:00Z",
        "quality": "high",
        "coverage": {"records": 2},
        "payload": {"records": [
            {"date": "2026-12-30", "open": 99, "high": 101, "low": 98, "close": 100, "volume": 1000},
            {"date": "2026-12-31", "open": 100, "high": 103, "low": 99, "close": 102, "volume": 1200},
        ]},
        "warnings": [],
    }
    matching = client.post("/api/v1/datasets", json={
        **base, "subject": subject, "status": "available",
    })
    wrong_subject = client.post("/api/v1/datasets", json={
        **base, "subject": "ANOTHER-SUBJECT", "status": "available",
    })
    failed = client.post("/api/v1/datasets", json={
        **base, "subject": subject, "status": "failed",
    })
    wrong_type = client.post("/api/v1/datasets", json={
        "dataset_type": "macro",
        "subject": subject,
        "provider": "ci-explicit-selection",
        "data_as_of": "2026-12-31T00:00:00Z",
        "quality": "high",
        "status": "available",
        "coverage": {"records": 1},
        "payload": {"records": [{"inflation": 2.5}]},
        "warnings": [],
    })
    assert (
        matching.status_code == wrong_subject.status_code
        == failed.status_code == wrong_type.status_code == 200
    )

    response = client.post("/api/v1/departments/market/analyze", json={
        "subject": subject,
        "dataset_ids": [
            matching.json()["dataset_id"],
            wrong_subject.json()["dataset_id"],
            failed.json()["dataset_id"],
            wrong_type.json()["dataset_id"],
        ],
    })
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["report"]["input_dataset_ids"] == [matching.json()["dataset_id"]]
    excluded = {item["dataset_id"]: item["reasons"] for item in body["excluded_dataset_details"]}
    assert excluded[wrong_subject.json()["dataset_id"]] == ["subject_mismatch"]
    assert excluded[failed.json()["dataset_id"]] == ["unusable_status"]
    assert excluded[wrong_type.json()["dataset_id"]] == ["not_declared_for_department"]
    assert body["excluded_unusable_dataset_ids"] == [failed.json()["dataset_id"]]

def test_analysis_reports_malformed_record_drops_as_partial_input(client):
    subject = "MALFORMED-RECORD-TEST"
    saved = client.post("/api/v1/datasets", json={
        "dataset_type": "market",
        "subject": subject,
        "provider": "ci-normalization",
        "data_as_of": "2026-12-31T00:00:00Z",
        "quality": "high",
        "status": "available",
        "coverage": {"records": 6},
        "payload": {"records": [
            {"date": "2026-12-26", "open": 96, "high": 98, "low": 95, "close": 97, "volume": 900},
            {"date": "2026-12-27", "open": 97, "high": 99, "low": 96, "close": 98, "volume": 950},
            "malformed-row",
            {"date": "2026-12-29", "open": 99, "high": 101, "low": 98, "close": 100, "volume": 1000},
            {"date": "2026-12-30", "open": 100, "high": 102, "low": 99, "close": 101, "volume": 1100},
            {"date": "2026-12-31", "open": 101, "high": 103, "low": 100, "close": 102, "volume": 1200},
        ]},
        "warnings": [],
    })
    assert saved.status_code == 200, saved.text
    dataset_id = saved.json()["dataset_id"]

    response = client.post("/api/v1/departments/market/analyze", json={
        "subject": subject,
        "dataset_ids": [dataset_id],
    })
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "partial"
    assert body["used_dataset_ids"] == [dataset_id]
    assert body["report"]["input_dataset_ids"] == [dataset_id]
    manifest = body["report"]["body"]["input_dataset_manifest"][0]
    assert len(manifest["normalization_warnings"]) == 1
    assert "1件除外" in manifest["normalization_warnings"][0]
    assert body["report"]["body"]["analysis"]["data_status"] == "partial"
    assert any("正規化警告" in item for item in body["report"]["limitations"])


def test_analysis_lineage_contains_only_newest_snapshot_actually_used(client):
    subject = "NEWEST-SNAPSHOT-USED-TEST"
    common = {
        "dataset_type": "market",
        "subject": subject,
        "provider": "ci-snapshot-order",
        "quality": "high",
        "status": "available",
        "coverage": {"records": 2},
        "warnings": [],
    }
    old = client.post("/api/v1/datasets", json={
        **common,
        "data_as_of": "2026-12-20T00:00:00Z",
        "payload": {"records": [
            {"date": "2026-12-19", "open": 99, "high": 101, "low": 98, "close": 100, "volume": 1000},
            {"date": "2026-12-20", "open": 100, "high": 102, "low": 99, "close": 101, "volume": 1100},
        ]},
    })
    newest = client.post("/api/v1/datasets", json={
        **common,
        "data_as_of": "2026-12-31T00:00:00Z",
        "payload": {"records": [
            {"date": "2026-12-30", "open": 100, "high": 103, "low": 99, "close": 102, "volume": 1200},
            {"date": "2026-12-31", "open": 102, "high": 104, "low": 101, "close": 103, "volume": 1300},
        ]},
    })
    assert old.status_code == newest.status_code == 200
    old_id = old.json()["dataset_id"]
    newest_id = newest.json()["dataset_id"]

    response = client.post("/api/v1/departments/market/analyze", json={
        "subject": subject,
        "dataset_ids": [old_id, newest_id],
    })
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["used_dataset_ids"] == [newest_id]
    assert body["report"]["input_dataset_ids"] == [newest_id]
    assert body["report"]["body"]["input_dataset_manifest"][0]["dataset_id"] == newest_id
    excluded = next(
        item for item in body["excluded_dataset_details"]
        if item["dataset_id"] == old_id
    )
    assert excluded["reasons"] == ["superseded_by_newer_snapshot_or_alias"]

def test_department_readiness_distinguishes_stale_data_from_missing_data(client):
    saved = client.post("/api/v1/datasets", json={
        "dataset_type": "market",
        "subject": "READINESS-STALE-TEST",
        "provider": "ci-readiness",
        "data_as_of": "2020-01-01T00:00:00Z",
        "quality": "high",
        "status": "available",
        "coverage": {"records": 1},
        "payload": {"records": [{"date": "2020-01-01", "close": 100}]},
        "warnings": [],
    })
    assert saved.status_code == 200, saved.text
    response = client.get(
        "/api/v1/departments/readiness",
        params={"subject": "READINESS-STALE-TEST"},
    )
    assert response.status_code == 200, response.text
    market = next(
        item for item in response.json()["departments"]
        if item["department_id"] == "market"
    )
    assert market["missing_count"] == 0
    assert market["fresh_count"] == 0
    assert market["stale_count"] == 1
    assert market["readiness_state"] == "stale_data_present"
    assert response.json()["departments_with_fresh_data"] == 0
    assert market["available"][0]["freshness"] == "stale"

def test_analysis_marks_unknown_freshness_as_partial_and_discloses_it(client):
    subject = "UNKNOWN-FRESHNESS-ANALYSIS-TEST"
    saved = client.post("/api/v1/datasets", json={
        "dataset_type": "custom_metric",
        "subject": subject,
        "provider": "ci-unknown-freshness",
        "quality": "high",
        "status": "available",
        "coverage": {"records": 5},
        "payload": {"records": [
            {"date": "2026-12-27", "close": 97},
            {"date": "2026-12-28", "close": 98},
            {"date": "2026-12-29", "close": 99},
            {"date": "2026-12-30", "close": 100},
            {"date": "2026-12-31", "close": 101},
        ]},
        "warnings": [],
    })
    assert saved.status_code == 200, saved.text
    response = client.post("/api/v1/departments/market/analyze", json={
        "subject": subject,
        "dataset_ids": [saved.json()["dataset_id"]],
    })
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "partial"
    # 未定義のデータ種別は市場分析へ渡さず、入力マニフェストにも含めない。
    assert body["report"]["body"]["input_dataset_manifest"] == []
    excluded = {
        item["dataset_id"]: item["reasons"]
        for item in body["excluded_dataset_details"]
    }
    assert excluded[saved.json()["dataset_id"]] == ["not_declared_for_department"]
    assert any("必須データが不足しています" in item for item in body["report"]["limitations"])
    status = client.get("/api/v1/datasets/status", params={
        "dataset_type": "custom_metric",
        "subject": subject,
    })
    assert status.status_code == 200, status.text
    assert status.json()["results"][0]["freshness"] == "unknown"
    assert status.json()["results"][0]["observation_date_verified"] is False

def test_analysis_uses_latest_import_when_observation_vintages_are_equal(client):
    subject = "EQUAL-VINTAGE-IMPORT-ORDER-TEST"
    common = {
        "dataset_type": "market",
        "subject": subject,
        "provider": "ci-equal-vintage",
        "data_as_of": "2026-12-31T00:00:00Z",
        "quality": "high",
        "status": "available",
        "coverage": {"records": 6},
        "warnings": [],
    }
    older_import = client.post("/api/v1/datasets", json={
        **common,
        "fetched_at": "2027-01-01T00:00:00Z",
        "payload": {"records": [
            {"date": "2026-12-26", "close": 90},
            {"date": "2026-12-27", "close": 91},
            {"date": "2026-12-28", "close": 92},
            {"date": "2026-12-29", "close": 93},
            {"date": "2026-12-30", "close": 94},
            {"date": "2026-12-31", "close": 95},
        ]},
    })
    newer_import = client.post("/api/v1/datasets", json={
        **common,
        "fetched_at": "2027-01-02T00:00:00Z",
        "payload": {"records": [
            {"date": "2026-12-26", "close": 100},
            {"date": "2026-12-27", "close": 101},
            {"date": "2026-12-28", "close": 102},
            {"date": "2026-12-29", "close": 103},
            {"date": "2026-12-30", "close": 104},
            {"date": "2026-12-31", "close": 105},
        ]},
    })
    assert older_import.status_code == newer_import.status_code == 200
    old_id = older_import.json()["dataset_id"]
    new_id = newer_import.json()["dataset_id"]

    response = client.post("/api/v1/departments/market/analyze", json={
        "subject": subject,
        "dataset_ids": [old_id, new_id],
    })
    assert response.status_code == 200, response.text
    assert response.json()["used_dataset_ids"] == [new_id]
    assert response.json()["report"]["input_dataset_ids"] == [new_id]



def test_mixed_subject_research_package_does_not_claim_requested_single_subject(client):
    report_ids = []
    for department_id, subject in (("market", "7203.T"), ("flows", "AAPL")):
        saved = client.post("/api/v1/reports", json={
            "department_id": department_id,
            "title": f"Mixed subject {department_id}",
            "subject": subject,
            "status": "available",
            "input_dataset_ids": [],
            "upstream_report_ids": [],
            "body": {"analysis": {}},
            "methodology": "CI test",
            "limitations": [],
        })
        assert saved.status_code == 200, saved.text
        report_ids.append(saved.json()["report_id"])

    response = client.post("/api/v1/research-packages/analyze-and-save", json={
        "report_ids": report_ids,
        "subject": "7203.T",
        "include_lineage": True,
    })
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["report"]["subject"] is None
    assert body["report"]["status"] == "partial"
    assert any(
        item["type"] == "mixed_subjects"
        for item in body["package"]["review"]["issues"]
    )


def test_research_package_with_unknown_report_subject_does_not_claim_known_subject(client):
    report_ids = []
    for department_id, subject in (("market", "7203.T"), ("company", None)):
        saved = client.post("/api/v1/reports", json={
            "department_id": department_id,
            "title": f"Unknown subject {department_id}",
            "subject": subject,
            "status": "available",
            "input_dataset_ids": [],
            "upstream_report_ids": [],
            "body": {"analysis": {}},
            "methodology": "CI test",
            "limitations": [],
        })
        assert saved.status_code == 200, saved.text
        report_ids.append(saved.json()["report_id"])

    response = client.post("/api/v1/research-packages/analyze-and-save", json={
        "report_ids": report_ids,
        "subject": "7203.T",
        "include_lineage": True,
    })
    assert response.status_code == 200, response.text
    assert response.json()["report"]["subject"] is None


def test_research_package_markdown_export_preserves_subject_mismatch_details(client):
    upstream = client.post("/api/v1/reports", json={
        "department_id": "market",
        "title": "AAPL upstream report",
        "subject": "AAPL",
        "status": "available",
        "input_dataset_ids": [],
        "upstream_report_ids": [],
        "body": {},
        "methodology": "CI test",
        "limitations": [],
    })
    assert upstream.status_code == 200, upstream.text
    downstream = client.post("/api/v1/reports", json={
        "department_id": "research_pack",
        "title": "Toyota package with wrong upstream",
        "subject": "7203.T",
        "status": "partial",
        "input_dataset_ids": [],
        "upstream_report_ids": [upstream.json()["report_id"]],
        "body": {},
        "methodology": "CI test",
        "limitations": [],
    })
    assert downstream.status_code == 200, downstream.text

    exported = client.post("/api/v1/research-packages/export-markdown", json={
        "report_ids": [downstream.json()["report_id"]],
        "include_lineage": True,
    })
    assert exported.status_code == 200, exported.text
    markdown = exported.json()["content"]
    assert "upstream_report_subject_mismatch" in markdown
    assert upstream.json()["report_id"] in markdown
    assert "AAPL" in markdown and "7203.T" in markdown

def test_analysis_prefers_subject_snapshot_over_newer_global_snapshot(client):
    subject = "SUBJECT-OVER-GLOBAL-PRIORITY"
    common = {
        "dataset_type": "market",
        "provider": "ci-subject-priority",
        "quality": "high",
        "status": "available",
        "coverage": {"records": 6},
        "warnings": [],
    }
    records_subject = [
        {"date": f"2026-12-{day:02d}", "open": 100 + day, "high": 102 + day,
         "low": 99 + day, "close": 101 + day, "volume": 1000 + day * 10}
        for day in range(15, 21)
    ]
    records_global = [
        {"date": f"2026-12-{day:02d}", "open": 200 + day, "high": 202 + day,
         "low": 199 + day, "close": 201 + day, "volume": 2000 + day * 10}
        for day in range(26, 32)
    ]
    subject_data = client.post("/api/v1/datasets", json={
        **common,
        "subject": subject,
        "data_as_of": "2026-12-20T00:00:00Z",
        "payload": {"records": records_subject},
    })
    global_data = client.post("/api/v1/datasets", json={
        **common,
        "subject": None,
        "data_as_of": "2026-12-31T00:00:00Z",
        "payload": {"records": records_global},
    })
    assert subject_data.status_code == global_data.status_code == 200
    subject_id = subject_data.json()["dataset_id"]
    global_id = global_data.json()["dataset_id"]

    response = client.post("/api/v1/departments/market/analyze", json={
        "subject": subject,
        "dataset_ids": [global_id, subject_id],
    })
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["used_dataset_ids"] == [subject_id]
    assert body["report"]["input_dataset_ids"] == [subject_id]
    excluded = next(
        item for item in body["excluded_dataset_details"]
        if item["dataset_id"] == global_id
    )
    assert excluded["reasons"] == ["superseded_by_newer_snapshot_or_alias"]

def test_analysis_report_manifest_preserves_currency_and_timezone(client):
    subject = "MARKET-METADATA-LINEAGE-TEST"
    saved = client.post("/api/v1/datasets", json={
        "dataset_type": "market",
        "subject": subject,
        "provider": "ci-market-metadata",
        "data_as_of": "2026-12-31T00:00:00Z",
        "quality": "high",
        "status": "available",
        "unit": "shares",
        "currency": "JPY",
        "timezone_name": "Asia/Tokyo",
        "market": "JP",
        "timeframe": "1d",
        "coverage": {"records": 6, "start": "2026-12-20", "end": "2026-12-25"},
        "schema_version": "2.1",
        "payload": {"records": [
            {"date": f"2026-12-{day:02d}", "open": 100 + day, "high": 102 + day,
             "low": 99 + day, "close": 101 + day, "volume": 1000 + day * 10}
            for day in range(20, 26)
        ]},
        "warnings": ["調整前価格を含む可能性"],
    })
    assert saved.status_code == 200, saved.text
    response = client.post("/api/v1/departments/market/analyze", json={
        "subject": subject,
        "dataset_ids": [saved.json()["dataset_id"]],
    })
    assert response.status_code == 200, response.text
    manifest = response.json()["report"]["body"]["input_dataset_manifest"][0]
    assert manifest["currency"] == "JPY"
    assert manifest["timezone"] == "Asia/Tokyo"
    assert manifest["market"] == "JP"
    assert manifest["timeframe"] == "1d"
    assert manifest["unit"] == "shares"
    assert manifest["coverage"] == {"records": 6, "start": "2026-12-20", "end": "2026-12-25"}
    assert manifest["schema_version"] == "2.1"
    assert manifest["warnings"] == ["調整前価格を含む可能性"]




def test_market_readiness_does_not_count_unrelated_or_unscoped_global_prices(client):
    unrelated = client.post("/api/v1/datasets", json={
        "dataset_type": "market",
        "subject": None,
        "provider": "ci-global-market",
        "data_as_of": "2026-12-30T00:00:00Z",
        "quality": "high",
        "status": "available",
        "coverage": {"records": 2},
        "payload": {"records": [
            {"date": "2026-12-29", "close": 100, "symbol": "^N225"},
            {"date": "2026-12-30", "close": 101},
        ]},
        "warnings": [],
    })
    assert unrelated.status_code == 200, unrelated.text

    response = client.get(
        "/api/v1/departments/readiness", params={"subject": "7203.T"}
    )
    assert response.status_code == 200, response.text
    market = next(
        item for item in response.json()["departments"]
        if item["department_id"] == "market"
    )
    assert market["missing_count"] == 1
    assert market["available"] == []

    matching = client.post("/api/v1/datasets", json={
        "dataset_type": "market",
        "subject": None,
        "provider": "ci-global-market",
        "data_as_of": "2026-12-31T00:00:00Z",
        "quality": "high",
        "status": "available",
        "coverage": {"records": 1},
        "payload": {"records": [
            {"date": "2026-12-31", "close": 2500, "symbol": "7203.T"},
        ]},
        "warnings": [],
    })
    assert matching.status_code == 200, matching.text

    response = client.get(
        "/api/v1/departments/readiness", params={"subject": "7203.T"}
    )
    assert response.status_code == 200, response.text
    market = next(
        item for item in response.json()["departments"]
        if item["department_id"] == "market"
    )
    assert market["missing_count"] == 0
    assert market["available"][0]["subject"] is None
    assert market["available"][0]["dataset_id"] == matching.json()["dataset_id"]



def test_department_readiness_does_not_count_partial_dataset_as_complete(client):
    saved = client.post("/api/v1/datasets", json={
        "dataset_type": "market",
        "subject": "READINESS-PARTIAL-TEST",
        "provider": "ci-partial",
        "data_as_of": "2026-12-31T00:00:00Z",
        "quality": "medium",
        "status": "partial",
        "coverage": {"records": 1},
        "payload": {"records": [{"date": "2026-12-31", "close": 100}]},
        "warnings": ["一部データ欠損"],
    })
    assert saved.status_code == 200, saved.text
    response = client.get(
        "/api/v1/departments/readiness",
        params={"subject": "READINESS-PARTIAL-TEST"},
    )
    assert response.status_code == 200, response.text
    market = next(
        item for item in response.json()["departments"]
        if item["department_id"] == "market"
    )
    assert market["available_count"] == 1
    assert market["partial_count"] == 1
    assert market["missing_count"] == 0
    assert market["readiness_state"] == "partial_data_present"
    assert response.json()["departments_with_complete_data"] == 0
    assert response.json()["departments_with_fresh_data"] == 0


def test_workspace_data_does_not_count_unrelated_global_market_prices(client):
    saved = client.post("/api/v1/datasets", json={
        "dataset_type": "market",
        "subject": None,
        "provider": "ci-workspace-global-market",
        "data_as_of": "2026-12-31T00:00:00Z",
        "quality": "high",
        "status": "available",
        "coverage": {"records": 1},
        "payload": {"records": [
            {"date": "2026-12-31", "close": 100, "symbol": "^N225"},
        ]},
        "warnings": [],
    })
    assert saved.status_code == 200, saved.text

    response = client.get(
        "/api/v1/departments/market/workspace-data",
        params={"subject": "WORKSPACE-TICKER-TEST"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["available_count"] == 0
    assert body["missing_count"] == 1
    assert body["available"] == []
    assert body["missing"] == ["market"]


def test_market_structure_readiness_accepts_any_one_supported_input_dataset(client):
    from datetime import datetime, timezone

    # Keep the fixture fresh regardless of when CI runs. A fixed historical
    # timestamp made this readiness test fail once the dataset crossed the
    # configured freshness threshold.
    observed_at = datetime.now(timezone.utc).replace(microsecond=0)
    saved = client.post("/api/v1/datasets", json={
        "dataset_type": "options_surface",
        "subject": None,
        "provider": "ci-market-structure-options",
        "data_as_of": observed_at.isoformat(),
        "quality": "high",
        "status": "available",
        "coverage": {"records": 1},
        "payload": {"records": [{"date": observed_at.date().isoformat(), "iv": 0.2}]},
        "warnings": [],
    })
    assert saved.status_code == 200, saved.text

    response = client.get("/api/v1/departments/readiness")
    assert response.status_code == 200, response.text
    item = next(x for x in response.json()["departments"] if x["department_id"] == "market_structure")
    assert item["required_count"] == 1
    assert item["available_count"] == 1
    assert item["missing_count"] == 0
    assert item["available_groups"][0]["matched_type"] == "options_surface"
    assert item["readiness_state"] == "data_requirements_met"


def test_optional_department_datasets_do_not_reduce_readiness_coverage(client):
    response = client.get("/api/v1/departments/readiness")
    assert response.status_code == 200, response.text
    sector = next(x for x in response.json()["departments"] if x["department_id"] == "sector")
    assert sector["required_count"] == 1
    assert sector["missing_count"] == 1
    assert set(sector["optional_missing"] + [x["dataset_type"] for x in sector["optional_available"]]) == {"market", "fundamental", "flow", "earnings"}

def test_research_package_handoff_preserves_metadata_and_ai_interpretation_rules(client):
    dataset = client.post("/api/v1/datasets", json={
        "dataset_type": "macro",
        "subject": None,
        "provider": "ci-handoff-provider",
        "data_as_of": "2026-12-31T00:00:00Z",
        "quality": "high",
        "status": "available",
        "unit": "percent",
        "currency": "JPY",
        "timezone_name": "Asia/Tokyo",
        "market": "GLOBAL",
        "timeframe": "monthly",
        "coverage": {"records": 12, "start": "2026-01-01", "end": "2026-12-31"},
        "payload": {"records": [{"date": "2026-12-31", "value": 1.25}]},
        "warnings": ["公表値の改定可能性あり"],
    })
    assert dataset.status_code == 200, dataset.text

    report = client.post("/api/v1/reports", json={
        "department_id": "macro",
        "title": "Macro handoff test",
        "subject": None,
        "period_start": "2026-01-01",
        "period_end": "2026-12-31",
        "status": "available",
        "input_dataset_ids": [dataset.json()["dataset_id"]],
        "upstream_report_ids": [],
        "body": {
            "analysis": {"signal": "neutral"},
            "evidence": [{"dataset_id": dataset.json()["dataset_id"], "value": 1.25}],
            "diagnostics": {"sample_size": 12},
        },
        "methodology": "CI methodology",
        "limitations": ["サンプル数に制約あり"],
    })
    assert report.status_code == 200, report.text

    package = client.post("/api/v1/research-packages/build", json={
        "report_ids": [report.json()["report_id"]],
        "include_lineage": True,
    })
    assert package.status_code == 200, package.text
    package_body = package.json()
    instructions = package_body["interpretation_instructions"]
    assert any("不一致を保持" in item for item in instructions)
    assert any("為替レート" in item for item in instructions)
    assert any("欠損値をゼロ" in item for item in instructions)
    assert package_body["datasets"][0]["coverage"]["records"] == 12
    assert package_body["datasets"][0]["schema_version"]
    assert package_body["reports"][0]["body"]["evidence"][0]["value"] == 1.25

    exported = client.post("/api/v1/research-packages/export-markdown", json={
        "report_ids": [report.json()["report_id"]],
        "include_lineage": True,
    })
    assert exported.status_code == 200, exported.text
    markdown = exported.json()["content"]
    assert "Period: 2026-01-01" in markdown and " to 2026-12-31" in markdown
    assert '"records": 12' in markdown
    assert "Schema version:" in markdown
    assert "Market / timeframe: GLOBAL / monthly" in markdown
    assert "公表値の改定可能性あり" in markdown
    assert '"sample_size": 12' in markdown
    assert all(instruction in markdown for instruction in instructions)



def test_report_write_rejects_excessive_lineage_reference_lists(client):
    base = {
        "department_id": "market",
        "title": "Oversized references",
        "subject": "REFERENCE-LIMIT-TEST",
        "status": "available",
        "body": {"analysis": {}},
        "methodology": "CI",
        "limitations": [],
    }
    too_many_datasets = client.post("/api/v1/reports", json={
        **base,
        "input_dataset_ids": [f"missing-dataset-{index}" for index in range(501)],
        "upstream_report_ids": [],
    })
    assert too_many_datasets.status_code == 422

    too_many_reports = client.post("/api/v1/reports", json={
        **base,
        "input_dataset_ids": [],
        "upstream_report_ids": [f"missing-report-{index}" for index in range(101)],
    })
    assert too_many_reports.status_code == 422


def test_market_structure_analysis_receives_all_available_required_group_datasets(client):
    subject = "JP_INDEX_MULTI_SOURCE"
    dataset_ids = []
    for dataset_type in ("futures", "options_surface", "positioning"):
        saved = client.post("/api/v1/datasets", json={
            "dataset_type": dataset_type,
            "subject": subject,
            "provider": f"ci-{dataset_type}",
            "data_as_of": "2027-01-01T00:00:00Z",
            "quality": "high",
            "status": "available",
            "coverage": {"records": 1},
            "payload": {"records": []},
            "warnings": [],
        })
        assert saved.status_code == 200, saved.text
        dataset_ids.append(saved.json()["dataset_id"])

    response = client.post("/api/v1/departments/market_structure/analyze", json={
        "subject": subject,
    })
    assert response.status_code == 200, response.text
    manifest_ids = {
        item["dataset_id"]
        for item in response.json()["report"]["body"]["input_dataset_manifest"]
    }
    assert set(dataset_ids).issubset(manifest_ids)



def test_macro_fetch_request_accepts_eight_digit_daily_periods():
    from app.routes import MacroDataFetchRequest

    request = MacroDataFetchRequest(
        db_name="FM08",
        series_codes=["FXERD05"],
        frequency="D",
        start_period="20250101",
        end_period="20261231",
    )
    assert request.start_period == "20250101"
    assert request.end_period == "20261231"


def test_macro_fetch_request_still_accepts_six_digit_monthly_periods():
    from app.routes import MacroDataFetchRequest

    request = MacroDataFetchRequest(
        db_name="MD02",
        series_codes=["MAM1YAM2M2MO"],
        frequency="M",
        start_period="202501",
        end_period="202612",
    )
    assert request.start_period == "202501"
    assert request.end_period == "202612"


def test_jpx_weekly_import_endpoint_saves_market_wide_flow(client):
    response = client.post("/api/v1/data/import/jpx/weekly", json={
        "observation_date": "2026-12-18",
        "period_start": "2026-12-14",
        "market_segment": "TSE_PRIME",
        "source_unit": "million_jpy",
        "records": [
            {"participant": "海外投資家", "buy_value": 1200, "sell_value": 900},
            {"participant": "個人", "buy_value": 400, "sell_value": 550},
        ],
    })
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["scope"] == "market_wide"
    assert body["saved_records"] == 2
    assert body["dataset"]["symbol"] is None
    assert body["dataset"]["market"] == "JP"
    assert body["dataset"]["payload"]["records"][0]["net_flow"] == 300
    assert body["dataset"]["unit"] == "million_jpy"
    assert body["dataset"]["payload"]["source_unit"] == "million_jpy"
    assert body["dataset"]["payload"]["records"][0]["unit"] == "million_jpy"
    assert body["automatic_order_execution"] is False


def test_jpx_weekly_import_endpoint_rejects_mixed_market_segments(client):
    response = client.post("/api/v1/data/import/jpx/weekly", json={
        "observation_date": "2026-12-18",
        "market_segment": "ALL_MARKETS",
        "records": [{"participant": "海外投資家", "net_flow": 10}],
    })
    assert response.status_code == 400


def test_research_package_build_reports_missing_explicit_ids_even_without_lineage(client):
    response = client.post("/api/v1/research-packages/build", json={
        "report_ids": ["missing-explicit-report"],
        "dataset_ids": ["missing-explicit-dataset"],
        "include_lineage": False,
    })

    assert response.status_code == 200, response.text
    package = response.json()
    assert package["missing_report_ids"] == ["missing-explicit-report"]
    assert package["missing_dataset_ids"] == ["missing-explicit-dataset"]
    issue = next(
        item for item in package["review"]["issues"]
        if item["type"] == "missing_lineage_references"
    )
    assert {item["missing_reference_id"] for item in issue["details"]} == {
        "missing-explicit-report", "missing-explicit-dataset",
    }


def test_department_report_status_preserves_analyzer_detected_data_issues(client):
    subject = "RISK-ANALYZER-PARTIAL-STATUS"
    records = [
        {
            "date": f"2026-12-{day:02d}",
            "open": 99 + day,
            "high": 101 + day,
            "low": 98 + day,
            "close": 100 + day,
            "volume": 1000,
        }
        for day in range(10, 32)
    ]
    records.append({
        "date": "2026-12-31",
        "open": 130, "high": 140, "low": 120, "close": 135, "volume": 2000,
    })
    saved = client.post("/api/v1/datasets", json={
        "dataset_type": "market",
        "subject": subject,
        "provider": "ci-test",
        "data_as_of": "2026-12-31T00:00:00Z",
        "quality": "high",
        "status": "available",
        "coverage": {"records": len(records)},
        "payload": {"records": records},
        "warnings": [],
    })
    assert saved.status_code == 200, saved.text

    response = client.post(
        "/api/v1/departments/risk/analyze",
        json={"subject": subject},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["analysis"]["data_status"] == "partial"
    assert body["status"] == "partial"
    assert "duplicate_date_rows" in body["analysis"]["metrics"]
