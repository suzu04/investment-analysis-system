"""資金フロー分析。投資主体別売買・ETFフロー・先物建玉を共通形式で評価する。"""
import numpy as np
from investment_system.common.schemas import AnalysisRequest, AnalysisResult, Signal
from investment_system.departments.base import AnalysisDepartment


class FlowAnalysis(AnalysisDepartment):
    name = "flows"

    def analyze(self, request: AnalysisRequest) -> AnalysisResult:
        snapshot = request.datasets.get("flows")
        if snapshot is None or not snapshot.records:
            return AnalysisResult(
                department=self.name, symbol=request.symbol, signal=Signal.unavailable,
                score=0, confidence=0, summary="資金フローデータが未登録です。",
                risks=["投資主体別売買・ETFフロー・先物建玉データ未接続"],
                limitations=["flowsデータセットに net_flow, flow_pct, positioning_change 等を登録してください。"],
            )
        record = snapshot.records[-1]
        specs = {
            "net_flow": (lambda x: np.tanh(x / 1e9), "純資金フロー"),
            "flow_pct": (lambda x: np.tanh(x / 2.0), "資金フロー比率"),
            "positioning_change": (lambda x: np.tanh(x / 10.0), "建玉変化"),
            "institutional_net": (lambda x: np.tanh(x / 1e9), "機関投資家純売買"),
            "etf_flow": (lambda x: np.tanh(x / 1e9), "ETF資金流入"),
        }
        scores, evidence, metrics = [], [], {}
        for key, (transform, label) in specs.items():
            try:
                value = float(record[key])
                if not np.isfinite(value):
                    continue
            except (KeyError, TypeError, ValueError):
                continue
            metrics[key] = value
            scores.append(float(np.clip(transform(value), -1, 1)))
            evidence.append(f"{label}={value:.4g}")
        if not scores:
            return AnalysisResult(
                department=self.name, symbol=request.symbol, signal=Signal.unavailable,
                score=0, confidence=0, summary="評価可能な資金フロー項目がありません。",
                risks=["対応項目: net_flow, flow_pct, positioning_change, institutional_net, etf_flow"],
                data_as_of=snapshot.data_as_of, source=snapshot.source,
                data_quality=snapshot.quality, data_status=snapshot.status,
            )
        score = float(np.mean(scores))
        return AnalysisResult(
            department=self.name, symbol=request.symbol,
            signal=Signal.bullish if score >= .2 else Signal.bearish if score <= -.2 else Signal.neutral,
            score=round(score, 4), confidence=min(.75, .25 + .1 * len(scores)),
            summary=f"{len(scores)}項目の資金フロー指標を評価しました。",
            evidence=evidence, metrics=metrics,
            risks=["資金フローの符号・単位・対象期間はデータ提供元の定義に依存します。"],
            data_as_of=snapshot.data_as_of, source=snapshot.source,
            data_quality=snapshot.quality, data_status=snapshot.status,
            limitations=[
                "スコア計算の単位前提: net_flow / institutional_net / etf_flow は unit に記載した通貨の実額、flow_pct はパーセントポイント（例: 1.2 = 1.2%）、positioning_change は提供元の数量単位です。",
                "通貨・倍率（円/百万円/億円）・フロー対象期間・建玉の定義が異なる値を混在させるとスコアは比較不能です。事前に統一してください。",
                "各項目を同じ重みで平均する初期ルールであり、資金規模・市場・公表頻度による補正は行いません。",
            ],
            methodology="純資金フロー・フロー比率・建玉変化の正規化スコア（単位前提はlimitations参照）",
        )
