"""複数の移動平均パラメータを同一条件で比較する。"""
from .strategy import generate_signals
from .simulator import run_backtest
from .metrics import annualized_return, annualized_volatility, max_drawdown, sharpe_ratio

DEFAULT_PARAMETER_SETS = [(10, 30), (10, 50), (20, 50), (20, 60), (30, 100)]


def compare_parameters(records, parameter_sets=None, initial_capital=1_000_000,
                       commission_rate=0.001, slippage_rate=0.0005,
                       lot_size=100, periods_per_year=252):
    """同一データ期間で比較する。結果の順位は学習・検証期間を分けて再確認すること。"""
    if (isinstance(periods_per_year, bool)
        or not isinstance(periods_per_year, int) or periods_per_year <= 0):
        raise ValueError("periods_per_year must be a positive integer")

    selected_sets = DEFAULT_PARAMETER_SETS if parameter_sets is None else parameter_sets
    if not isinstance(selected_sets, (list, tuple)) or not selected_sets:
        raise ValueError("parameter_sets must be a non-empty list or tuple")

    normalized_sets = []
    for pair in selected_sets:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ValueError("each parameter set must contain short_window and long_window")
        short_window, long_window = pair
        if (isinstance(short_window, bool) or isinstance(long_window, bool)
            or not isinstance(short_window, int) or not isinstance(long_window, int)
            or short_window <= 0 or long_window <= short_window):
            raise ValueError("each parameter set must satisfy 0 < short_window < long_window")
        normalized = (short_window, long_window)
        if normalized in normalized_sets:
            raise ValueError(f"duplicate parameter set: {normalized}")
        normalized_sets.append(normalized)

    results = []
    for short_window, long_window in normalized_sets:
        signals = generate_signals(records, short_window, long_window)
        sim = run_backtest(
            records, signals, initial_capital, commission_rate,
            slippage_rate, lot_size,
        )
        equity = [point["equity"] for point in sim["curve"]]
        rets = (
            [equity[0] / initial_capital - 1]
            + [equity[i] / equity[i - 1] - 1 for i in range(1, len(equity))]
        ) if equity else []
        results.append({
            "short_window": short_window,
            "long_window": long_window,
            "total_return": sim["total_return"],
            "annualized_return": annualized_return(rets, periods_per_year),
            "volatility": annualized_volatility(rets, periods_per_year),
            "sharpe": sharpe_ratio(rets, periods_per_year=periods_per_year),
            "max_drawdown": max_drawdown(rets),
            "final_equity": sim["final_equity"],
            "trades": sim["trades"],
            "curve": sim["curve"],
            "ranking_basis": "same_sample_sharpe",
            "selection_warning": "同一期間内の順位です。パラメータ選択には独立した検証期間・ウォークフォワード検証が必要です。",
        })
    return sorted(results, key=lambda item: item["sharpe"], reverse=True)
