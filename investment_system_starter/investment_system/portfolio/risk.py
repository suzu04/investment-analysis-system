"""保有銘柄の価格系列からポートフォリオ全体の実現リスクを計算する。"""
import math
from typing import Any

import numpy as np


def calculate_portfolio_risk(
    price_records: dict[str, list[dict[str, Any]]],
    weights: dict[str, float],
    periods_per_year: int = 252,
    min_observations: int = 20,
) -> dict[str, Any]:
    """共通日付のリターンから共分散を計算。現金ウェイトはリスクゼロとして扱う。"""
    if isinstance(periods_per_year, bool) or not isinstance(periods_per_year, int) or periods_per_year <= 0:
        raise ValueError("periods_per_year must be a positive integer")
    if isinstance(min_observations, bool) or not isinstance(min_observations, int) or min_observations < 2:
        raise ValueError("min_observations must be an integer >= 2")
    if not weights or set(weights) != set(price_records):
        raise ValueError("weights and price_records must contain the same non-empty symbols")

    clean_weights = {}
    for symbol, value in weights.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"weight must be a finite non-negative number: {symbol}")
        value = float(value)
        if not math.isfinite(value) or value < 0:
            raise ValueError(f"weight must be a finite non-negative number: {symbol}")
        clean_weights[symbol] = value
    if sum(clean_weights.values()) > 1.0000001:
        raise ValueError("risky asset weights cannot exceed 100%")

    price_maps = {}
    for symbol, rows in price_records.items():
        prices = {}
        for row in rows:
            try:
                day = str(row["date"])[:10]
                close = row["close"]
                if isinstance(close, bool):
                    continue
                close = float(close)
                if not math.isfinite(close) or close <= 0:
                    continue
                prices[day] = close
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
        price_maps[symbol] = prices

    # 各銘柄で別々にリターンを作ってから日付を合わせると、
    # 欠損日の前後で異なる期間のリターンを同一日として比較してしまう。
    # 先に全銘柄共通の価格日を確定し、その同一期間からリターンを作る。
    common_price_dates = sorted(
        set.intersection(*(set(values) for values in price_maps.values()))
    )
    if len(common_price_dates) - 1 < min_observations:
        raise ValueError(
            f"共通日付のリターン観測数が不足しています: {max(0, len(common_price_dates)-1)} < {min_observations}"
        )

    symbols = list(clean_weights)
    price_matrix = np.asarray(
        [[price_maps[symbol][day] for symbol in symbols] for day in common_price_dates],
        dtype=float,
    )
    matrix = price_matrix[1:] / price_matrix[:-1] - 1
    common_dates = common_price_dates[1:]
    if not np.isfinite(matrix).all():
        raise ValueError("returns contain non-finite values")

    symbols = list(clean_weights)
    matrix = np.asarray(
        [[return_maps[symbol][day] for symbol in symbols] for day in common_dates],
        dtype=float,
    )
    if not np.isfinite(matrix).all():
        raise ValueError("returns contain non-finite values")

    covariance = np.cov(matrix, rowvar=False, ddof=1)
    if len(symbols) == 1:
        covariance = np.asarray([[float(covariance)]])
    weight_vector = np.asarray([clean_weights[symbol] for symbol in symbols], dtype=float)
    portfolio_variance = float(weight_vector @ covariance @ weight_vector) * periods_per_year
    portfolio_volatility = math.sqrt(max(0.0, portfolio_variance))
    asset_volatilities = {
        symbol: float(np.std(matrix[:, index], ddof=1) * math.sqrt(periods_per_year))
        for index, symbol in enumerate(symbols)
    }
    weighted_asset_volatility = sum(
        clean_weights[symbol] * asset_volatilities[symbol] for symbol in symbols
    )
    diversification_ratio = (
        weighted_asset_volatility / portfolio_volatility
        if portfolio_volatility > 0 else None
    )
    return {
        "portfolio_annualized_volatility": portfolio_volatility,
        "asset_annualized_volatility": asset_volatilities,
        "diversification_ratio": diversification_ratio,
        "weight_concentration_hhi": sum(value ** 2 for value in clean_weights.values()),
        "invested_weight": sum(clean_weights.values()),
        "cash_weight": max(0.0, 1.0 - sum(clean_weights.values())),
        "observations": len(common_dates),
        "periods_per_year": periods_per_year,
        "start_date": common_dates[0],
        "end_date": common_dates[-1],
        "symbols": symbols,
        "methodology": "共通取引日の日次終値リターン標本共分散。現金はリスクゼロとして扱う。",
    }
