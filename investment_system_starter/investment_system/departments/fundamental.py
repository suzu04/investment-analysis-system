"""財務・バリュエーション分析。存在する財務項目だけを評価する。"""
import numpy as np

from investment_system.common.schemas import AnalysisRequest, AnalysisResult, Signal
from investment_system.departments.base import AnalysisDepartment


class FundamentalAnalysis(AnalysisDepartment):
    name = "fundamental"

    def analyze(self, request: AnalysisRequest) -> AnalysisResult:
        snapshot = request.datasets.get("fundamental")
        if snapshot is None or not snapshot.records:
            return AnalysisResult(
                department=self.name,
                symbol=request.symbol,
                signal=Signal.unavailable,
                score=0,
                confidence=0,
                summary="財務データが未登録です。",
                risks=["財務諸表・バリュエーションデータ未接続"],
            )

        record = snapshot.records[-1]
        components, evidence, metrics = [], [], {}

        def number(key):
            value = record.get(key)
            try:
                value = float(value)
            except (TypeError, ValueError):
                return None
            return value if np.isfinite(value) else None

        def add(key, transform, label):
            value = number(key)
            if value is None:
                return
            metrics[key] = value
            components.append(float(np.clip(transform(value), -1, 1)))
            evidence.append(f"{label}={value:.3g}")

        # 成長率は同じ会計期間区分の前年累計値との比較。
        add("revenue_growth", lambda x: x * 3, "売上高前年同期比")
        add("earnings_growth", lambda x: x * 2, "営業利益前年同期比")
        add("roe", lambda x: (x - 0.08) * 5, "ROE")
        add("pe", lambda x: (18 - x) / 18 if x > 0 else -1, "PER")
        add("pb", lambda x: (2.0 - x) / 2 if x > 0 else -1, "PBR")
        add("debt_to_equity", lambda x: (1.0 - x) / 2, "D/E")

        # スコアに直接使わない開示値も、後続モジュールで再利用できるよう保持。
        for key in (
            "revenue", "operating_profit", "ordinary_profit", "net_income",
            "eps", "total_assets", "equity", "equity_ratio", "bps",
            "operating_cash_flow", "investing_cash_flow", "financing_cash_flow",
            "cash_and_equivalents", "forecast_revenue", "forecast_operating_profit",
            "forecast_net_income", "forecast_eps", "forecast_annual_dividend",
            "forecast_payout_ratio",
        ):
            value = number(key)
            if value is not None:
                metrics[key] = value

        risks = list(snapshot.warnings or [])
        risks.append("業種差・会計基準・一時損益を補正していない初期スコアです。")
        if not components:
            return AnalysisResult(
                department=self.name,
                symbol=request.symbol,
                signal=Signal.unavailable,
                score=0,
                confidence=0,
                summary="財務データに評価可能な数値項目がありません。",
                risks=risks + [
                    "必要項目: revenue_growth, earnings_growth, roe, pe, pb, debt_to_equity"
                ],
                metrics=metrics,
                data_as_of=snapshot.data_as_of,
                source=snapshot.source,
                data_quality=snapshot.quality,
                data_status=snapshot.status,
            )

        score = float(np.mean(components))
        return AnalysisResult(
            department=self.name,
            symbol=request.symbol,
            signal=Signal.bullish if score >= .2 else Signal.bearish if score <= -.2 else Signal.neutral,
            score=round(score, 4),
            confidence=min(.8, .25 + .1 * len(components)),
            summary=f"{len(components)}項目の財務・バリュエーション指標を評価しました。",
            evidence=evidence,
            metrics=metrics,
            risks=risks,
            data_as_of=snapshot.data_as_of,
            source=snapshot.source,
            data_quality=snapshot.quality,
            data_status=snapshot.status,
            methodology="成長性・収益性・PER/PBR・財務レバレッジのルールベース評価",
        )
