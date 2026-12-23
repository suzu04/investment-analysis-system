"""財務・バリュエーション分析。成長性・収益性・健全性・CFを分けて評価する。"""
import numpy as np

from investment_system.common.schemas import AnalysisRequest, AnalysisResult, Signal
from investment_system.departments.base import AnalysisDepartment


class FundamentalAnalysis(AnalysisDepartment):
    name = "fundamental"

    # PER/PBRは市場価格との時点整合が必要なため、J-Quants財務単体では評価しない。
    # 各指標は[-1, 1]へ正規化し、欠損項目は残りの重みで再正規化する。
    WEIGHTS = {
        "revenue_growth": 0.15,
        "operating_profit_growth": 0.18,
        "net_income_growth": 0.15,
        "eps_growth": 0.07,
        "roe": 0.15,
        "operating_margin_change": 0.08,
        "net_margin_change": 0.07,
        "equity_ratio": 0.07,
        "debt_to_equity": 0.04,
        "operating_cash_flow_to_net_income": 0.04,
    }

    TRANSFORMS = {
        "revenue_growth": lambda x: x * 2.0,
        "operating_profit_growth": lambda x: x * 1.5,
        "net_income_growth": lambda x: x * 1.5,
        "eps_growth": lambda x: x * 1.5,
        "roe": lambda x: (x - 0.08) * 5.0,
        "operating_margin_change": lambda x: x * 5.0,
        "net_margin_change": lambda x: x * 5.0,
        "equity_ratio": lambda x: (x - 0.30) * 2.0,
        "debt_to_equity": lambda x: (1.0 - x) / 2.0,
        "operating_cash_flow_to_net_income": lambda x: (x - 1.0) * 0.25,
    }

    LABELS = {
        "revenue_growth": "売上高前年同期比",
        "operating_profit_growth": "営業利益前年同期比",
        "net_income_growth": "純利益前年同期比",
        "eps_growth": "EPS前年同期比",
        "roe": "ROE",
        "operating_margin_change": "営業利益率前年差",
        "net_margin_change": "純利益率前年差",
        "equity_ratio": "自己資本比率",
        "debt_to_equity": "D/Eレシオ",
        "operating_cash_flow_to_net_income": "営業CF/純利益",
    }

    RAW_METRICS = (
        "revenue", "operating_profit", "ordinary_profit", "net_income",
        "eps", "total_assets", "equity", "equity_ratio", "debt_to_equity",
        "bps", "operating_cash_flow", "investing_cash_flow",
        "financing_cash_flow", "cash_and_equivalents", "roe",
        "forecast_revenue", "forecast_operating_profit", "forecast_net_income",
        "forecast_eps", "forecast_annual_dividend", "forecast_payout_ratio",
        "revenue_growth", "operating_profit_growth", "net_income_growth", "pe", "pb",
        "earnings_growth", "eps_growth", "operating_margin", "net_margin",
        "operating_margin_change", "net_margin_change",
        "operating_cash_flow_to_net_income", "free_cash_flow",
        "free_cash_flow_to_assets",
    )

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
        metrics = {}
        for key in self.RAW_METRICS:
            value = record.get(key)
            try:
                value = float(value)
            except (TypeError, ValueError):
                continue
            if np.isfinite(value):
                metrics[key] = value

        components = []
        evidence = []
        used_groups = set()
        group_by_metric = {
            "revenue_growth": "growth", "operating_profit_growth": "growth",
            "net_income_growth": "growth", "eps_growth": "growth",
            "roe": "profitability", "operating_margin_change": "profitability",
            "net_margin_change": "profitability",
            "equity_ratio": "balance_sheet", "debt_to_equity": "balance_sheet",
            "operating_cash_flow_to_net_income": "cash_flow",
        }
        for key, weight in self.WEIGHTS.items():
            value = metrics.get(key)
            if value is None:
                continue
            score = float(np.clip(self.TRANSFORMS[key](value), -1.0, 1.0))
            components.append((score, weight))
            used_groups.add(group_by_metric[key])
            evidence.append(f"{self.LABELS[key]}={value:.3g}")

        risks = list(snapshot.warnings or [])
        risks.append(
            "業種差・会計基準・一時損益を補正していない初期スコアです。"
        )
        risks.append(
            "PER/PBRは株価との基準日整合を確認していないため、この財務スコアには含めていません。"
        )
        if not components:
            return AnalysisResult(
                department=self.name,
                symbol=request.symbol,
                signal=Signal.unavailable,
                score=0,
                confidence=0,
                summary="財務データに評価可能な数値項目がありません。",
                risks=risks + [
                    "評価項目: 成長性、収益性、財務健全性、営業キャッシュフロー"
                ],
                metrics=metrics,
                data_as_of=snapshot.data_as_of,
                source=snapshot.source,
                data_quality=snapshot.quality,
                data_status=snapshot.status,
            )

        total_weight = sum(weight for _, weight in components)
        score = sum(value * weight for value, weight in components) / total_weight
        confidence = min(0.78, 0.25 + 0.12 * len(used_groups) + 0.025 * (len(components) - 1))
        return AnalysisResult(
            department=self.name,
            symbol=request.symbol,
            signal=Signal.bullish if score >= 0.2 else Signal.bearish if score <= -0.2 else Signal.neutral,
            score=round(float(score), 4),
            confidence=round(float(confidence), 4),
            summary=f"{len(components)}項目・{len(used_groups)}領域（成長性/収益性/健全性/CF）を評価しました。",
            evidence=evidence,
            metrics=metrics,
            risks=risks,
            data_as_of=snapshot.data_as_of,
            source=snapshot.source,
            data_quality=snapshot.quality,
            data_status=snapshot.status,
            methodology="前年同一会計期間との成長率、収益性、財務健全性、営業CFを欠損重み再配分で評価。市場価格を要するPER/PBRは除外。",
        )
