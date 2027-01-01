"""制約付き配分計算。投資推奨ではなく、候補銘柄の比率計算用。"""
import math


def _normalize_symbols(symbols: list[str]) -> list[str]:
    if not isinstance(symbols, (list, tuple)):
        raise TypeError("symbols must be a list or tuple of strings")
    normalized = []
    for symbol in symbols:
        if not isinstance(symbol, str):
            raise TypeError("every symbol must be a string")
        value = symbol.strip().upper()
        if value and value not in normalized:
            normalized.append(value)
    return normalized


def equal_weight(symbols: list[str]) -> dict[str, float]:
    unique = _normalize_symbols(symbols)
    if not unique:
        return {}
    weight = 1.0 / len(unique)
    return {symbol: weight for symbol in unique}


def capped_equal_weight(symbols: list[str], max_weight: float = 0.10) -> dict[str, float]:
    """単一銘柄上限を守り、残余を再配分。上限合計が100%未満なら未投資資金を残す。"""
    unique = _normalize_symbols(symbols)
    if isinstance(max_weight, bool) or not isinstance(max_weight, (int, float)) or not math.isfinite(max_weight) or not 0 < max_weight <= 1:
        raise ValueError("max_weight must be a finite number in (0, 1]")
    if not unique:
        return {}
    weights = {symbol: 0.0 for symbol in unique}
    remaining = 1.0
    active = list(unique)
    while active and remaining > 1e-12:
        target = remaining / len(active)
        capped = [symbol for symbol in active if target > max_weight]
        if not capped:
            for symbol in active:
                weights[symbol] = target
            remaining = 0.0
            break
        for symbol in capped:
            weights[symbol] = max_weight
            remaining -= max_weight
            active.remove(symbol)
    return weights
