from pathlib import Path


def test_research_dashboard_exposes_database_backtesting_workflow():
    dashboard = (
        Path(__file__).resolve().parents[1] / "app" / "dashboard.html"
    ).read_text(encoding="utf-8")

    assert 'id="backtestForm"' in dashboard
    assert 'id="backtestResult"' in dashboard
    assert 'API+"/backtesting/run"' in dashboard
    assert "買い持ち比較" in dashboard
    assert "自動発注は行いません" in dashboard
