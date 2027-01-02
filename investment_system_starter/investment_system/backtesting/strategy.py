"""終値でシグナルを計算し、翌営業日の始値で執行する移動平均戦略。"""
from datetime import date
import math


def generate_signals(records: list[dict], short_window: int = 20, long_window: int = 50) -> list[dict]:
    if (isinstance(short_window, bool) or isinstance(long_window, bool)
        or not isinstance(short_window, int) or not isinstance(long_window, int)
        or short_window <= 0 or long_window <= short_window):
        raise ValueError("windows must be positive integers and short_window < long_window")
    if not isinstance(records, list):
        raise ValueError("records must be a list")

    rows = [dict(r) for r in records]
    previous_date = None
    for row in rows:
        if not isinstance(row, dict) or "date" not in row or "close" not in row:
            raise ValueError("each record must contain date and close")
        try:
            current_date = date.fromisoformat(str(row["date"])[:10])
        except (TypeError, ValueError):
            raise ValueError("each record must contain a valid ISO date")
        if previous_date is not None and current_date <= previous_date:
            raise ValueError("records must be strictly sorted by date")
        previous_date = current_date

        value = row["close"]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("close must be a positive finite number")
        value = float(value)
        if not math.isfinite(value) or value <= 0:
            raise ValueError("close must be a positive finite number")
        row["close"] = value

    closes = [r["close"] for r in rows]
    signals, previous = [], None
    for i, row in enumerate(rows):
        if i + 1 < long_window:
            continue
        short_ma = sum(closes[i-short_window+1:i+1]) / short_window
        long_ma = sum(closes[i-long_window+1:i+1]) / long_window
        diff = short_ma - long_ma
        if previous is not None:
            action = "buy" if previous <= 0 < diff else "sell" if previous >= 0 > diff else None
            if action:
                signals.append({"date": row["date"], "action": action,
                                "short_ma": short_ma, "long_ma": long_ma})
        previous = diff
    return signals
