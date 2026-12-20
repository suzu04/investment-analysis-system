def equal_weight(symbols: list[str]) -> dict[str, float]:
    """候補銘柄への単純均等配分。投資推奨ではなく計算用ユーティリティ。"""
    unique = list(dict.fromkeys(s.strip().upper() for s in symbols if s.strip()))
    if not unique:
        return {}
    weight = 1.0 / len(unique)
    return {symbol: weight for symbol in unique}
