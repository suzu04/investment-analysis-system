from investment_system.common.schemas import AnalysisRequest, AnalysisResult, Signal
from investment_system.departments.base import AnalysisDepartment

class TechnicalAnalysis(AnalysisDepartment):
    name = "technical"

    def analyze(self, request: AnalysisRequest) -> AnalysisResult:
        return AnalysisResult(
            department=self.name, symbol=request.symbol, signal=Signal.unavailable,
            score=0.0, confidence=0.0,
            summary="OHLCV価格データ未接続。RSI・MACD・移動平均等はデータ接続後に計算します。",
            risks=["価格・出来高データ未接続"]
        )
