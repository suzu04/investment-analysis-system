from investment_system.common.schemas import AnalysisRequest, AnalysisResult, Signal
from investment_system.departments.base import AnalysisDepartment

class MarketAnalysis(AnalysisDepartment):
    name = "market"

    def analyze(self, request: AnalysisRequest) -> AnalysisResult:
        return AnalysisResult(
            department=self.name, symbol=request.symbol, signal=Signal.neutral,
            score=0.0, confidence=0.1,
            summary="市場データ未接続のため中立。価格・出来高・市場幅データを接続後に評価します。",
            evidence=["starter placeholder"], risks=["リアルタイム市場データ未接続"]
        )
