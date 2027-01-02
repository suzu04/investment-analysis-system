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
        if isinstance(max_single_weight, bool) or not isinstance(max_single_weight, (int, float)) or not math.isfinite(max_single_weight) or not 0 < max_single_weight <= 1:
            raise ValueError("max_single_weight must be a finite number in (0, 1]")
        if isinstance(max_portfolio_volatility, bool) or not isinstance(max_portfolio_volatility, (int, float)) or not math.isfinite(max_portfolio_volatility) or max_portfolio_volatility <= 0:
            raise ValueError("max_portfolio_volatility must be a positive finite number")
        self.max_single_weight = float(max_single_weight)
        self.max_portfolio_volatility = float(max_portfolio_volatility)

    @staticmethod
    def _finite_number(value):
        if isinstance(value, bool):
            return None
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError):
            return None
        return number if math.isfinite(number) else None

    def assess(self, symbol: str, proposed_weight: float,
               annualized_volatility: float | None = None,
               portfolio_weight: float | None = None,
               liquidity_value: float | None = None) -> RiskAssessment:
        flags = []
        proposed = self._finite_number(proposed_weight)
        volatility = self._finite_number(annualized_volatility) if annualized_volatility is not None else None
        existing_weight = self._finite_number(portfolio_weight) if portfolio_weight is not None else None
        liquidity = self._finite_number(liquidity_value) if liquidity_value is not None else None

        if not isinstance(symbol, str) or not symbol.strip():
            flags.append("symbol must be a non-empty string")
        if proposed is None or not 0 <= proposed <= 1:
            flags.append("proposed_weight must be a finite number between 0 and 1")
        elif proposed > self.max_single_weight:
            flags.append(f"単一銘柄比率が上限{self.max_single_weight:.0%}を超過")
        if annualized_volatility is not None:
            if volatility is None or volatility < 0:
                flags.append("年率ボラティリティの値が不正")
            elif volatility > self.max_portfolio_volatility:
                flags.append("年率ボラティリティが設定上限を超過")
        if portfolio_weight is not None and (
            existing_weight is None or not 0 <= existing_weight <= 1
        ):
            flags.append("既存ポートフォリオ比率が不正")
        if liquidity_value is not None and (
            liquidity is None or liquidity < 0
        ):
            flags.append("流動性指標が不正")
        # いずれかのリスクフラグがある場合は審査可能にしない。
        # 上限超過も入力不正と同様にハードゲートとして扱う。
        hard_errors = bool(flags)
        metrics = {
            "symbol": symbol, "proposed_weight": proposed,
            "annualized_volatility": volatility,
            "portfolio_weight": existing_weight, "liquidity_value": liquidity,
        }
        return RiskAssessment(approved_for_review=not hard_errors, flags=flags, metrics=metrics)
