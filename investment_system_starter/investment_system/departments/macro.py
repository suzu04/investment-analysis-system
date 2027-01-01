"""マクロ環境分析。データセットに存在する指標のみを評価する。"""
import numpy as np
from investment_system.common.schemas import AnalysisRequest, AnalysisResult, Signal
from investment_system.departments.base import AnalysisDepartment


class MacroAnalysis(AnalysisDepartment):
    name = "macro"

    def analyze(self, request: AnalysisRequest) -> AnalysisResult:
        snapshot = request.datasets.get("macro")
        if snapshot is None or not snapshot.records:
            return AnalysisResult(department=self.name, symbol=request.symbol, signal=Signal.unavailable,
                score=0, confidence=0, summary="金利・物価・景気・為替データが未登録です。",
                risks=["マクロ経済データ未接続"])
        dated_records = [
            (str(row.get("date") or row.get("as_of") or row.get("observed_at") or "")[:10], index, row)
            for index, row in enumerate(snapshot.records) if isinstance(row, dict)
        ]
        dated_records = [item for item in dated_records if item[0]]
        if dated_records:
            observation_date = max(item[0] for item in dated_records)
            latest_rows = [item[2] for item in dated_records if item[0] == observation_date]
            # 最新日だけでなく、時系列全体の地域・通貨を検査する。
            # 古い期間に別地域の値が混在している場合も、単一系列として評価しない。
            regions = {
                str(item[2].get("region") or item[2].get("country") or item[2].get("geography")).strip()
                for item in dated_records
                if item[2].get("region") or item[2].get("country") or item[2].get("geography")
            }
            currencies = {
                str(item[2].get("currency")).strip().upper()
                for item in dated_records
                if item[2].get("currency")
            }
            if len(regions) > 1 or len(currencies) > 1:
                reasons = []
                if len(regions) > 1:
                    reasons.append("地域=" + ", ".join(sorted(regions)))
                if len(currencies) > 1:
                    reasons.append("通貨=" + ", ".join(sorted(currencies)))
                return AnalysisResult(
                    department=self.name, symbol=request.symbol, signal=Signal.unavailable,
                    score=0, confidence=0,
                    summary="マクロ時系列に複数の国・地域または通貨が混在しているため、単一系列として評価できません。",
                    evidence=[f"最新観測日={observation_date}", *reasons],
                    risks=["異なる国・地域・通貨のマクロ指標を混在させず、地域ごと・通貨ごとにデータセットを分けてください。"],
                    data_as_of=snapshot.data_as_of, source=snapshot.source,
                    data_quality=snapshot.quality, data_status=snapshot.status,
                    limitations=["時系列全体の地域・通貨の一貫性を確認できないため、自動選択や換算は行いません。"],
                )
            record = max(dated_records, key=lambda item: item[1])[2]
        else:
            record = next((row for row in reversed(snapshot.records) if isinstance(row, dict)), {})
            observation_date = None
        # 為替変化は通貨ペア・輸出入構造で影響方向が変わるため、
        # 汎用的な景気スコアには混ぜない。インフレ率も国・地域ごとの
        # 目標値が入力されている場合に限り、その目標との差で評価する。
        rules = {
            "gdp_growth": (lambda x: x * 2, "GDP成長率"),
            "policy_rate_change": (lambda x: -x * 2, "政策金利変化"),
            "unemployment_change": (lambda x: -x * 3, "失業率変化"),
        }
        scores, evidence, metrics = [], [], {}
        for key, (fn, label) in rules.items():
            try:
                value = float(record[key])
                if not np.isfinite(value): continue
            except (KeyError, TypeError, ValueError):
                continue
            metrics[key] = value
            scores.append(float(np.clip(fn(value), -1, 1)))
            evidence.append(f"{label}={value:.3g}")

        for key in ("inflation", "fx_change_pct"):
            try:
                value = float(record[key])
                if not np.isfinite(value): continue
            except (KeyError, TypeError, ValueError):
                continue
            metrics[key] = value
            if key == "inflation":
                try:
                    target = float(record["inflation_target"])
                    if not np.isfinite(target):
                        raise ValueError
                except (KeyError, TypeError, ValueError):
                    evidence.append(f"インフレ率={value:.3g}（目標値未設定・参考情報）")
                    continue
                metrics["inflation_target"] = target
                scores.append(float(np.clip((target - value) / 4, -1, 1)))
                evidence.append(f"インフレ率={value:.3g}, 目標={target:.3g}")
            else:
                evidence.append(f"為替変化率={value:.3g}（参考情報・総合スコア対象外）")

        if not scores:
            return AnalysisResult(department=self.name, symbol=request.symbol, signal=Signal.unavailable,
                score=0, confidence=0, summary="総合スコアに使用できるマクロ指標がありません。参考観測値は指標として保持しました。",
                evidence=evidence, metrics={**metrics, "observation_date": observation_date},
                risks=["GDP成長率・政策金利変化・失業率変化、または目標値付きインフレ率が必要です。"],
                data_as_of=snapshot.data_as_of, source=snapshot.source,
                data_quality=snapshot.quality, data_status=snapshot.status,
                limitations=[
                    "為替変化は通貨ペア・輸出入構造により影響方向が異なるため、汎用スコアには含めません。",
                    "インフレ率は inflation_target が同じ地域・期間・単位で指定された場合のみ評価します。",
                ])
        score = float(np.mean(scores))
        return AnalysisResult(department=self.name, symbol=request.symbol,
            signal=Signal.bullish if score >= .2 else Signal.bearish if score <= -.2 else Signal.neutral,
            score=round(score, 4), confidence=min(.7, .2 + .1 * len(scores)),
            summary=f"{len(scores)}種類のマクロ指標から環境を評価しました。",
            evidence=evidence, metrics={**metrics, "observation_date": observation_date},
            risks=["国・通貨・資産クラスによって指標の影響方向は異なります。"] + (
                [f"入力データ状態: {snapshot.status.value}"]
                if snapshot.status.value in {"stale", "partial", "unavailable"} else []
            ),
            data_as_of=snapshot.data_as_of, source=snapshot.source,
            data_quality=snapshot.quality, data_status=snapshot.status,
            limitations=[
                "gdp_growth・inflation・inflation_target・policy_rate_change・unemployment_change・fx_change_pct はパーセントポイント単位を前提とします（例: 1.5 = 1.5%）。",
                "policy_rate_change と unemployment_change は水準ではなく変化幅を入力してください。",
                "為替変化率は参考観測値として保持しますが、通貨ペア・輸出入構造・投資対象によって影響方向が異なるため総合スコアには含めません。",
                "インフレ率は inflation_target が入力されている場合のみ目標との差をスコア化します。目標値は同じ地域・期間・単位で揃えてください。",
                "国・地域・観測頻度・季節調整・改定値の区別は入力側で揃えてください。異なる地域の値を同じレコードに混在させないでください。",
                "指標ごとの簡易ルールを等ウェイト平均した参考値であり、景気局面判定や将来予測として検証されたモデルではありません。",
            ],
            methodology="最新観測レコードから景気・物価・金融政策・雇用・為替の指標を抽出し、各ルールスコアを等ウェイト平均。")
