"""市場環境分析。価格系列からトレンド・変動率・出来高変化を把握する。"""
import numpy as np
import pandas as pd

from investment_system.common.schemas import AnalysisRequest, AnalysisResult, Signal
from investment_system.common.data_reliability import input_data_reliability
from investment_system.departments.base import AnalysisDepartment
from investment_system.common.schemas import DataStatus
from investment_system.departments.market_series import normalize_market_frame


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
        frame, diagnostics = normalize_market_frame(snapshot.records)
        close = frame["close"] if "close" in frame else pd.Series(dtype=float)
        if len(close) < 5:
            return AnalysisResult(
                department=self.name, symbol=request.symbol,
                signal=Signal.unavailable, score=0, confidence=0,
                summary="市場トレンド評価には有効な終値が5本以上必要です。",
                metrics={**diagnostics},
                risks=["価格履歴不足または不正データ除外後の履歴不足"],
                data_as_of=snapshot.data_as_of, source=snapshot.source,
                data_quality=snapshot.quality, data_status=DataStatus.partial,
                limitations=["無効終値・無効日付・重複日を除外し、日付順に正規化した後に必要本数を判定します。"],
            )
        returns = close.pct_change().dropna()
        momentum20 = float(close.iloc[-1] / close.iloc[max(0, len(close)-21)] - 1)
        volatility = float(returns.tail(20).std(ddof=0) * np.sqrt(252)) if len(returns) >= 2 else 0.0
        score = float(np.clip(momentum20 * 5, -1, 1))
        if "volume" in frame and len(frame) >= 20:
            volume_window = pd.to_numeric(frame["volume"], errors="coerce").tail(20)
            if volume_window.notna().all() and np.isfinite(volume_window.to_numpy(dtype=float)).all() and volume_window.mean() > 0:
                volume_ratio = float(volume_window.tail(5).mean() / volume_window.mean())
            else:
                volume_ratio = None
        else:
            volume_ratio = None
        return AnalysisResult(
            department=self.name, symbol=request.symbol,
            signal=Signal.bullish if score >= .2 else Signal.bearish if score <= -.2 else Signal.neutral,
            score=round(score, 4), confidence=.55 if len(close) >= 20 else .35,
            summary=f"直近20営業日相当の価格モメンタムは{momentum20:.1%}。",
            evidence=[f"終値観測数={len(close)}", f"年率換算変動率={volatility:.1%}"],
            metrics={"momentum_20": momentum20, "annualized_volatility": volatility, "volume_ratio_5d_20d": volume_ratio, **diagnostics, **input_data_reliability(snapshot, diagnostics), "method_confidence": .55 if len(close) >= 20 else .35},
            data_as_of=snapshot.data_as_of, source=snapshot.source,
            data_quality=snapshot.quality,
            data_status=DataStatus.partial if diagnostics["invalid_close_rows"] + diagnostics["invalid_date_rows"] + diagnostics["duplicate_date_rows"] else snapshot.status,
            risks=["単一銘柄データのみでは市場全体の騰落銘柄数・市場幅を評価できません。"] + (["不正な終値・日付または重複日を除外して計算しました。"] if diagnostics["invalid_close_rows"] + diagnostics["invalid_date_rows"] + diagnostics["duplicate_date_rows"] else []),
            methodology="終値モメンタムと過去リターン標準偏差による市場状態の簡易評価",
        )
