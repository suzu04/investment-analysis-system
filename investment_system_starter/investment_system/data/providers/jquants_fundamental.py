"""J-Quants API V2 financial summary provider (Free-plan compatible)."""
from __future__ import annotations

import os
from datetime import date, datetime, timezone
from typing import Any

import requests


BASE_URL = "https://api.jquants.com/v2/fins/summary"
SOURCE = "jquants_api_v2"
DEFAULT_CODES = {"7203.T": "72030"}


class JQuantsDataError(RuntimeError):
    """J-Quants API or response error."""


def _number(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if result == result and abs(result) != float("inf") else None


def _growth(current: float | None, previous: float | None) -> float | None:
    if current is None or previous is None or previous == 0:
        return None
    return (current - previous) / abs(previous)


def _sort_key(row: dict[str, Any]) -> tuple[str, str, str]:
    # DiscNo is not a reliable chronology key; use disclosure date/time.
    return (
        str(row.get("DiscDate") or ""),
        str(row.get("DiscTime") or ""),
        str(row.get("DiscNo") or ""),
    )


def _select_comparable(rows: list[dict[str, Any]], latest: dict[str, Any]) -> dict[str, Any] | None:
    period_type = latest.get("CurPerType")
    fiscal_end = latest.get("CurFYEn")
    if not period_type or not fiscal_end:
        return None
    try:
        target_year = int(str(fiscal_end)[:4]) - 1
    except (TypeError, ValueError):
        return None
    candidates = []
    for row in rows:
        if row is latest or row.get("CurPerType") != period_type:
            continue
        try:
            row_year = int(str(row.get("CurFYEn"))[:4])
        except (TypeError, ValueError):
            continue
        if row_year == target_year:
            candidates.append(row)
    return max(candidates, key=_sort_key) if candidates else None


def normalize_financial_records(rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not rows:
        raise JQuantsDataError("J-Quants APIから財務データが返されませんでした。")

    ordered = sorted(rows, key=_sort_key)
    latest = ordered[-1]
    previous = _select_comparable(ordered, latest)

    sales = _number(latest.get("Sales"))
    operating_profit = _number(latest.get("OP"))
    net_income = _number(latest.get("NP"))
    eps = _number(latest.get("EPS"))
    total_assets = _number(latest.get("TA"))
    equity = _number(latest.get("Eq"))
    operating_cash_flow = _number(latest.get("CFO"))
    investing_cash_flow = _number(latest.get("CFI"))
    previous_sales = _number(previous.get("Sales")) if previous else None
    previous_op = _number(previous.get("OP")) if previous else None
    previous_np = _number(previous.get("NP")) if previous else None
    previous_eps = _number(previous.get("EPS")) if previous else None

    revenue_growth = _growth(sales, previous_sales)
    operating_profit_growth = _growth(operating_profit, previous_op)
    net_income_growth = _growth(net_income, previous_np)
    eps_growth = _growth(eps, previous_eps)
    operating_margin = operating_profit / sales if operating_profit is not None and sales else None
    net_margin = net_income / sales if net_income is not None and sales else None
    previous_operating_margin = (
        previous_op / previous_sales
        if previous_op is not None and previous_sales else None
    )
    previous_net_margin = (
        previous_np / previous_sales
        if previous_np is not None and previous_sales else None
    )
    operating_margin_change = (
        operating_margin - previous_operating_margin
        if operating_margin is not None and previous_operating_margin is not None else None
    )
    net_margin_change = (
        net_margin - previous_net_margin
        if net_margin is not None and previous_net_margin is not None else None
    )
    equity_ratio = _number(latest.get("EqAR"))
    debt_to_equity = (
        (total_assets - equity) / equity
        if total_assets is not None and equity is not None and equity > 0
        and total_assets >= equity else None
    )
    cash_flow_to_net_income = (
        operating_cash_flow / abs(net_income)
        if operating_cash_flow is not None and net_income is not None and net_income != 0 else None
    )
    free_cash_flow = (
        operating_cash_flow + investing_cash_flow
        if operating_cash_flow is not None and investing_cash_flow is not None else None
    )
    free_cash_flow_to_assets = (
        free_cash_flow / total_assets
        if free_cash_flow is not None and total_assets is not None and total_assets > 0 else None
    )

    normalized = {
        "disclosure_date": latest.get("DiscDate"),
        "disclosure_time": latest.get("DiscTime"),
        "disclosure_number": latest.get("DiscNo"),
        "document_type": latest.get("DocType"),
        "period_type": latest.get("CurPerType"),
        "period_start": latest.get("CurPerSt"),
        "period_end": latest.get("CurPerEn"),
        "fiscal_year_end": latest.get("CurFYEn"),
        "revenue": sales,
        "operating_profit": operating_profit,
        "ordinary_profit": _number(latest.get("OdP")),
        "net_income": net_income,
        "eps": eps,
        "total_assets": total_assets,
        "equity": equity,
        "equity_ratio": equity_ratio,
        "debt_to_equity": debt_to_equity,
        "bps": _number(latest.get("BPS")),
        "operating_cash_flow": operating_cash_flow,
        "investing_cash_flow": investing_cash_flow,
        "financing_cash_flow": _number(latest.get("CFF")),
        "cash_and_equivalents": _number(latest.get("CashEq")),
        "roe": _number(latest.get("ROE")),
        "forecast_revenue": _number(latest.get("FSales")),
        "forecast_operating_profit": _number(latest.get("FOP")),
        "forecast_net_income": _number(latest.get("FNP")),
        "forecast_eps": _number(latest.get("FEPS")),
        "forecast_annual_dividend": _number(latest.get("FDivAnn")),
        "forecast_payout_ratio": _number(latest.get("FPayoutRatioAnn")),
        "revenue_growth": revenue_growth,
        "operating_profit_growth": operating_profit_growth,
        "net_income_growth": net_income_growth,
        "eps_growth": eps_growth,
        # 旧APIとの互換名。earningsは純利益の成長率として統一する。
        "earnings_growth": net_income_growth,
        "operating_margin": operating_margin,
        "net_margin": net_margin,
        "operating_margin_change": operating_margin_change,
        "net_margin_change": net_margin_change,
        "operating_cash_flow_to_net_income": cash_flow_to_net_income,
        "free_cash_flow": free_cash_flow,
        "free_cash_flow_to_assets": free_cash_flow_to_assets,
        "comparable_period_disclosure_date": previous.get("DiscDate") if previous else None,
        "comparison_basis": "same_period_type_previous_fiscal_year_cumulative",
        "raw": latest,
    }
    return {
        "latest": normalized,
        "records": ordered,
        "data_as_of": latest.get("DiscDate"),
        "warnings": [
            "Freeプランの財務データは原則12週間遅延します。短期売買の最新決算検知には使用できません。",
            "Sales/OP/NP/EPSは四半期単体ではなく期首からの累計値です。成長率・利益率変化は同じ期間区分の前年累計値と比較しています。",
            "ROE・自己資本比率は開示値をそのまま使用します。業種差・会計基準・一時損益の補正は未実施です。",
            "J-Quantsの数値はXBRL由来です。PDF表示値と異なる場合や、XBRL未提出の開示が収録されない場合があります。",
        ],
    }


def fetch_latest_financials(
    symbol: str = "7203.T",
    code: str | None = None,
    api_key: str | None = None,
    session: Any = requests,
) -> dict[str, Any]:
    key = (api_key or os.getenv("JQUANTS_API_KEY") or "").strip()
    if not key:
        raise JQuantsDataError(
            "JQUANTS_API_KEYが未設定です。J-QuantsのFreeプランでAPIキーを発行し、環境変数に設定してください。"
        )
    issue_code = (code or DEFAULT_CODES.get(symbol) or "").strip()
    if len(issue_code) not in (4, 5) or not issue_code.isdigit():
        raise JQuantsDataError("銘柄コードは4桁または5桁の数字で指定してください。")

    rows: list[dict[str, Any]] = []
    pagination_key = None
    for _ in range(20):
        params = {"code": issue_code}
        if pagination_key:
            params["pagination_key"] = pagination_key
        try:
            response = session.get(
                BASE_URL,
                headers={"x-api-key": key},
                params=params,
                timeout=30,
            )
            response.raise_for_status()
            payload = response.json()
        except requests.RequestException as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if status in (401, 403):
                raise JQuantsDataError("J-Quants APIキーが無効か、利用権限がありません。") from exc
            if status == 429:
                raise JQuantsDataError("J-Quants APIのレート制限に達しました。時間をおいて再実行してください。") from exc
            raise JQuantsDataError(f"J-Quants API通信に失敗しました: {type(exc).__name__}") from exc
        except (ValueError, TypeError) as exc:
            raise JQuantsDataError("J-Quants APIのJSONレスポンスを読み取れませんでした。") from exc

        if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
            raise JQuantsDataError("J-Quants APIのレスポンス形式が想定と異なります。")
        rows.extend(item for item in payload["data"] if isinstance(item, dict))
        pagination_key = payload.get("pagination_key")
        if not pagination_key:
            break
    else:
        raise JQuantsDataError("財務データのページ数が上限を超えました。")

    result = normalize_financial_records(rows)
    result.update({
        "symbol": symbol,
        "code": issue_code,
        "source": SOURCE,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "quality": "medium",
        "status": "available",
    })
    return result
