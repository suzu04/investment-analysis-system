"""市場環境分析。価格系列からトレンド・変動率・出来高変化を把握する。"""
import numpy as np
import pandas as pd

from investment_system.common.schemas import AnalysisRequest, AnalysisResult, Signal
from investment_system.departments.base import AnalysisDepartment


class MarketAnalysis(AnalysisDepartment):
    name = "market"

    def analyze(self, request: AnalysisRequest) -> AnalysisResult:
        snapshot = request.datasets.get("market")
        if snapshot is None or not snapshot.records:
            return AnalysisResult(
                department=self.name, symbol=request.symbol,
                signal=Signal.unavailable, score=0, confidence=0,
                summary="市場価格データが未登録です。",
                risks=["市場価格・出来高データ未接続"],
            )
        frame = pd.DataFrame(snapshot.records)
        if "close" not in frame:
            return AnalysisResult(
                department=self.name, symbol=request.symbol,
                signal=Signal.unavailable, score=0, confidence=0,
                summary="marketデータにclose列がありません。",
                risks=["終値データ不足"],
            )
        close = pd.to_numeric(frame["close"], errors="coerce").dropna()
        if len(close) < 5:
            return AnalysisResult(
                department=self.name, symbol=request.symbol,
                signal=Signal.unavailable, score=0, confidence=0,
                summary="市場トレンド評価には終値が5本以上必要です。",
                metrics={"observations": int(len(close))},
                risks=["価格履歴不足"],
            )
        returns = close.pct_change().dropna()
        momentum20 = float(close.iloc[-1] / close.iloc[max(0, len(close)-21)] - 1)
        volatility = float(returns.tail(20).std(ddof=0) * np.sqrt(252)) if len(returns) >= 2 else 0.0
        score = float(np.clip(momentum20 * 5, -1, 1))
        if "volume" in frame:
            volume = pd.to_numeric(frame["volume"], errors="coerce").dropna()
            volume_ratio = float(volume.tail(5).mean() / volume.tail(20).mean()) if len(volume) >= 20 and volume.tail(20).mean() else None
        else:
            volume_ratio = None
        return AnalysisResult(
            department=self.name, symbol=request.symbol,
            signal=Signal.bullish if score >= .2 else Signal.bearish if score <= -.2 else Signal.neutral,
            score=round(score, 4), confidence=.55 if len(close) >= 20 else .35,
            summary=f"直近20営業日相当の価格モメンタムは{momentum20:.1%}。",
            evidence=[f"終値観測数={len(close)}", f"年率換算変動率={volatility:.1%}"],
            risks=["単一銘柄データのみでは市場全体の騰落銘柄数・市場幅を評価できません。"],
            metrics={"momentum_20": momentum20, "annualized_volatility": volatility, "volume_ratio_5d_20d": volume_ratio, "observations": int(len(close))},
            data_as_of=snapshot.data_as_of, source=snapshot.source,
            data_quality=snapshot.quality, data_status=snapshot.status,
            methodology="終値モメンタムと過去リターン標準偏差による市場状態の簡易評価",
        )
