"""複数の移動平均パラメータを同一条件で比較する。"""
from .strategy import generate_signals
from .simulator import run_backtest
from .metrics import annualized_return, annualized_volatility, max_drawdown, sharpe_ratio

DEFAULT_PARAMETER_SETS = [(10,30),(10,50),(20,50),(20,60),(30,100)]

def compare_parameters(records, parameter_sets=None, initial_capital=1_000_000,
                       commission_rate=0.001, slippage_rate=0.0005,
                       lot_size=100, periods_per_year=252):
    results = []
    for short_window, long_window in (parameter_sets or DEFAULT_PARAMETER_SETS):
        signals = generate_signals(records, short_window, long_window)
        sim = run_backtest(records, signals, initial_capital, commission_rate, slippage_rate, lot_size)
        equity = [p["equity"] for p in sim["curve"]]
        rets = ([equity[0]/initial_capital-1] + [equity[i]/equity[i-1]-1 for i in range(1,len(equity))]) if equity else []
        results.append({"short_window":short_window,"long_window":long_window,
            "total_return":sim["total_return"],
            "annualized_return":annualized_return(rets,periods_per_year),
            "volatility":annualized_volatility(rets,periods_per_year),
            "sharpe":sharpe_ratio(rets,periods_per_year=periods_per_year),
            "max_drawdown":max_drawdown(rets),"final_equity":sim["final_equity"],
            "trades":sim["trades"],"curve":sim["curve"]})
    return sorted(results,key=lambda x:x["sharpe"],reverse=True)
