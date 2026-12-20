from investment_system.common.schemas import AnalysisRequest, AnalysisResult, Signal
from investment_system.departments.base import AnalysisDepartment

class FundamentalAnalysis(AnalysisDepartment):
    name = "fundamental"

    def analyze(self, request: AnalysisRequest) -> AnalysisResult:
        return AnalysisResult(
            department=self.name, symbol=request.symbol, signal=Signal.unavailable,
            score=0.0, confidence=0.0,
            summary="財務諸表・バリュエーションデータ未接続。",
            risks=["財務データ未接続"]
        )
