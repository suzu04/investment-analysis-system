"""バックテストの基本統計。リターンは小数（0.01=1%）で入力する。"""
import math

import numpy as np


def _returns(values):
    try:
        arr = np.asarray(values, dtype=float)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("returns must be a finite one-dimensional series") from exc
    if arr.ndim != 1 or not np.all(np.isfinite(arr)):
        raise ValueError("returns must be a finite one-dimensional series")
    if np.any(arr < -1):
        raise ValueError("a period return cannot be below -100%")
    return arr


def _periods(periods_per_year):
    if (isinstance(periods_per_year, bool)
        or not isinstance(periods_per_year, int)
        or periods_per_year <= 0):
        raise ValueError("periods_per_year must be a positive integer")
    return periods_per_year


def max_drawdown(returns):
    values = _returns(returns)
    if values.size == 0:
        return 0.0
    equity = np.cumprod(1 + values)
    peaks = np.maximum.accumulate(np.concatenate(([1.0], equity)))[1:]
    return float(np.min(equity / peaks - 1))


def total_return(returns):
    values = _returns(returns)
    return float(np.prod(1 + values) - 1) if values.size else 0.0


def annualized_return(returns, periods_per_year=252):
    values = _returns(returns)
    periods = _periods(periods_per_year)
    if values.size == 0:
        return 0.0
    growth = float(np.prod(1 + values))
    return float(growth ** (periods / values.size) - 1) if growth > 0 else -1.0


def annualized_volatility(returns, periods_per_year=252):
    values = _returns(returns)
    periods = _periods(periods_per_year)
    return float(np.std(values, ddof=1) * np.sqrt(periods)) if values.size > 1 else 0.0


def sharpe_ratio(returns, risk_free_rate=0.0, periods_per_year=252):
    values = _returns(returns)
    periods = _periods(periods_per_year)
    if (isinstance(risk_free_rate, bool)
        or not isinstance(risk_free_rate, (int, float))
        or not math.isfinite(risk_free_rate)
        or risk_free_rate <= -1):
        raise ValueError("risk_free_rate must be finite and greater than -1")
    periodic_rf = (1 + risk_free_rate) ** (1 / periods) - 1
    excess = values - periodic_rf
    std = np.std(excess, ddof=1) if len(excess) > 1 else 0.0
    return float(np.mean(excess) / std * np.sqrt(periods)) if std > 0 else 0.0
