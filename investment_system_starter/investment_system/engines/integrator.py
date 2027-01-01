from investment_system.common.schemas import (
    AnalysisRequest, IntegratedDecision, Signal, DataQuality, DataStatus
)
from investment_system.departments.market import MarketAnalysis
from investment_system.departments.macro import MacroAnalysis
from investment_system.departments.flows import FlowAnalysis
from investment_system.departments.technical import TechnicalAnalysis
from investment_system.departments.fundamental import FundamentalAnalysis
from investment_system.departments.quant import QuantAnalysis
from investment_system.departments.market_structure import MarketStructureAnalysis


class IntegratedDecisionEngine:
    """専門部門の結果を品質・鮮度を考慮して統合する判断エンジン。"""
    def __init__(self):
        self.departments = [
            MarketAnalysis(), MacroAnalysis(), FlowAnalysis(),
            TechnicalAnalysis(), FundamentalAnalysis(), QuantAnalysis(),
            MarketStructureAnalysis(),
        ]

    @staticmethod
    def _quality_factor(result):
        quality = {DataQuality.high: 1.0, DataQuality.medium: .8,
                   DataQuality.low: .5, DataQuality.unavailable: .25}
        status = {DataStatus.available: 1.0, DataStatus.partial: .7,
                  DataStatus.stale: .25, DataStatus.unavailable: 0.0}
        return quality.get(result.data_quality, .5) * status.get(result.data_status, .5)

    def analyze(self, request: AnalysisRequest) -> IntegratedDecision:
        results = [department.analyze(request) for department in self.departments]
        # Market structure is carried into the integrated report as context only.
        # It does not contribute a directional score because its metrics are descriptive.
        scoring_results = [r for r in results if r.department != "market_structure"]
        usable = [r for r in scoring_results if r.confidence > 0 and r.signal != Signal.unavailable]
        weighted = [(r, r.confidence * self._quality_factor(r)) for r in usable]
        weighted = [(r, w) for r, w in weighted if w > 0]
        if not weighted:
            score, confidence = 0.0, 0.0
            signal = Signal.unavailable
        else:
            total = sum(w for _, w in weighted)
            score = sum(r.score * w for r, w in weighted) / total
            confidence = min(1.0, total / max(1, len(scoring_results)))
            signal = Signal.bullish if score >= .2 else Signal.bearish if score <= -.2 else Signal.neutral
        risks = [f"{r.department}: {risk}" for r in results for risk in r.risks]
        if len(usable) < 3:
            risks.append("有効な分析部門が3未満です。判断の信頼性を限定してください。")
        qualities = [r.data_quality for r in usable]
        overall_quality = (DataQuality.high if qualities and all(q == DataQuality.high for q in qualities)
                           else DataQuality.medium if qualities and all(q in (DataQuality.high, DataQuality.medium) for q in qualities)
                           else DataQuality.low if qualities else DataQuality.unavailable)
        statuses = [r.data_status for r in usable]
        overall_status = (DataStatus.stale if statuses and all(s == DataStatus.stale for s in statuses)
                          else DataStatus.partial if len(usable) < len(self.departments) or any(s != DataStatus.available for s in statuses)
                          else DataStatus.available if statuses else DataStatus.unavailable)
        rationale = [f"{r.department}: {r.summary}" for r in results]
        return IntegratedDecision(
            symbol=request.symbol, signal=signal, score=round(float(score), 4),
            confidence=round(float(confidence), 4), rationale=rationale,
            risk_flags=risks, department_results=results,
            data_quality=overall_quality, data_status=overall_status,
        )
