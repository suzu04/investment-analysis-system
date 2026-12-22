"""翌営業日始値で約定するロングオンリーの簡易バックテスト。"""
import math

def run_backtest(records: list[dict], signals: list[dict],
                 initial_capital: float = 1_000_000, commission_rate: float = 0.001,
                 slippage_rate: float = 0.0005, lot_size: int = 100) -> dict:
    if not math.isfinite(initial_capital) or initial_capital <= 0:
        raise ValueError("initial_capital must be positive and finite")
    for name, value in (("commission_rate", commission_rate), ("slippage_rate", slippage_rate)):
        if not math.isfinite(value) or not 0 <= value < 1: raise ValueError(f"{name} must be in [0, 1)")
    if isinstance(lot_size, bool) or not isinstance(lot_size, int) or lot_size <= 0:
        raise ValueError("lot_size must be a positive integer")
    rows = sorted((dict(r) for r in records), key=lambda r: str(r.get("date", "")))
    if any(not {"date", "open", "close"}.issubset(r) for r in rows):
        raise ValueError("each record must contain date, open and close")
    dates = [str(r["date"]) for r in rows]
    if len(set(dates)) != len(dates): raise ValueError("record dates must be unique")
    for r in rows:
        for k in ("open", "close"):
            r[k] = float(r[k])
            if not math.isfinite(r[k]) or r[k] <= 0: raise ValueError(f"{k} must be positive and finite")
    indices = {d:i for i,d in enumerate(dates)}
    scheduled = {}
    for sig in signals:
        d, action = str(sig.get("date")), sig.get("action")
        if d not in indices: raise ValueError(f"signal date not found in records: {d}")
        if action not in ("buy", "sell"): raise ValueError("signal action must be buy or sell")
        fill = indices[d] + 1
        if fill < len(rows):
            if fill in scheduled: raise ValueError("multiple signals map to the same execution date")
            scheduled[fill] = action
    cash, shares, trades, curve = float(initial_capital), 0, [], []
    for i, r in enumerate(rows):
        action = scheduled.get(i)
        if action == "buy" and shares == 0:
            price = r["open"] * (1 + slippage_rate)
            qty = int(cash // (price * (1 + commission_rate) * lot_size)) * lot_size
            if qty:
                fee = price * qty * commission_rate
                cash -= price * qty + fee
                shares = qty
                trades.append({"date":r["date"],"action":"buy","price":price,"shares":qty,"fee":fee})
        elif action == "sell" and shares:
            price = r["open"] * (1 - slippage_rate)
            fee = price * shares * commission_rate
            cash += price * shares - fee
            trades.append({"date":r["date"],"action":"sell","price":price,"shares":shares,"fee":fee})
            shares = 0
        equity = cash + shares * r["close"]
        if cash < -1e-7 or shares < 0: raise RuntimeError("portfolio invariant violated")
        curve.append({"date":r["date"],"cash":cash,"shares":shares,"close":r["close"],"equity":equity})
    final = curve[-1]["equity"] if curve else float(initial_capital)
    return {"initial_capital":float(initial_capital),"final_equity":final,
            "total_return":final/initial_capital-1,"cash":cash,"shares":shares,
            "trades":trades,"curve":curve,
            "completed_round_trips":sum(t["action"]=="sell" for t in trades),
            "open_position_shares":shares}
