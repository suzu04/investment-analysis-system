"""Review-only portfolio planning utilities."""
import math



def _is_actionable_decision(decision):
    if not isinstance(decision, dict):
        return False
    signal = decision.get("signal")
    score = decision.get("score")
    confidence = decision.get("confidence")
    if (isinstance(score, bool) or not isinstance(score, (int, float))
        or not math.isfinite(score)
        or isinstance(confidence, bool) or not isinstance(confidence, (int, float))
        or not math.isfinite(confidence) or not 0 < confidence <= 1):
        return False
    if signal == "bullish":
        return 0 < score <= 1
    if signal == "bearish":
        return -1 <= score < 0
    return False


def allocate_by_decision(decisions, max_weight=0.10):
    if isinstance(max_weight, bool) or not isinstance(max_weight, (int, float)) or not math.isfinite(max_weight) or not 0 < max_weight <= 1:
        raise ValueError("max_weight must be in (0, 1]")
    weights = {s: 0.0 for s in decisions}
    active = {}
    for symbol, item in decisions.items():
        score, confidence = item.get("score"), item.get("confidence")
        if (item.get("signal") == "bullish"
            and isinstance(score, (int, float)) and not isinstance(score, bool)
            and math.isfinite(score) and 0 < score <= 1
            and isinstance(confidence, (int, float)) and not isinstance(confidence, bool)
            and math.isfinite(confidence) and 0 < confidence <= 1):
            active[symbol] = score * confidence
    remaining = 1.0
    while active and remaining > 1e-12:
        total = sum(active.values())
        capped = [s for s, v in active.items() if remaining * v / total > max_weight + 1e-12]
        if not capped:
            for s, v in active.items():
                weights[s] = remaining * v / total
            break
        for s in capped:
            weights[s] = max_weight
            remaining -= max_weight
            del active[s]
    return weights


def build_execution_plan(decisions, prices, holdings, portfolio_value, max_weight=0.10, lot_size=100):
    if isinstance(portfolio_value, bool) or not isinstance(portfolio_value, (int, float)) or not math.isfinite(portfolio_value) or portfolio_value <= 0:
        raise ValueError("portfolio_value must be positive and finite")
    if isinstance(lot_size, bool) or not isinstance(lot_size, int) or lot_size <= 0:
        raise ValueError("lot_size must be a positive integer")
    weights = allocate_by_decision(decisions, max_weight)
    positions, orders = [], []
    current_value = 0.0
    target_value = 0.0
    # neutral/unavailableは既存保有を維持するため、その評価額を先に確保する。
    retained_value = 0.0
    for symbol, decision in decisions.items():
        price = prices.get(symbol)
        shares = holdings.get(symbol, 0)
        if isinstance(price, bool) or not isinstance(price, (int, float)) or not math.isfinite(price) or price <= 0:
            raise ValueError(f"有効な市場価格がありません: {symbol}")
        if isinstance(shares, bool) or not isinstance(shares, int) or shares < 0:
            raise ValueError(f"保有株数が不正です: {symbol}")
        if not _is_actionable_decision(decision):
            retained_value += price * shares
    investable_value = portfolio_value - retained_value
    if investable_value < -1e-6:
        raise ValueError("中立・分析不能銘柄の保有額がポートフォリオ評価額を超えています")
    for symbol, decision in decisions.items():
        price = prices.get(symbol)
        shares = holdings.get(symbol, 0)
        if isinstance(price, bool) or not isinstance(price, (int, float)) or not math.isfinite(price) or price <= 0:
            raise ValueError(f"有効な市場価格がありません: {symbol}")
        if isinstance(shares, bool) or not isinstance(shares, int) or shares < 0:
            raise ValueError(f"保有株数が不正です: {symbol}")
        current_value += price * shares
        signal = decision.get("signal")
        if not _is_actionable_decision(decision):
            # 中立・分析不能・不整合なシグナルは既存保有を維持し、買付予算から除外。
            target_shares = shares
            target_weight = (price * shares) / portfolio_value
        else:
            target_shares = int((investable_value * weights[symbol]) // (price * lot_size)) * lot_size
            target_weight = (price * target_shares) / portfolio_value
        target_value += price * target_shares
        delta = target_shares - shares
        side = "buy" if delta > 0 else "sell" if delta < 0 else "hold"
        positions.append({"symbol": symbol, "signal": signal, "score": decision.get("score"),
            "confidence": decision.get("confidence"), "price": price, "target_weight": target_weight,
            "target_shares": target_shares, "current_shares": shares, "action": side, "quantity": abs(delta)})
        if delta:
            orders.append({"symbol": symbol, "side": side, "quantity": abs(delta),
                "estimated_price": price, "estimated_value": abs(delta) * price,
                "reason": "統合分析結果と目標配分の差分。レビュー専用。"})
    if current_value > portfolio_value + 1e-6:
        raise ValueError("保有株式の時価合計がportfolio_valueを超えています")
    cash = portfolio_value - current_value
    for order in orders:
        cash += order["estimated_value"] if order["side"] == "sell" else -order["estimated_value"]
    return {"portfolio_value": float(portfolio_value), "current_invested_value": current_value,
        "target_invested_value": target_value, "estimated_cash_after_plan": cash,
        "positions": positions, "orders": orders, "automatic_order_execution": False,
        "execution_authorized": False,
        "notice": "レビュー専用計画です。証券会社への注文送信・約定・執行承認は行いません。"}
