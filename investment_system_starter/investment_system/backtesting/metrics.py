"""バックテストの基本統計。リターンは小数（0.01=1%）で入力する。"""
import numpy as np


def _returns(values):
    arr = np.asarray(values, dtype=float)
    if arr.ndim != 1 or not np.all(np.isfinite(arr)):
        raise ValueError("returns must be a finite one-dimensional series")
    if np.any(arr < -1):
        raise ValueError("a period return cannot be below -100%")
    return arr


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
    if periods_per_year <= 0:
        raise ValueError("periods_per_year must be positive")
    if values.size == 0:
        return 0.0
    growth = float(np.prod(1 + values))
    return float(growth ** (periods_per_year / values.size) - 1) if growth > 0 else -1.0


def annualized_volatility(returns, periods_per_year=252):
    values = _returns(returns)
    if periods_per_year <= 0:
        raise ValueError("periods_per_year must be positive")
    return float(np.std(values, ddof=1) * np.sqrt(periods_per_year)) if values.size > 1 else 0.0


def sharpe_ratio(returns, risk_free_rate=0.0, periods_per_year=252):
    values = _returns(returns)
    if periods_per_year <= 0:
        raise ValueError("periods_per_year must be positive")
    periodic_rf = (1 + risk_free_rate) ** (1 / periods_per_year) - 1
    excess = values - periodic_rf
    std = np.std(excess, ddof=1) if len(excess) > 1 else 0.0
    return float(np.mean(excess) / std * np.sqrt(periods_per_year)) if std > 0 else 0.0
