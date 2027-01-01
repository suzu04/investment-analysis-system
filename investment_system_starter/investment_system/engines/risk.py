from dataclasses import dataclass, field
import math


@dataclass
class RiskAssessment:
    approved_for_review: bool
    flags: list[str] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)


class RiskManagementEngine:
    """発注前の初期リスク検査。実注文の承認・発注は行わない。"""

    def __init__(self, max_single_weight: float = .10, max_portfolio_volatility: float = .20):
        if not math.isfinite(max_single_weight) or not 0 < max_single_weight <= 1:
            raise ValueError("max_single_weight must be in (0, 1]")
        if not math.isfinite(max_portfolio_volatility) or max_portfolio_volatility <= 0:
            raise ValueError("max_portfolio_volatility must be positive and finite")
        self.max_single_weight = float(max_single_weight)
        self.max_portfolio_volatility = float(max_portfolio_volatility)

    def assess(self, symbol: str, proposed_weight: float,
               annualized_volatility: float | None = None,
               portfolio_weight: float | None = None,
               liquidity_value: float | None = None) -> RiskAssessment:
        flags = []
        if not isinstance(symbol, str) or not symbol.strip():
            flags.append("symbol must be a non-empty string")
        if not math.isfinite(proposed_weight) or not 0 <= proposed_weight <= 1:
            flags.append("proposed_weight must be between 0 and 1")
        if math.isfinite(proposed_weight) and 0 <= proposed_weight <= 1 and proposed_weight > self.max_single_weight:
            flags.append(f"単一銘柄比率が上限{self.max_single_weight:.0%}を超過")
        if annualized_volatility is not None:
            if not math.isfinite(annualized_volatility) or annualized_volatility < 0:
                flags.append("年率ボラティリティの値が不正")
            elif annualized_volatility > self.max_portfolio_volatility:
                flags.append("年率ボラティリティが設定上限を超過")
        if portfolio_weight is not None and (
            not math.isfinite(portfolio_weight) or not 0 <= portfolio_weight <= 1
        ):
            flags.append("既存ポートフォリオ比率が不正")
        if liquidity_value is not None and (
            not math.isfinite(liquidity_value) or liquidity_value < 0
        ):
            flags.append("流動性指標が不正")
        hard_errors = any(
            "must be" in flag or "不正" in flag for flag in flags
        )
        metrics = {
            "symbol": symbol, "proposed_weight": proposed_weight,
            "annualized_volatility": annualized_volatility,
            "portfolio_weight": portfolio_weight, "liquidity_value": liquidity_value,
        }
        return RiskAssessment(approved_for_review=not hard_errors, flags=flags, metrics=metrics)
