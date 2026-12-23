from dataclasses import dataclass, field
import math


@dataclass
class RiskAssessment:
    approved_for_review: bool
    flags: list[str] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)


class RiskManagementEngine:
    """発注前の初期リスク検査。実注文の承認・発注は行わない。

    annualized_volatility は個別銘柄、portfolio_annualized_volatility は
    ポートフォリオ全体の年率ボラティリティとして別々に検査する。
    """
    def __init__(
        self,
        max_single_weight: float = 0.10,
        max_portfolio_volatility: float = 0.20,
        max_asset_volatility: float = 0.20,
    ):
        for name, value in (
            ("max_single_weight", max_single_weight),
            ("max_portfolio_volatility", max_portfolio_volatility),
            ("max_asset_volatility", max_asset_volatility),
        ):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or not 0 <= value <= 1
            ):
                raise ValueError(f"{name} must be between 0 and 1")
        self.max_single_weight = float(max_single_weight)
        self.max_portfolio_volatility = float(max_portfolio_volatility)
        self.max_asset_volatility = float(max_asset_volatility)

    @staticmethod
    def _valid_number(value):
        return (
            not isinstance(value, bool)
            and isinstance(value, (int, float))
            and math.isfinite(value)
        )

    def assess(
        self,
        symbol: str,
        proposed_weight: float,
        annualized_volatility: float | None = None,
        portfolio_weight: float | None = None,
        liquidity_value: float | None = None,
        portfolio_annualized_volatility: float | None = None,
    ) -> RiskAssessment:
        flags = []
        if not self._valid_number(proposed_weight) or not 0 <= proposed_weight <= 1:
            flags.append("proposed_weight must be between 0 and 1")
        elif proposed_weight > self.max_single_weight:
            flags.append(f"単一銘柄比率が上限{self.max_single_weight:.0%}を超過")

        if annualized_volatility is not None:
            if not self._valid_number(annualized_volatility) or annualized_volatility < 0:
                flags.append("個別銘柄の年率ボラティリティの値が不正")
            elif annualized_volatility > self.max_asset_volatility:
                flags.append("個別銘柄の年率ボラティリティが設定上限を超過")

        if portfolio_annualized_volatility is not None:
            if (
                not self._valid_number(portfolio_annualized_volatility)
                or portfolio_annualized_volatility < 0
            ):
                flags.append("ポートフォリオ全体の年率ボラティリティの値が不正")
            elif portfolio_annualized_volatility > self.max_portfolio_volatility:
                flags.append("ポートフォリオ全体の年率ボラティリティが設定上限を超過")

        if portfolio_weight is not None and (
            not self._valid_number(portfolio_weight)
            or not 0 <= portfolio_weight <= 1
        ):
            flags.append("既存ポートフォリオ比率が不正")
        if liquidity_value is not None and (
            not self._valid_number(liquidity_value) or liquidity_value < 0
        ):
            flags.append("流動性指標が不正")

        metrics = {
            "symbol": symbol,
            "proposed_weight": proposed_weight,
            "annualized_volatility": annualized_volatility,
            "portfolio_annualized_volatility": portfolio_annualized_volatility,
            "portfolio_weight": portfolio_weight,
            "liquidity_value": liquidity_value,
            "max_single_weight": self.max_single_weight,
            "max_asset_volatility": self.max_asset_volatility,
            "max_portfolio_volatility": self.max_portfolio_volatility,
        }
        return RiskAssessment(approved_for_review=not flags, flags=flags, metrics=metrics)
