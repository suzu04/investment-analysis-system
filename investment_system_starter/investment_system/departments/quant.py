"""クオンツ分析。価格系列からリターン・ボラティリティ・簡易トレンド統計を算出する。"""
import numpy as np
import pandas as pd
from investment_system.common.schemas import AnalysisRequest, AnalysisResult, DataStatus, Signal
from investment_system.common.data_reliability import input_data_reliability
from investment_system.departments.base import AnalysisDepartment
from investment_system.departments.market_series import normalize_market_frame


class QuantAnalysis(AnalysisDepartment):
    name = "quant"

    def analyze(self, request: AnalysisRequest) -> AnalysisResult:
        snapshot = request.datasets.get("market")
        if snapshot is None or not snapshot.records:
            return AnalysisResult(
                department=self.name, symbol=request.symbol, signal=Signal.unavailable,
                score=0, confidence=0, summary="クオンツ評価には21本以上の価格データが必要です。",
                risks=["価格履歴不足または市場データ未接続"],
                limitations=["予測モデルは未学習・未検証のため、予測値は生成しません。"],
            )
        frame, diagnostics = normalize_market_frame(snapshot.records)
        if frame.empty or len(frame) < 21:
            return AnalysisResult(
                department=self.name, symbol=request.symbol, signal=Signal.unavailable,
                score=0, confidence=0, summary="クオンツ評価には有効な終値が21本以上必要です。",
                risks=["価格履歴不足または不正データ除外後の履歴不足"],
                metrics=diagnostics,
                data_as_of=snapshot.data_as_of, source=snapshot.source,
                data_quality=snapshot.quality, data_status=DataStatus.partial,
                limitations=["無効終値・無効日付・重複日を除外し、日付順に正規化した後に必要本数を判定します。"],
            )
        close = frame["close"]
        returns = close.pct_change().dropna()
        if len(returns) < 20:
            return AnalysisResult(
                department=self.name, symbol=request.symbol, signal=Signal.unavailable,
                score=0, confidence=0, summary="有効なリターン系列が不足しています。",
                risks=["欠損値除去後の履歴不足"],
            )
        mean_daily = float(returns.tail(20).mean())
        vol_daily = float(returns.tail(20).std(ddof=0))
        annualized_vol = vol_daily * np.sqrt(252)
        momentum = float(close.iloc[-1] / close.iloc[-21] - 1)
        zscore = float((returns.tail(20).mean() / vol_daily) * np.sqrt(20)) if vol_daily > 0 else 0.0
        score = float(np.clip(momentum * 4 + np.tanh(zscore) * .15, -1, 1))
        return AnalysisResult(
            department=self.name, symbol=request.symbol,
            signal=Signal.bullish if score >= .2 else Signal.bearish if score <= -.2 else Signal.neutral,
            score=round(score, 4), confidence=.45,
            summary="過去20観測のリターン・ボラティリティ・モメンタムを記述統計で評価しました。",
            evidence=[f"20観測モメンタム={momentum:.2%}", f"年率換算ボラティリティ={annualized_vol:.2%}"],
            metrics={"mean_daily_return_20": mean_daily, "volatility_daily_20": vol_daily,
                     "annualized_volatility_20": float(annualized_vol), "momentum_20": momentum,
                     "return_zscore_20": zscore, **diagnostics, **input_data_reliability(snapshot, diagnostics), "method_confidence": .45},
            risks=["統計的な過去特性であり、将来リターンの予測・保証ではありません。"] + (["不正な終値・日付または重複日を除外して計算しました。"] if diagnostics["invalid_close_rows"] + diagnostics["invalid_date_rows"] + diagnostics["duplicate_date_rows"] else []),
            data_as_of=snapshot.data_as_of, source=snapshot.source,
            data_quality=snapshot.quality,
            data_status=DataStatus.partial if diagnostics["invalid_close_rows"] + diagnostics["invalid_date_rows"] + diagnostics["duplicate_date_rows"] else snapshot.status,
            limitations=[
                "モデル学習、ウォークフォワード検証、取引コスト考慮は未実装です。",
                "無効終値・無効日付・重複日を除外し、日付順に正規化した系列を使用します。",
            ],
            methodology="20観測リターンの記述統計と価格モメンタム",
        )
