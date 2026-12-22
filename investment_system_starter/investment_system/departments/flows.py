"""資金フロー分析。個別銘柄フローと市場全体フローを区別して評価する。"""
import numpy as np
from investment_system.common.schemas import AnalysisRequest, AnalysisResult, Signal
from investment_system.departments.base import AnalysisDepartment


class FlowAnalysis(AnalysisDepartment):
    name = "flows"

    JPX_FIELDS = {
        "foreign_investors_net_yen": ("海外投資家純売買", 0.30),
        "investment_trusts_net_yen": ("投資信託純売買", 0.15),
        "trust_banks_net_yen": ("信託銀行純売買", 0.15),
        "business_corporations_net_yen": ("事業法人純売買", 0.10),
        "individuals_net_yen": ("個人純売買", 0.10),
        "banks_net_yen": ("都銀・地銀等純売買", 0.05),
        "insurance_net_yen": ("生保・損保純売買", 0.05),
        "other_corporations_net_yen": ("その他法人純売買", 0.04),
        "securities_companies_net_yen": ("証券会社純売買", 0.03),
        "other_financial_net_yen": ("その他金融機関純売買", 0.03),
    }

    def analyze(self, request: AnalysisRequest) -> AnalysisResult:
        snapshot = request.datasets.get("flows")
        if snapshot is None or not snapshot.records:
            return AnalysisResult(
                department=self.name, symbol=request.symbol, signal=Signal.unavailable,
                score=0, confidence=0, summary="資金フローデータが未登録です。",
                risks=["投資主体別売買・ETFフロー・先物建玉データ未接続"],
                limitations=["flowsデータセットに純資金フロー、投資主体別純売買等を登録してください。"],
            )

        # JPXは市場全体統計。個別銘柄データと混在させず、プライム市場を優先する。
        record = next(
            (item for item in reversed(snapshot.records)
             if isinstance(item, dict) and item.get("market_segment") == "prime"),
            snapshot.records[-1],
        )
        scores, evidence, metrics = [], [], {}
        # source識別を優先する。JPXの市場全体データはsymbol=Noneで保存されるため、
        # 個別銘柄のフローと同じキー構造だけに依存して判定しない。
        is_jpx_source = snapshot.source == "jpx_official_investor_type_weekly"
        is_market_wide = is_jpx_source or (
            isinstance(snapshot.records, list)
            and any(
                isinstance(item, dict) and item.get("market_segment")
                for item in snapshot.records
            )
        )

        if is_market_wide:
            weighted = []
            for key, (label, weight) in self.JPX_FIELDS.items():
                try:
                    value = float(record[key])
                    if not np.isfinite(value):
                        continue
                except (KeyError, TypeError, ValueError):
                    continue
                metrics[key] = value
                score = float(np.tanh(value / 1e12))
                weighted.append((score, weight))
                evidence.append(f"{label}={value / 1e8:.1f}億円")
            if weighted:
                total_weight = sum(weight for _, weight in weighted)
                score = sum(value * weight for value, weight in weighted) / total_weight
                confidence = min(.45, .20 + .05 * len(weighted))
                summary = "JPX公式の市場全体・投資主体別売買を評価しました（個別銘柄フローではありません）。"
                risks = [
                    "市場全体の週次統計であり、対象銘柄への直接的な資金流入を示しません。",
                    "純売買額の符号と単位はJPX公表定義に従います。",
                ]
                methodology = "投資主体別の純売買代金を1兆円で正規化し、主体別ウェイトで集約"
                return AnalysisResult(
                    department=self.name, symbol=request.symbol,
                    signal=Signal.bullish if score >= .2 else Signal.bearish if score <= -.2 else Signal.neutral,
                    score=round(float(score), 4), confidence=confidence,
                    summary=summary, evidence=evidence, metrics=metrics, risks=risks,
                    data_as_of=snapshot.data_as_of, source=snapshot.source,
                    data_quality=snapshot.quality, data_status=snapshot.status,
                    limitations=["JPX投資部門別統計は市場全体の需給指標で、個別銘柄の需給を代替しません。"],
                    methodology=methodology,
                )

        specs = {
            "net_flow": (lambda x: np.tanh(x / 1e9), "純資金フロー"),
            "flow_pct": (lambda x: np.tanh(x / 2.0), "資金フロー比率"),
            "positioning_change": (lambda x: np.tanh(x / 10.0), "建玉変化"),
            "institutional_net": (lambda x: np.tanh(x / 1e9), "機関投資家純売買"),
            "etf_flow": (lambda x: np.tanh(x / 1e9), "ETF資金流入"),
        }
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
            methodology="純資金フロー・フロー比率・建玉変化の正規化スコア",
        )
