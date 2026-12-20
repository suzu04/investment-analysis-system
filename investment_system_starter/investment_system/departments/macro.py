from investment_system.common.schemas import AnalysisRequest, AnalysisResult, Signal
from investment_system.departments.base import AnalysisDepartment

class MacroAnalysis(AnalysisDepartment):
    name = "macro"

    def analyze(self, request: AnalysisRequest) -> AnalysisResult:
        return AnalysisResult(
            department=self.name, symbol=request.symbol, signal=Signal.neutral,
            score=0.0, confidence=0.1,
            summary="金利・為替・景気データ未接続のため中立。",
            risks=["マクロ経済データ未接続"]
        )
