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

        # 通常フロー・JPXフローの双方で共通して使う出力領域を初期化する。
        metrics = {}
        evidence = []
        scores = []
        record = next(
            (item for item in snapshot.records if isinstance(item, dict)),
            {},
        )

        # JPXは市場全体統計。Excelの市場区分や掲載単位に揺れがあっても
        # 4レコード全体を確認し、金額データを優先、なければ株数データを使う。
        is_jpx_source = snapshot.source == "jpx_official_investor_type_weekly"
        is_market_wide = is_jpx_source or any(
            isinstance(item, dict) and item.get("market_segment")
            for item in snapshot.records
        )

        if is_market_wide:
            candidates = [
                item for item in snapshot.records if isinstance(item, dict)
            ]
            preferred = [item for item in candidates if str(item.get("market_segment", "")).lower() == "prime"]
            if not preferred:
                preferred = candidates

            weighted = []
            unit_used = None
            for key, (label, weight) in self.JPX_FIELDS.items():
                value = None
                for item in preferred:
                    raw = item.get(key)
                    try:
                        parsed = float(raw)
                        if np.isfinite(parsed):
                            value = parsed
                            break
                    except (TypeError, ValueError):
                        continue
                unit = "JPY"
                metric_key = key
                scale = 1e12

                # JPX Excelで売買代金列を取得できない場合は、株数の純売買を
                # 別単位として評価する。円と株を同じ尺度で混ぜない。
                if value is None:
                    shares_key = key.replace("_net_yen", "_net_shares")
                    for item in preferred:
                        raw = item.get(shares_key)
                        try:
                            parsed = float(raw)
                            if np.isfinite(parsed):
                                value = parsed
                                metric_key = shares_key
                                unit = "shares"
                                scale = 1e9
                                break
                        except (TypeError, ValueError):
                            continue
                if value is None:
                    continue

                if unit_used is None:
                    unit_used = unit
                if unit != unit_used:
                    continue
                metrics[metric_key] = value
                weighted.append((float(np.tanh(value / scale)), weight))
                if unit == "JPY":
                    evidence.append(f"{label}={value / 1e8:.1f}億円")
                else:
                    evidence.append(f"{label}={value / 1e6:.1f}百万株")

            if weighted:
                total_weight = sum(weight for _, weight in weighted)
                score = sum(value * weight for value, weight in weighted) / total_weight
                confidence = min(.45, .20 + .05 * len(weighted))
                unit_label = "純売買代金" if unit_used == "JPY" else "純売買株数"
                summary = (
                    f"JPX公式の市場全体・投資主体別{unit_label}を評価しました"
                    "（個別銘柄フローではありません）。"
                )
                risks = [
                    "市場全体の週次統計であり、対象銘柄への直接的な資金流入を示しません。",
                    "金額データと株数データは単位を分けて評価し、混在させていません。",
                ]
                methodology = (
                    "投資主体別の純売買代金を1兆円で正規化し、主体別ウェイトで集約"
                    if unit_used == "JPY"
                    else "投資主体別の純売買株数を10億株で正規化し、主体別ウェイトで集約"
                )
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
            return AnalysisResult(
                department=self.name, symbol=request.symbol, signal=Signal.unavailable,
                score=0, confidence=0,
                summary="JPX市場全体データを読み込みましたが、対応する投資部門別の純売買金額・株数を抽出できません。",
                evidence=[], metrics={},
                risks=["JPX Excelの列名・単位と正規化フィールドの対応を再確認してください。"],
                data_as_of=snapshot.data_as_of, source=snapshot.source,
                data_quality=snapshot.quality, data_status=snapshot.status,
                limitations=["JPXデータは市場全体統計であり、個別銘柄の売買データではありません。"],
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
