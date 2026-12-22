from investment_system.common.schemas import (
    AnalysisRequest, IntegratedDecision, Signal, DataQuality, DataStatus
)
from investment_system.departments.market import MarketAnalysis
from investment_system.departments.macro import MacroAnalysis
from investment_system.departments.flows import FlowAnalysis
from investment_system.departments.technical import TechnicalAnalysis
from investment_system.departments.fundamental import FundamentalAnalysis
from investment_system.departments.quant import QuantAnalysis


class IntegratedDecisionEngine:
    """専門部門の結果を、独立したデータ領域単位で統合する判断エンジン。"""

    # 同じ市場価格系列を参照する部門を、独立した3つの情報源として
    # 重複カウントしない。部門別の診断結果はそのまま全件返す。
    EVIDENCE_GROUPS = {
        "market": "market_data",
        "technical": "market_data",
        "quant": "market_data",
        "macro": "macro_data",
        "flows": "flow_data",
        "fundamental": "fundamental_data",
    }
    REQUIRED_EVIDENCE_GROUPS = frozenset(EVIDENCE_GROUPS.values())

    def __init__(self):
        self.departments = [
            MarketAnalysis(), MacroAnalysis(), FlowAnalysis(),
            TechnicalAnalysis(), FundamentalAnalysis(), QuantAnalysis()
        ]

    @staticmethod
    def _quality_factor(result):
        quality = {
            DataQuality.high: 1.0,
            DataQuality.medium: .8,
            DataQuality.low: .5,
            DataQuality.unavailable: .25,
        }
        status = {
            DataStatus.available: 1.0,
            DataStatus.partial: .7,
            DataStatus.stale: .25,
            DataStatus.unavailable: 0.0,
        }
        return quality.get(result.data_quality, .5) * status.get(result.data_status, .5)

    @classmethod
    def _evidence_group(cls, department_name):
        # 独立性を明示的に定義していない新規部門は、証拠として加算しない。
        # 新しい部門を統合対象にする場合は EVIDENCE_GROUPS への登録が必要。
        return cls.EVIDENCE_GROUPS.get(department_name)

    def analyze(self, request: AnalysisRequest) -> IntegratedDecision:
        results = [department.analyze(request) for department in self.departments]
        usable = [
            r for r in results
            if r.confidence > 0 and r.signal != Signal.unavailable
        ]

        # 部門単位の重みをまず独立データ領域ごとに集約する。
        grouped = {}
        for result in usable:
            weight = result.confidence * self._quality_factor(result)
            if weight <= 0:
                continue
            group = self._evidence_group(result.department)
            if group is None:
                continue
            grouped.setdefault(group, []).append((result, weight))

        group_results = []
        for group, members in grouped.items():
            total = sum(weight for _, weight in members)
            if total <= 0:
                continue
            group_score = sum(result.score * weight for result, weight in members) / total
            # 同一データ領域の部門数が増えても、領域全体の重みは増やさない。
            group_weight = total / len(members)
            group_results.append((group, group_score, group_weight, members))

        if not group_results:
            score, confidence = 0.0, 0.0
            signal = Signal.unavailable
        else:
            total_group_weight = sum(weight for _, _, weight, _ in group_results)
            score = sum(
                group_score * weight
                for _, group_score, weight, _ in group_results
            ) / total_group_weight
            # 信頼度は6部門数ではなく4つの独立データ領域のカバレッジで評価。
            confidence = min(1.0, total_group_weight / 4)
            signal = (
                Signal.bullish if score >= .2
                else Signal.bearish if score <= -.2
                else Signal.neutral
            )

        risks = [f"{r.department}: {risk}" for r in results for risk in r.risks]
        present_groups = {group for group, _, _, _ in group_results}
        missing_groups = sorted(self.REQUIRED_EVIDENCE_GROUPS - present_groups)
        if len(present_groups) < 3:
            risks.append(
                "独立したデータ領域が3未満です。同じ市場価格データを使う部門の結果は重複評価していません。"
            )
        if missing_groups:
            risks.append(
                "必須データ領域が不足しています: " + ", ".join(missing_groups)
            )
        unclassified_departments = sorted({
            result.department for result in usable
            if self._evidence_group(result.department) is None
        })
        if unclassified_departments:
            risks.append(
                "証拠領域が未定義の部門は統合スコアに加算していません: "
                + ", ".join(unclassified_departments)
            )
        if group_results:
            risks.append(
                "統合信頼度は部門別confidenceとデータ品質に基づくルールベース指標であり、正解確率を示すものではありません。"
            )

        # 品質・状態も、同一データ領域内の部門数で重複カウントしない。
        group_quality = []
        group_status = []
        for _, _, _, members in group_results:
            representative = min(
                (result for result, _ in members),
                key=lambda result: self._quality_factor(result),
            )
            group_quality.append(representative.data_quality)
            group_status.append(representative.data_status)

        overall_quality = (
            DataQuality.high
            if group_quality and all(q == DataQuality.high for q in group_quality)
            else DataQuality.medium
            if group_quality and all(q in (DataQuality.high, DataQuality.medium) for q in group_quality)
            else DataQuality.low if group_quality else DataQuality.unavailable
        )
        if not group_results:
            overall_status = DataStatus.unavailable
        elif all(s == DataStatus.stale for s in group_status):
            overall_status = DataStatus.stale
        elif (
            not self.REQUIRED_EVIDENCE_GROUPS.issubset(
                {group for group, _, _, _ in group_results}
            )
            or any(s != DataStatus.available for s in group_status)
        ):
            overall_status = DataStatus.partial
        else:
            overall_status = DataStatus.available
        rationale = [f"{r.department}: {r.summary}" for r in results]
        return IntegratedDecision(
            symbol=request.symbol,
            signal=signal,
            score=round(float(score), 4),
            confidence=round(float(confidence), 4),
            rationale=rationale,
            risk_flags=risks,
            department_results=results,
            data_quality=overall_quality,
            data_status=overall_status,
        )
