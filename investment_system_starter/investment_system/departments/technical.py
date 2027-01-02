"""テクニカル分析部門。

market DatasetSnapshot.records のOHLCVを共通入力として利用する。
必要データが不足している場合は中立値を捏造せず unavailable を返す。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import numpy as np
import pandas as pd

from investment_system.common.schemas import (
    AnalysisRequest,
    AnalysisResult,
    DataQuality,
    DataStatus,
    Signal,
)
from investment_system.departments.base import AnalysisDepartment
from investment_system.common.data_reliability import input_data_reliability
from investment_system.departments.market_series import normalize_market_frame


def _records_to_frame(records: list[dict[str, Any]]) -> tuple[pd.DataFrame, dict[str, int]]:
    return normalize_market_frame(records)


def calculate_indicators(close: pd.Series) -> dict[str, float | None]:
    """終値系列から主要指標を算出。必要本数未満は None。"""
    close = pd.to_numeric(close, errors="coerce").dropna().astype(float)
    result: dict[str, float | None] = {
        "sma20": None, "sma50": None, "rsi14": None,
        "macd": None, "macd_signal": None, "macd_histogram": None,
        "bollinger_upper": None, "bollinger_middle": None,
        "bollinger_lower": None, "bollinger_percent_b": None,
    }
    if len(close) >= 20:
        sma20 = close.rolling(20).mean().iloc[-1]
        std20 = close.rolling(20).std(ddof=0).iloc[-1]
        upper, lower = sma20 + 2 * std20, sma20 - 2 * std20
        result.update({
            "sma20": float(sma20),
            "bollinger_upper": float(upper),
            "bollinger_middle": float(sma20),
            "bollinger_lower": float(lower),
            "bollinger_percent_b": float((close.iloc[-1] - lower) / (upper - lower))
                if upper != lower else 0.5,
        })
    if len(close) >= 50:
        result["sma50"] = float(close.rolling(50).mean().iloc[-1])
    if len(close) >= 15:
        delta = close.diff()
        gain = delta.clip(lower=0).ewm(alpha=1/14, adjust=False, min_periods=14).mean()
        loss = (-delta.clip(upper=0)).ewm(alpha=1/14, adjust=False, min_periods=14).mean()
        latest_gain = float(gain.iloc[-1])
        latest_loss = float(loss.iloc[-1])
        if latest_gain == 0 and latest_loss == 0:
            rsi_value = 50.0
        elif latest_loss == 0:
            rsi_value = 100.0
        elif latest_gain == 0:
            rsi_value = 0.0
        else:
            rs = latest_gain / latest_loss
            rsi_value = float(100 - 100 / (1 + rs))
        result["rsi14"] = rsi_value
    if len(close) >= 35:
        ema12 = close.ewm(span=12, adjust=False).mean()
        ema26 = close.ewm(span=26, adjust=False).mean()
        macd = ema12 - ema26
        signal = macd.ewm(span=9, adjust=False).mean()
        result.update({
            "macd": float(macd.iloc[-1]),
            "macd_signal": float(signal.iloc[-1]),
            "macd_histogram": float((macd - signal).iloc[-1]),
        })
    return result


class TechnicalAnalysis(AnalysisDepartment):
    name = "technical"

    def analyze(self, request: AnalysisRequest) -> AnalysisResult:
        snapshot = request.datasets.get("market")
        if snapshot is None or not snapshot.records:
            return AnalysisResult(
                department=self.name, symbol=request.symbol,
                signal=Signal.unavailable, score=0.0, confidence=0.0,
                summary="市場価格データがありません。marketデータセットに終値系列を登録してください。",
                risks=["OHLCVデータ未接続"],
                limitations=["データ未提供のためテクニカル指標を算出していません。"],
                methodology="RSI(14)、MACD(12,26,9)、ボリンジャーバンド(20,2σ)、SMA(20,50)",
            )

        frame, diagnostics = _records_to_frame(snapshot.records)
        if frame.empty or len(frame) < 15:
            return AnalysisResult(
                department=self.name, symbol=request.symbol,
                signal=Signal.unavailable, score=0.0, confidence=0.0,
                summary="テクニカル分析に必要な価格履歴が不足しています（最低15本）。",
                risks=["価格履歴不足"],
                metrics={"observations": int(len(frame)), **diagnostics, **input_data_reliability(snapshot, diagnostics), "method_confidence": 0.0},
                data_as_of=snapshot.data_as_of,
                source=snapshot.source,
                data_quality=snapshot.quality,
                data_status=DataStatus.partial if diagnostics["invalid_close_rows"] + diagnostics["invalid_date_rows"] + diagnostics["duplicate_date_rows"] else snapshot.status,
                limitations=["SMA50・MACD等は追加の履歴が揃うまで算出されません。", "無効終値・無効日付・重複日を除外した後の有効観測数で判定しています。"],
            )

        close = frame["close"]
        indicators = calculate_indicators(close)
        latest = float(close.iloc[-1])
        components: list[float] = []
        evidence: list[str] = []

        rsi = indicators["rsi14"]
        if rsi is not None:
            rsi_score = 1.0 if rsi < 30 else -1.0 if rsi > 70 else (50 - rsi) / 40
            components.append(float(np.clip(rsi_score, -1, 1)))
            evidence.append(f"RSI(14)={rsi:.1f}")

        sma20 = indicators["sma20"]
        if sma20 is not None and sma20:
            components.append(float(np.clip((latest / sma20 - 1) * 20, -1, 1)))
            evidence.append(f"終値={latest:.4g}, SMA20={sma20:.4g}")

        sma50 = indicators["sma50"]
        if sma50 is not None and sma50:
            components.append(float(np.clip((latest / sma50 - 1) * 15, -1, 1)))
            evidence.append(f"SMA50={sma50:.4g}")

        hist = indicators["macd_histogram"]
        if hist is not None:
            scale = max(abs(latest) * 0.005, 1e-12)
            components.append(float(np.clip(hist / scale, -1, 1)))
            evidence.append(f"MACD histogram={hist:.4g}")

        score = float(np.mean(components)) if components else 0.0
        signal = Signal.bullish if score >= 0.2 else Signal.bearish if score <= -0.2 else Signal.neutral
        confidence = min(0.85, 0.25 + 0.15 * len(components))
        risks = []
        if rsi is not None and (rsi >= 70 or rsi <= 30):
            risks.append("RSIが極端な水準にあり、反転・過熱リスクに注意")
        if len(frame) < 50:
            risks.append("50本未満のためSMA50は評価対象外")
        if snapshot.status in (DataStatus.stale, DataStatus.partial, DataStatus.unavailable):
            risks.append(f"入力データ状態: {snapshot.status.value}")

        data_issues = diagnostics["invalid_close_rows"] + diagnostics["invalid_date_rows"] + diagnostics["duplicate_date_rows"]
        if data_issues:
            risks.append("不正な終値・日付または重複日を除外して計算しました。")
        return AnalysisResult(
            department=self.name, symbol=request.symbol,
            signal=signal, score=round(score, 4),
            confidence=round(confidence, 4),
            summary=f"{len(components)}種類の指標を用いたテクニカル評価。スコア={score:.3f}。",
            evidence=evidence, risks=risks, metrics={"latest_close": latest, **indicators,
                "observations": int(len(frame)), **diagnostics, **input_data_reliability(snapshot, diagnostics), "method_confidence": round(confidence, 4)},
            data_as_of=snapshot.data_as_of, source=snapshot.source,
            data_quality=snapshot.quality,
            data_status=DataStatus.partial if data_issues and snapshot.status == DataStatus.available else snapshot.status,
            limitations=[
                "指標の組合せスコアは初期ルールベースであり、バックテストによる最適化・有効性検証は未実施。",
                "日付がある場合は暦日単位で昇順に並べ、完全一致の重複は1件に統合し、同日に異なる価格・出来高等がある場合はその日を除外します。無効終値・無効日付も除外します。",
            ],
            methodology="RSI(14)、MACD(12,26,9)、ボリンジャーバンド(20,2σ)、SMA(20,50)のルールベース合成",
        )
