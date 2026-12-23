from unittest.mock import Mock

import pytest
import requests

from investment_system.data.providers.jquants_fundamental import (
    JQuantsDataError,
    fetch_latest_financials,
    normalize_financial_records,
)


def _row(date, fiscal_end, sales, op, roe="0.12", period="FY", np="100", eps="100.5", cfo="120"):
    return {
        "DiscDate": date, "DiscTime": "15:00:00", "DiscNo": date.replace("-", ""),
        "Code": "72030", "CurPerType": period, "CurFYEn": fiscal_end,
        "CurPerSt": fiscal_end[:4] + "-04-01", "CurPerEn": fiscal_end,
        "Sales": str(sales), "OP": str(op), "NP": str(np),
        "EPS": str(eps), "TA": "1000", "Eq": "500", "EqAR": "0.5",
        "BPS": "900", "CFO": str(cfo), "CFI": "-50", "CFF": "-20",
        "ROE": roe, "FSales": "1200", "FOP": "130", "FNP": "110",
        "FEPS": "110", "FDivAnn": "80", "FPayoutRatioAnn": "0.3",
    }


def test_normalize_financials_compares_same_period_type_prior_fiscal_year():
    rows = [
        _row("2025-05-10", "2025-03-31", 1000, 100, np=80, eps=80),
        _row("2026-05-10", "2026-03-31", 1200, 150, np=100, eps=100),
    ]
    result = normalize_financial_records(rows)
    latest = result["latest"]
    assert latest["revenue_growth"] == pytest.approx(0.2)
    assert latest["operating_profit_growth"] == pytest.approx(0.5)
    assert latest["net_income_growth"] == pytest.approx(0.25)
    assert latest["earnings_growth"] == pytest.approx(0.25)
    assert latest["eps_growth"] == pytest.approx(0.25)
    assert latest["operating_margin"] == pytest.approx(0.125)
    assert latest["operating_margin_change"] == pytest.approx(0.025)
    assert latest["debt_to_equity"] == pytest.approx(1.0)
    assert latest["operating_cash_flow_to_net_income"] == pytest.approx(1.2)
    assert latest["roe"] == pytest.approx(0.12)
    assert latest["equity_ratio"] == pytest.approx(0.5)
    assert latest["forecast_annual_dividend"] == pytest.approx(80)
    assert result["data_as_of"] == "2026-05-10"
    assert "期首からの累計値" in result["warnings"][1]


def test_normalize_financials_does_not_compare_different_period_types():
    rows = [
        _row("2025-05-10", "2025-03-31", 1000, 100, period="FY", np=80),
        _row("2026-02-10", "2026-03-31", 900, 90, period="3Q", np=100),
    ]
    latest = normalize_financial_records(rows)["latest"]
    assert latest["revenue_growth"] is None
    assert latest["operating_profit_growth"] is None
    assert latest["net_income_growth"] is None
    assert latest["earnings_growth"] is None


def test_fetch_requires_api_key_without_making_request(monkeypatch):
    monkeypatch.delenv("JQUANTS_API_KEY", raising=False)
    session = Mock()
    with pytest.raises(JQuantsDataError, match="未設定"):
        fetch_latest_financials(api_key=None, session=session)
    session.get.assert_not_called()


def test_fetch_uses_v2_api_key_header_and_pagination():
    first = Mock()
    first.raise_for_status.return_value = None
    first.json.return_value = {
        "data": [_row("2025-05-10", "2025-03-31", 1000, 100)],
        "pagination_key": "next-page",
    }
    second = Mock()
    second.raise_for_status.return_value = None
    second.json.return_value = {
        "data": [_row("2026-05-10", "2026-03-31", 1200, 150)],
    }
    session = Mock()
    session.get.side_effect = [first, second]

    result = fetch_latest_financials(api_key="secret-test-key", session=session)
    assert result["source"] == "jquants_api_v2"
    assert result["symbol"] == "7203.T"
    assert result["latest"]["revenue_growth"] == pytest.approx(0.2)
    assert session.get.call_count == 2
    assert session.get.call_args_list[0].kwargs["headers"] == {"x-api-key": "secret-test-key"}
    assert session.get.call_args_list[1].kwargs["params"]["pagination_key"] == "next-page"


def test_fetch_masks_auth_failure():
    response = Mock()
    response.status_code = 401
    error = requests.HTTPError("sensitive response", response=response)
    failed = Mock()
    failed.raise_for_status.side_effect = error
    session = Mock()
    session.get.return_value = failed
    with pytest.raises(JQuantsDataError, match="無効"):
        fetch_latest_financials(api_key="secret-test-key", session=session)
