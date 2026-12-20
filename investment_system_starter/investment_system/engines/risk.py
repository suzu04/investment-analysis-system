from dataclasses import dataclass

@dataclass
class RiskAssessment:
    approved_for_review: bool
    flags: list[str]

class RiskManagementEngine:
    """最小の入力検査。ポジションサイズや発注承認は未実装。"""
    def assess(self, symbol: str, proposed_weight: float) -> RiskAssessment:
        flags = []
        if not 0 <= proposed_weight <= 1:
            flags.append("proposed_weight must be between 0 and 1")
        if proposed_weight > 0.10:
            flags.append("単一銘柄10%超：集中リスク確認が必要")
        return RiskAssessment(approved_for_review=not any("must be" in f for f in flags), flags=flags)
