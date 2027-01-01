from pathlib import Path


def test_research_dashboard_exposes_database_backtesting_workflow():
    dashboard = (
        Path(__file__).resolve().parents[1] / "app" / "dashboard.html"
    ).read_text(encoding="utf-8")

    assert 'id="backtestForm"' in dashboard
    assert 'id="backtestResult"' in dashboard
    assert 'API+"/backtesting/run"' in dashboard
    assert 'name="risk_free_rate"' in dashboard
    assert 'risk_free_rate:Number(values.get("risk_free_rate"))' in dashboard
    assert "買い持ち比較" in dashboard
    assert '年率換算基準: "+data.strategy.periods_per_year+"期間/年' in dashboard
    assert "自動発注は行いません" in dashboard


def test_dashboard_initializes_backtest_dates_in_local_timezone_and_scoped_form():
    dashboard = Path(__file__).resolve().parents[1] / "app" / "dashboard.html"
    source = dashboard.read_text(encoding="utf-8")

    assert "const localDate=value=>" in source
    assert """document.querySelector('#backtestForm [name="start"]')""" in source
    assert """document.querySelector('#backtestForm [name="end"]')""" in source
    assert """document.querySelector('#fetchForm [name="start"]').value""" in source
    assert """document.querySelector('#fetchForm [name="end"]').value""" in source
    assert """document.querySelector('#fetchForm [name="market"]').value""" in source
    assert "document.querySelector('[name=\"start\"]').value=start" not in source
    assert "document.querySelector('[name=\"end\"]').value=end" not in source


def test_dashboard_renders_backtest_result_lines_as_actual_newlines():
    dashboard = Path(__file__).resolve().parents[1] / "app" / "dashboard.html"
    source = dashboard.read_text(encoding="utf-8")

    assert 'trades.join("\\n")' in source
    assert '].join("\\n")' in source
    assert 'trades.join("\\\\n")' not in source
