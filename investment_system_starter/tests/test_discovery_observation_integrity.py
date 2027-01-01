from investment_system.departments.discovery import _latest_rows


def test_discovery_latest_rows_rejects_conflicting_same_date_observations():
    rows = _latest_rows([
        {"symbol": "7203.T", "date": "2026-12-30", "net_flow": 10},
        {"symbol": "7203.T", "date": "2026-12-31", "net_flow": 20},
        {"symbol": "7203.T", "date": "2026-12-31T12:00:00Z", "net_flow": 30},
        {"symbol": "6758.T", "date": "2026-12-31", "net_flow": 40},
    ])

    assert "7203.T" not in rows
    assert rows["6758.T"]["net_flow"] == 40


def test_discovery_latest_rows_rejects_mixed_dated_and_undated_observations():
    rows = _latest_rows([
        {"symbol": "7203.T", "date": "2026-12-31", "net_flow": 20},
        {"symbol": "7203.T", "net_flow": 30},
        {"symbol": "6758.T", "net_flow": 40},
    ])

    assert "7203.T" not in rows
    assert rows["6758.T"]["net_flow"] == 40


def test_discovery_latest_rows_allows_exact_duplicate_latest_observations():
    rows = _latest_rows([
        {"symbol": "7203.T", "date": "2026-12-30", "net_flow": 10},
        {"symbol": "7203.T", "date": "2026-12-31", "net_flow": 20},
        {"symbol": "7203.T", "date": "2026-12-31T23:00:00+00:00", "net_flow": 20},
    ])

    assert rows["7203.T"]["net_flow"] == 20
