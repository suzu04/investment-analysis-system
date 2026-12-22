"""翌営業日始値で約定するロングオンリーの簡易バックテスト。"""
import math
from datetime import date


def _positive_finite(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a positive finite number")
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"{name} must be a positive finite number")
    return number


def run_backtest(records: list[dict], signals: list[dict],
                 initial_capital: float = 1_000_000, commission_rate: float = 0.001,
                 slippage_rate: float = 0.0005, lot_size: int = 100) -> dict:
    initial_capital = _positive_finite(initial_capital, "initial_capital")
    for name, value in (("commission_rate", commission_rate), ("slippage_rate", slippage_rate)):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{name} must be in [0, 1)")
        if not math.isfinite(value) or not 0 <= value < 1:
            raise ValueError(f"{name} must be in [0, 1)")
    if isinstance(lot_size, bool) or not isinstance(lot_size, int) or lot_size <= 0:
        raise ValueError("lot_size must be a positive integer")
    if not isinstance(records, list) or not isinstance(signals, list):
        raise ValueError("records and signals must be lists")

    if any(not isinstance(record, dict) for record in records):
        raise ValueError("each record must be a dictionary")
    rows = sorted((dict(record) for record in records), key=lambda row: str(row.get("date", "")))
    if any(not {"date", "open", "close"}.issubset(r) for r in rows):
        raise ValueError("each record must contain date, open and close")
    dates = [str(r["date"]) for r in rows]
    parsed_dates = []
    for value in dates:
        try:
            parsed_dates.append(date.fromisoformat(value[:10]))
        except (TypeError, ValueError):
            raise ValueError("record dates must be valid ISO dates")
    if len(set(parsed_dates)) != len(parsed_dates):
        raise ValueError("record dates must be unique")
    for r in rows:
        r["open"] = _positive_finite(r["open"], "open")
        r["close"] = _positive_finite(r["close"], "close")

    indices = {d: i for i, d in enumerate(dates)}
    scheduled = {}
    for sig in signals:
        if not isinstance(sig, dict):
            raise ValueError("each signal must be a dictionary")
        d, action = str(sig.get("date")), sig.get("action")
        if d not in indices:
            raise ValueError(f"signal date not found in records: {d}")
        if action not in ("buy", "sell"):
            raise ValueError("signal action must be buy or sell")
        fill = indices[d] + 1
        if fill < len(rows):
            if fill in scheduled:
                raise ValueError("multiple signals map to the same execution date")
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
                trades.append({"date": r["date"], "action": "buy", "price": price, "shares": qty, "fee": fee})
        elif action == "sell" and shares:
            price = r["open"] * (1 - slippage_rate)
            fee = price * shares * commission_rate
            cash += price * shares - fee
            trades.append({"date": r["date"], "action": "sell", "price": price, "shares": shares, "fee": fee})
            shares = 0
        equity = cash + shares * r["close"]
        if cash < -1e-7 or shares < 0:
            raise RuntimeError("portfolio invariant violated")
        curve.append({"date": r["date"], "cash": cash, "shares": shares, "close": r["close"], "equity": equity})

    final = curve[-1]["equity"] if curve else float(initial_capital)
    return {
        "initial_capital": float(initial_capital), "final_equity": final,
        "total_return": final / initial_capital - 1, "cash": cash, "shares": shares,
        "trades": trades, "curve": curve,
        "completed_round_trips": sum(t["action"] == "sell" for t in trades),
        "open_position_shares": shares,
    }
