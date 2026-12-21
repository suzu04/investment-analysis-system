"""制約付き配分計算。投資推奨ではなく、候補銘柄の比率計算用。"""
def equal_weight(symbols: list[str]) -> dict[str, float]:
    unique = list(dict.fromkeys(s.strip().upper() for s in symbols if s.strip()))
    if not unique:
        return {}
    weight = 1.0 / len(unique)
    return {symbol: weight for symbol in unique}


def capped_equal_weight(symbols: list[str], max_weight: float = 0.10) -> dict[str, float]:
    """単一銘柄上限を守り、残余を再配分。上限合計が100%未満なら未投資資金を残す。"""
    unique = list(dict.fromkeys(s.strip().upper() for s in symbols if s.strip()))
    if not unique:
        return {}
    if not 0 < max_weight <= 1:
        raise ValueError("max_weight must be in (0, 1]")
    weights = {s: 0.0 for s in unique}
    remaining = 1.0
    active = list(unique)
    while active and remaining > 1e-12:
        target = remaining / len(active)
        capped = [s for s in active if target > max_weight]
        if not capped:
            for s in active:
                weights[s] = target
            remaining = 0.0
            break
        for s in capped:
            weights[s] = max_weight
            remaining -= max_weight
            active.remove(s)
    return weights
