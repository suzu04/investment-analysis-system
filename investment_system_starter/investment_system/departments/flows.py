"""資金フローの観測値を整理する。異質な指標を恣意的に合成した売買スコアは作らない。"""
import math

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

        dated = [
            (str(row.get("date") or row.get("as_of") or row.get("observed_at") or ""), index, row)
            for index, row in enumerate(snapshot.records) if isinstance(row, dict)
        ]
        dated_rows = [(date, index, row) for date, index, row in dated if date]
        if dated_rows:
            observation_date = max(item[0] for item in dated_rows)
            latest_rows = [item[2] for item in dated_rows if item[0] == observation_date]
            if len(latest_rows) > 1:
                return AnalysisResult(
                    department=self.name, symbol=request.symbol, signal=Signal.unavailable,
                    score=0, confidence=0,
                    summary="最新観測日に複数の資金フローレコードがあります。対象・参加者・商品別の定義を確認できないため、単一レコードとして扱いません。",
                    evidence=[f"最新観測日={observation_date}", f"同日レコード数={len(latest_rows)}"],
                    risks=["同日複数レコードを単純に合算・平均せず、参加者・商品・市場などの区分を確認してください。"],
                    data_as_of=snapshot.data_as_of, source=snapshot.source,
                    data_quality=snapshot.quality, data_status=snapshot.status,
                    limitations=["現行の簡易フロー分析は単一の最新レコードを前提とします。複数系列は区分ごとにデータセットを分けてください。"],
                )
            record = latest_rows[0]
        else:
            observation_date, _, record = ("", len(dated) - 1, dated[-1][2]) if dated else ("", -1, {})

        keys = ("net_flow", "flow_pct", "positioning_change", "institutional_net", "etf_flow")
        labels = {
            "net_flow": "純資金フロー",
            "flow_pct": "資金フロー比率",
            "positioning_change": "建玉変化",
            "institutional_net": "機関投資家純売買",
            "etf_flow": "ETF資金流入",
        }
        metrics = {}
        evidence = []
        for key in keys:
            try:
                value = float(record[key])
                if not math.isfinite(value):
                    continue
            except (KeyError, TypeError, ValueError):
                continue
            metrics[key] = value
            evidence.append(f"{labels[key]}={value:.4g}")

        if not metrics:
            return AnalysisResult(
                department=self.name, symbol=request.symbol, signal=Signal.unavailable,
                score=0, confidence=0, summary="最新レコードに評価可能な資金フロー項目がありません。",
                risks=["対応項目: net_flow, flow_pct, positioning_change, institutional_net, etf_flow"],
                data_as_of=snapshot.data_as_of, source=snapshot.source,
                data_quality=snapshot.quality, data_status=snapshot.status,
            )

        return AnalysisResult(
            department=self.name, symbol=request.symbol, signal=Signal.neutral,
            score=0.0, confidence=0.25,
            summary=f"{len(metrics)}項目の資金フロー観測値を整理しました。異なる指標を合成した方向判定は行っていません。",
            evidence=evidence, metrics={**metrics, "observation_date": observation_date or None},
            risks=["資金フローの符号・単位・対象期間・参加者定義はデータ提供元の定義に依存します。"],
            data_as_of=snapshot.data_as_of, source=snapshot.source,
            data_quality=snapshot.quality, data_status=snapshot.status,
            limitations=[
                "金額系（net_flow / institutional_net / etf_flow）は通貨・倍率を揃えて解釈してください。",
                "flow_pct はパーセントポイント（例: 1.2 = 1.2%）を前提とします。",
                "positioning_change は提供元が定義する数量単位です。取引所・参加者・契約の異なる値を直接比較しないでください。",
                "項目間の単位・意味・対象期間が異なるため、単純平均による総合スコアや強弱判定は行いません。",
                "日付がある場合は最新日付のレコードを使用します。日付がない場合は入力順の末尾を使用するため、入力順を確認してください。",
            ],
            methodology="最新観測レコードの項目別抽出。指標間の合成・売買方向の推定は行わない。",
        )
