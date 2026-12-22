"""市場環境分析。価格系列からトレンド・変動率・出来高変化を把握する。"""
import numpy as np

from investment_system.common.schemas import AnalysisRequest, AnalysisResult, Signal
from investment_system.departments.base import AnalysisDepartment
from investment_system.departments.market_data import prepare_market_frame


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
        frame, data_warnings = prepare_market_frame(snapshot.records)
        if frame.empty:
            return AnalysisResult(
                department=self.name, symbol=request.symbol,
                signal=Signal.unavailable, score=0, confidence=0,
                summary="有効な終値データがありません。",
                risks=["終値データ不足", *data_warnings],
                data_as_of=snapshot.data_as_of, source=snapshot.source,
                data_quality=snapshot.quality, data_status=snapshot.status,
            )
        close = frame["close"]
        if len(close) < 5:
            return AnalysisResult(
                department=self.name, symbol=request.symbol,
                signal=Signal.unavailable, score=0, confidence=0,
                summary="市場トレンド評価には終値が5本以上必要です。",
                metrics={"observations": int(len(close))},
                risks=["価格履歴不足", *data_warnings],
                data_as_of=snapshot.data_as_of, source=snapshot.source,
                data_quality=snapshot.quality, data_status=snapshot.status,
            )
        returns = close.pct_change().dropna()
        momentum20 = float(close.iloc[-1] / close.iloc[max(0, len(close)-21)] - 1)
        volatility = float(returns.tail(20).std(ddof=0) * np.sqrt(252)) if len(returns) >= 2 else 0.0
        score = float(np.clip(momentum20 * 5, -1, 1))
        if "volume" in frame:
            volume = frame["volume"].apply(lambda value: np.nan if value is None else value)
            volume = np.asarray(__import__("pandas").to_numeric(volume, errors="coerce"), dtype=float)
            valid_volume = volume[np.isfinite(volume) & (volume >= 0)]
            volume_ratio = float(np.mean(valid_volume[-5:]) / np.mean(valid_volume[-20:])) if len(valid_volume) >= 20 and np.mean(valid_volume[-20:]) else None
        else:
            volume_ratio = None
        return AnalysisResult(
            department=self.name, symbol=request.symbol,
            signal=Signal.bullish if score >= .2 else Signal.bearish if score <= -.2 else Signal.neutral,
            score=round(score, 4), confidence=.55 if len(close) >= 20 else .35,
            summary=f"直近20営業日相当の価格モメンタムは{momentum20:.1%}。",
            evidence=[f"終値観測数={len(close)}", f"年率換算変動率={volatility:.1%}"],
            risks=["単一銘柄データのみでは市場全体の騰落銘柄数・市場幅を評価できません。", *data_warnings],
            metrics={"momentum_20": momentum20, "annualized_volatility": volatility, "volume_ratio_5d_20d": volume_ratio, "observations": int(len(close))},
            data_as_of=snapshot.data_as_of, source=snapshot.source,
            data_quality=snapshot.quality, data_status=snapshot.status,
            methodology="終値モメンタムと過去リターン標準偏差による市場状態の簡易評価",
        )
