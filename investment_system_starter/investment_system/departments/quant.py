from investment_system.common.schemas import AnalysisRequest, AnalysisResult, Signal
from investment_system.departments.base import AnalysisDepartment

class QuantAnalysis(AnalysisDepartment):
    name = "quant"

    def analyze(self, request: AnalysisRequest) -> AnalysisResult:
        return AnalysisResult(
            department=self.name, symbol=request.symbol, signal=Signal.unavailable,
            score=0.0, confidence=0.0,
            summary="統計モデル・学習データ未接続。検証前の予測値は生成しません。",
            risks=["モデル未学習・未検証"]
        )
