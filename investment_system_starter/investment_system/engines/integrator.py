from investment_system.common.schemas import AnalysisRequest, AnalysisResult, IntegratedDecision, Signal
from investment_system.departments.market import MarketAnalysis
from investment_system.departments.macro import MacroAnalysis
from investment_system.departments.flows import FlowAnalysis
from investment_system.departments.technical import TechnicalAnalysis
from investment_system.departments.fundamental import FundamentalAnalysis
from investment_system.departments.quant import QuantAnalysis

class IntegratedDecisionEngine:
    def __init__(self):
        self.departments = [
            MarketAnalysis(), MacroAnalysis(), FlowAnalysis(),
            TechnicalAnalysis(), FundamentalAnalysis(), QuantAnalysis()
        ]

    def analyze(self, request: AnalysisRequest) -> IntegratedDecision:
        results = [department.analyze(request) for department in self.departments]
        usable = [r for r in results if r.confidence > 0]
        if not usable:
            score, confidence = 0.0, 0.0
        else:
            weights = [r.confidence for r in usable]
            score = sum(r.score * w for r, w in zip(usable, weights)) / sum(weights)
            confidence = sum(weights) / len(results)
        signal = Signal.bullish if score > 0.2 else Signal.bearish if score < -0.2 else Signal.neutral
        risks = [risk for result in results for risk in result.risks]
        rationale = [f"{r.department}: {r.summary}" for r in results]
        return IntegratedDecision(
            symbol=request.symbol, signal=signal, score=round(score, 4),
            confidence=round(confidence, 4), rationale=rationale,
            risk_flags=risks, department_results=results
        )
