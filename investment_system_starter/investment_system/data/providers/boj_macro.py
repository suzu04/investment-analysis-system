"""日本銀行時系列統計APIから日本の主要マクロ指標を取得する。"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

import requests


BASE_URL = "https://www.stat-search.boj.or.jp/api/v1/getDataCode"
SOURCE = "boj_time_series_api"

# APIに指定するのはDB名を除いた系列コード。
SERIES = {
    "policy_rate": {
        "db": "FM01",
        "code": "STRDCLUCON",
        "label": "無担保コールO/N物レート（日次）",
        "frequency": "daily",
    },
    "usd_jpy": {
        "db": "FM08",
        "code": "FXERD04",
        "label": "東京市場ドル・円スポット17時（日次）",
        "frequency": "daily",
    },
    "producer_price_inflation": {
        "db": "PR01",
        "code": "PRCG20_2200000000%",
        "label": "国内企業物価指数・総平均（前年比）",
        "frequency": "monthly",
    },
    "money_supply_growth_pct": {
        "db": "MD02",
        "code": "MAM1YAM2M2MO",
        "label": "M2・平残前年比",
        "frequency": "monthly",
    },
}

WARNINGS = [
    "日本銀行の公式時系列統計APIを利用しています。",
    "国内企業物価指数は企業間取引の物価指標であり、消費者物価指数（CPI）ではありません。",
    "政策金利変化と為替変化は直近約1か月の観測値差から算出しています。",
    "各系列の公表頻度・公表日は異なるため、指標ごとの観測日を確認してください。",
    "本データだけで景気・株価の方向を断定できません。GDP・雇用統計等は別途接続が必要です。",
]


class BOJDataError(RuntimeError):
    """日本銀行APIの取得・応答解析エラー。"""


def _as_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if result == result and abs(result) != float("inf") else None


def _parse_period(value: Any, frequency: str) -> date | None:
    text = str(value).strip()
    try:
        if frequency == "daily" and len(text) == 8:
            return datetime.strptime(text, "%Y%m%d").date()
        if frequency == "monthly" and len(text) == 6:
            return date(int(text[:4]), int(text[4:]), 1)
    except ValueError:
        return None
    return None


def _extract_points(payload: dict[str, Any], frequency: str) -> list[tuple[date, float]]:
    if payload.get("STATUS") != 200:
        raise BOJDataError(
            f"BOJ API error: status={payload.get('STATUS')}, "
            f"message={payload.get('MESSAGE', 'unknown')}"
        )
    resultset = payload.get("RESULTSET")
    if not isinstance(resultset, list):
        raise BOJDataError("BOJ API response has no RESULTSET list")

    points: list[tuple[date, float]] = []
    for series in resultset:
        values = series.get("VALUES", {})
        if not isinstance(values, dict):
            continue
        dates = values.get("SURVEY_DATES", [])
        observations = values.get("VALUES", [])
        if not isinstance(dates, list) or not isinstance(observations, list):
            continue
        for period, raw_value in zip(dates, observations):
            parsed_date = _parse_period(period, frequency)
            parsed_value = _as_float(raw_value)
            if parsed_date is not None and parsed_value is not None:
                points.append((parsed_date, parsed_value))
    points.sort(key=lambda item: item[0])
    # 重複期があれば最後に返された値を採用する。
    deduplicated: dict[date, float] = {}
    for period, value in points:
        deduplicated[period] = value
    return sorted(deduplicated.items())


def _fetch_series(
    session: requests.Session,
    key: str,
    start_date: str,
    end_date: str,
) -> list[tuple[date, float]]:
    config = SERIES[key]
    params = {
        "format": "json",
        "lang": "jp",
        "db": config["db"],
        "startDate": start_date,
        "endDate": end_date,
        "code": config["code"],
    }
    try:
        response = session.get(
            BASE_URL,
            params=params,
            timeout=30,
            headers={"User-Agent": "investment-analysis-system/1.0"},
        )
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise BOJDataError(f"BOJ series fetch failed ({key}): {type(exc).__name__}") from exc
    if not isinstance(payload, dict):
        raise BOJDataError(f"BOJ API returned an invalid response ({key})")
    points = _extract_points(payload, config["frequency"])
    if not points:
        raise BOJDataError(f"BOJ API returned no usable observations ({key})")
    return points


def fetch_latest_macro(
    *,
    as_of: date | None = None,
    session: requests.Session | None = None,
) -> dict[str, Any]:
    """主要4系列を取得し、統合分析用の単一マクロ観測レコードを返す。"""
    end = as_of or date.today()
    start = date(end.year - 2, end.month, 1)
    start_yyyymm = start.strftime("%Y%m")
    end_yyyymm = end.strftime("%Y%m")

    own_session = session is None
    http = session or requests.Session()
    try:
        observations = {
            key: _fetch_series(http, key, start_yyyymm, end_yyyymm)
            for key in SERIES
        }
    finally:
        if own_session:
            http.close()

    policy = observations["policy_rate"]
    fx = observations["usd_jpy"]
    ppi = observations["producer_price_inflation"]
    money = observations["money_supply_growth_pct"]

    def one_month_change(points: list[tuple[date, float]]) -> float | None:
        if len(points) < 2:
            return None
        # 直近の観測日から20観測前（おおむね1か月前）との比較。
        previous = points[max(0, len(points) - 21)]
        latest = points[-1]
        return round(latest[1] - previous[1], 6)

    latest_policy = policy[-1]
    latest_fx = fx[-1]
    latest_ppi = ppi[-1]
    latest_money = money[-1]

    fx_change = None
    if len(fx) >= 2:
        prior_fx = fx[max(0, len(fx) - 21)][1]
        if prior_fx:
            fx_change = round((latest_fx[1] / prior_fx - 1) * 100, 6)

    record = {
        "policy_rate_level": latest_policy[1],
        "policy_rate_change": one_month_change(policy),
        "usd_jpy": latest_fx[1],
        "fx_change_pct": fx_change,
        "producer_price_inflation": latest_ppi[1],
        "money_supply_growth_pct": latest_money[1],
        "observation_dates": {
            "policy_rate": latest_policy[0].isoformat(),
            "usd_jpy": latest_fx[0].isoformat(),
            "producer_price_inflation": latest_ppi[0].isoformat(),
            "money_supply_growth_pct": latest_money[0].isoformat(),
        },
        "series": {
            key: {
                "db": config["db"],
                "code": config["code"],
                "label": config["label"],
                "latest_date": observations[key][-1][0].isoformat(),
                "latest_value": observations[key][-1][1],
            }
            for key, config in SERIES.items()
        },
    }
    if record["policy_rate_change"] is None:
        record.pop("policy_rate_change")
    if record["fx_change_pct"] is None:
        record.pop("fx_change_pct")

    data_as_of = max(
        latest_policy[0], latest_fx[0], latest_ppi[0], latest_money[0]
    )
    return {
        "source": SOURCE,
        "data_as_of": datetime.combine(data_as_of, datetime.min.time(), tzinfo=timezone.utc),
        "records": [record],
        "warnings": list(WARNINGS),
        "series_count": len(SERIES),
        "observation_dates": record["observation_dates"],
    }
