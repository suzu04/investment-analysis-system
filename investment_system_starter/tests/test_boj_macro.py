from datetime import date
from unittest.mock import Mock

import pytest

from investment_system.data.providers.boj_macro import (
    BOJDataError,
    _extract_points,
    fetch_latest_macro,
)


def test_extract_points_parses_boj_json_and_skips_missing_values():
    payload = {
        "STATUS": 200,
        "RESULTSET": [{
            "VALUES": {
                "SURVEY_DATES": [20260101, 20260102, 20260103],
                "VALUES": [1.0, None, "1.25"],
            }
        }],
    }
    assert _extract_points(payload, "daily") == [
        (date(2026, 1, 1), 1.0),
        (date(2026, 1, 3), 1.25),
    ]


def test_extract_points_raises_for_boj_error():
    with pytest.raises(BOJDataError, match="status=400"):
        _extract_points(
            {"STATUS": 400, "MESSAGE": "invalid code"},
            "daily",
        )


def test_fetch_latest_macro_builds_normalized_record():
    def response(points):
        item = Mock()
        item.raise_for_status.return_value = None
        item.json.return_value = {
            "STATUS": 200,
            "RESULTSET": [{
                "VALUES": {
                    "SURVEY_DATES": [p[0] for p in points],
                    "VALUES": [p[1] for p in points],
                }
            }],
        }
        return item

    session = Mock()
    session.get.side_effect = [
        response([("20261201", 0.50), ("20261202", 0.60)]),
        response([("20261201", 150.0), ("20261202", 153.0)]),
        response([("20261101", 2.1), ("20261201", 2.3)]),
        response([("20261101", 1.2), ("20261201", 1.4)]),
    ]

    result = fetch_latest_macro(as_of=date(2026, 12, 23), session=session)

    assert result["source"] == "boj_time_series_api"
    assert result["series_count"] == 4
    assert len(result["records"]) == 1
    record = result["records"][0]
    assert record["policy_rate_level"] == 0.60
    assert record["policy_rate_change"] == pytest.approx(0.10)
    assert record["usd_jpy"] == 153.0
    assert record["fx_change_pct"] == pytest.approx(2.0)
    assert record["producer_price_inflation"] == 2.3
    assert record["money_supply_growth_pct"] == 1.4
    assert record["observation_dates"]["producer_price_inflation"] == "2026-12-01"
    assert session.get.call_count == 4
