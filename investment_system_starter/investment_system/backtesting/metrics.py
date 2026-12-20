import numpy as np

def max_drawdown(returns):
    values = np.asarray(returns, dtype=float)
    if values.size == 0:
        return 0.0
    equity = np.cumprod(1 + values)
    peaks = np.maximum.accumulate(equity)
    drawdowns = equity / peaks - 1
    return float(drawdowns.min())
