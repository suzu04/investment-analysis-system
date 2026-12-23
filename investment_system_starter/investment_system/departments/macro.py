"""マクロ環境分析。指標の定義・単位を区別して評価する。"""
import numpy as np
from investment_system.common.schemas import AnalysisRequest, AnalysisResult, Signal
from investment_system.departments.base import AnalysisDepartment


class MacroAnalysis(AnalysisDepartment):
    name = "macro"

    def analyze(self, request: AnalysisRequest) -> AnalysisResult:
        snapshot = request.datasets.get("macro")
        if snapshot is None or not snapshot.records:
            return AnalysisResult(
                department=self.name, symbol=request.symbol,
                signal=Signal.unavailable, score=0, confidence=0,
                summary="金利・物価・景気・為替データが未登録です。",
                risks=["マクロ経済データ未接続"],
            )

        record = snapshot.records[-1]
        rules = {
            "gdp_growth": (lambda x: x * 2, "GDP成長率"),
            "inflation": (lambda x: (2.0 - x) / 4, "消費者物価上昇率"),
            "producer_price_inflation": (
                lambda x: (2.0 - x) / 4,
                "国内企業物価指数・前年比（CPIではない）",
            ),
            "policy_rate_change": (lambda x: -x * 2, "無担保コールO/N物レートの約1か月変化"),
            "unemployment_change": (lambda x: -x * 3, "失業率変化"),
            "fx_change_pct": (lambda x: x * .5, "ドル円変化率（円安方向がプラス）"),
            "money_supply_growth_pct": (
                lambda x: x * .05,
                "M2前年比（流動性の参考指標）",
            ),
        }
        scores, evidence, metrics = [], [], {}
        for key, (fn, label) in rules.items():
            try:
                value = float(record[key])
                if not np.isfinite(value):
                    continue
            except (KeyError, TypeError, ValueError):
                continue
            metrics[key] = value
            scores.append(float(np.clip(fn(value), -1, 1)))
            evidence.append(f"{label}={value:.3g}")

        if not scores:
            return AnalysisResult(
                department=self.name, symbol=request.symbol,
                signal=Signal.unavailable, score=0, confidence=0,
                summary="評価可能なマクロ指標がありません。",
                risks=[
                    "対応項目: gdp_growth, inflation, producer_price_inflation, "
                    "policy_rate_change, unemployment_change, fx_change_pct, "
                    "money_supply_growth_pct"
                ],
                data_as_of=snapshot.data_as_of, source=snapshot.source,
                data_quality=snapshot.quality, data_status=snapshot.status,
            )

        score = float(np.mean(scores))
        return AnalysisResult(
            department=self.name, symbol=request.symbol,
            signal=Signal.bullish if score >= .2 else Signal.bearish if score <= -.2 else Signal.neutral,
            score=round(score, 4), confidence=min(.7, .2 + .1 * len(scores)),
            summary=f"{len(scores)}種類のマクロ指標から環境を評価しました。",
            evidence=evidence, metrics=metrics,
            risks=[
                "為替変化の株価影響は輸出入構造・業種で異なります。",
                "国内企業物価指数はCPIではなく、企業間取引の物価指標です。",
                "指標ごとに観測日・公表頻度が異なります。",
                "国・通貨・資産クラスによって指標の影響方向は異なります。",
            ],
            data_as_of=snapshot.data_as_of, source=snapshot.source,
            data_quality=snapshot.quality, data_status=snapshot.status,
            methodology="公式統計の観測値と前月近傍の変化を用いた簡易ルールベース評価",
        )
