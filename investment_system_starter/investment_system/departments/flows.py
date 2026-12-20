from investment_system.common.schemas import AnalysisRequest, AnalysisResult, Signal
from investment_system.departments.base import AnalysisDepartment

class FlowAnalysis(AnalysisDepartment):
    name = "flows"

    def analyze(self, request: AnalysisRequest) -> AnalysisResult:
        return AnalysisResult(
            department=self.name, symbol=request.symbol, signal=Signal.unavailable,
            score=0.0, confidence=0.0,
            summary="投資主体別売買・ETFフロー・先物建玉データ未接続。",
            risks=["資金フローデータ未接続"]
        )
