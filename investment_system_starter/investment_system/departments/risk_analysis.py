"""市場価格履歴からリスク指標を整理する独立部門。投資推奨は行わない。"""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from investment_system.common.schemas import (
    AnalysisRequest, AnalysisResult, DataQuality, DataStatus, Signal,
)
from investment_system.departments.base import AnalysisDepartment
from investment_system.common.data_reliability import input_data_reliability
from investment_system.departments.market_series import normalize_market_frame


def _price_frame(records: list[dict[str, Any]]) -> tuple[pd.DataFrame, dict[str, int]]:
    return normalize_market_frame(records)


class RiskAnalysis(AnalysisDepartment):
    """日次価格から実現ボラティリティ・ドローダウン・VaRを算出する。"""

    name = "risk"

    def analyze(self, request: AnalysisRequest) -> AnalysisResult:
        snapshot = request.datasets.get("market")
        if snapshot is None or not snapshot.records:
            return AnalysisResult(
                department=self.name, symbol=request.symbol,
                signal=Signal.unavailable, score=0.0, confidence=0.0,
                summary="リスク分析に必要な市場価格データがありません。",
                risks=["市場価格データ未接続"],
                limitations=["価格履歴がないためリスク指標を算出していません。"],
                methodology="日次終値リターンによる実現リスク指標",
            )

        frame, diagnostics = _price_frame(snapshot.records)
        if len(frame) < 21:
            return AnalysisResult(
                department=self.name, symbol=request.symbol,
                signal=Signal.unavailable, score=0.0, confidence=0.0,
                summary="リスク分析に必要な価格履歴が不足しています（最低21終値）。",
                metrics={"price_observations": int(len(frame)), **diagnostics},
                risks=["価格履歴不足"],
                data_as_of=snapshot.data_as_of, source=snapshot.source,
                data_quality=snapshot.quality,
                data_status=DataStatus.partial if diagnostics["invalid_close_rows"] + diagnostics["invalid_date_rows"] + diagnostics["duplicate_date_rows"] else snapshot.status,
                limitations=["短い履歴では年率換算やテールリスクの推定が不安定です。", "無効終値・無効日付・重複日を除外した後の有効観測数で判定しています。"],
                methodology="日次終値リターンによる実現リスク指標",
            )

        close = frame["close"].astype(float)
        returns = close.pct_change().replace([np.inf, -np.inf], np.nan).dropna()
        if len(returns) < 20:
            return AnalysisResult(
                department=self.name, symbol=request.symbol,
                signal=Signal.unavailable, score=0.0, confidence=0.0,
                summary="有効な日次リターンが不足しています。",
                metrics={"return_observations": int(len(returns))},
                risks=["有効リターン不足"],
                data_as_of=snapshot.data_as_of, source=snapshot.source,
                data_quality=snapshot.quality, data_status=snapshot.status,
                limitations=["価格データの欠損・異常値を確認してください。"],
                methodology="日次終値リターンによる実現リスク指標",
            )

        annual_vol = float(returns.std(ddof=1) * np.sqrt(252))
        downside = returns[returns < 0]
        downside_vol = float(downside.std(ddof=1) * np.sqrt(252)) if len(downside) > 1 else None
        # 初期資産=1.0をピーク系列に含め、観測期間の最初の下落もDDに反映する。
        wealth = pd.concat(
            [pd.Series([1.0]), (1.0 + returns).reset_index(drop=True).cumprod()],
            ignore_index=True,
        )
        drawdown = wealth / wealth.cummax() - 1.0
        max_drawdown = float(drawdown.min())
        var_95 = float(np.quantile(returns, 0.05))
        cvar_95 = float(returns[returns <= var_95].mean())
        metrics = {
            "price_observations": int(len(frame)),
            "return_observations": int(len(returns)),
            "annualized_volatility": annual_vol,
            "downside_volatility": downside_vol,
            "historical_var_95_daily": var_95,
            "historical_cvar_95_daily": cvar_95,
            "maximum_drawdown": max_drawdown,
            "worst_daily_return": float(returns.min()),
            "best_daily_return": float(returns.max()),
            "period_start": str(frame.iloc[0].get("date", "")),
            "period_end": str(frame.iloc[-1].get("date", "")),
            **diagnostics,
            **input_data_reliability(snapshot, diagnostics),
            "method_confidence": round(min(0.9, 0.35 + len(returns) / 1000), 4),
        }
        risks = []
        if annual_vol > 0.30:
            risks.append("年率実現ボラティリティが30%を超えています。")
        if max_drawdown <= -0.20:
            risks.append("観測期間内の最大ドローダウンが20%を超えています。")
        if var_95 <= -0.03:
            risks.append("日次ヒストリカルVaR(95%)が-3%以下です。")
        data_issues = diagnostics["invalid_close_rows"] + diagnostics["invalid_date_rows"] + diagnostics["duplicate_date_rows"]
        if data_issues:
            risks.append("不正な終値・日付または重複日を除外して計算しました。")
        if snapshot.status != DataStatus.available:
            risks.append(f"入力データ状態: {snapshot.status.value}")
        if snapshot.quality in (DataQuality.low, DataQuality.unavailable):
            risks.append(f"入力データ品質: {snapshot.quality.value}")

        return AnalysisResult(
            department=self.name, symbol=request.symbol,
            signal=Signal.neutral, score=0.0,
            confidence=round(min(0.9, 0.35 + len(returns) / 1000), 4),
            summary="価格履歴に基づく実現リスク指標を算出しました。方向性の売買シグナルではありません。",
            evidence=[
                f"年率実現ボラティリティ: {annual_vol:.2%}",
                f"最大ドローダウン: {max_drawdown:.2%}",
                f"日次ヒストリカルVaR(95%): {var_95:.2%}",
            ],
            risks=risks, metrics=metrics,
            data_as_of=snapshot.data_as_of, source=snapshot.source,
            data_quality=snapshot.quality,
            data_status=DataStatus.partial if data_issues and snapshot.status == DataStatus.available else snapshot.status,
            limitations=[
                "過去の価格変動に基づく記述統計であり、将来損失の上限を示しません。",
                "VaR/CVaRは観測期間・標本数・分布変化の影響を受けます。",
                "流動性・先物・オプション情報が未接続の場合、それらのリスクは評価していません。",
                "無効終値・無効日付・重複日は共通正規化処理で除外します。",
            ],
            methodology="日次終値リターン、年率換算252営業日、標本標準偏差、ヒストリカルVaR/CVaR(95%)、累積資産曲線からの最大ドローダウン",
        )
