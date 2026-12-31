from investment_system.departments.research_pack import review_research_package


def test_review_flags_opposing_signals_without_resolving_them():
    package = {"reports": [
        {"report_id": "r1", "department_id": "market", "subject": "7203.T", "status": "available",
         "body": {"analysis": {"signal": "bullish"}}, "limitations": []},
        {"report_id": "r2", "department_id": "flows", "subject": "7203.T", "status": "available",
         "body": {"analysis": {"signal": "bearish"}}, "limitations": []},
    ], "datasets": []}
    result = review_research_package(package)
    assert result["signal_distribution"] == {"bullish": 1, "bearish": 1}
    assert any(x["type"] == "directional_disagreement" for x in result["issues"])


def test_review_flags_mixed_subjects_and_duplicate_departments():
    package = {"reports": [
        {"report_id": "r1", "department_id": "market", "subject": "7203.T", "status": "available", "body": {}},
        {"report_id": "r2", "department_id": "market", "subject": "AAPL", "status": "partial", "body": {}},
    ], "datasets": []}
    result = review_research_package(package)
    types = {x["type"] for x in result["issues"]}
    assert "mixed_subjects" in types and "multiple_reports_same_department" in types
    assert result["unverified_items"][0]["type"] == "report_status"


def test_review_preserves_limitations_and_dataset_warnings():
    package = {"reports": [{"report_id": "r1", "department_id": "company", "subject": "7203.T",
        "status": "available", "body": {}, "limitations": ["財務データは四半期ベース"]}],
        "datasets": [{"dataset_id": "d1", "dataset_type": "market", "status": "partial",
                      "quality": "low", "warnings": ["一部欠損"]}]}
    result = review_research_package(package)
    assert result["limitations"][0]["text"] == "財務データは四半期ベース"
    assert any(x["type"] == "dataset_warning" for x in result["unverified_items"])
    assert any(x["type"] == "dataset_quality_or_status" for x in result["unverified_items"])


def test_review_handles_empty_package():
    result = review_research_package({"reports": [], "datasets": []})
    assert result["report_count"] == 0 and result["issues"] == []
