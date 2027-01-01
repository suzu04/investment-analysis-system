"""マクロ環境分析。データセットに存在する指標のみを評価する。"""
import json
import numpy as np
from datetime import date, datetime
from investment_system.common.schemas import AnalysisRequest, AnalysisResult, Signal
from investment_system.common.data_reliability import input_data_reliability
from investment_system.departments.base import AnalysisDepartment


def _macro_observation_date(row: dict) -> str | None:
    value = row.get("date") or row.get("as_of") or row.get("observed_at")
    if value is None or not str(value).strip():
        return None
    raw = str(value).strip()
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        try:
            return date.fromisoformat(raw).isoformat()
        except ValueError:
            return "INVALID:" + raw


class MacroAnalysis(AnalysisDepartment):
    name = "macro"

    def analyze(self, request: AnalysisRequest) -> AnalysisResult:
        snapshot = request.datasets.get("macro")
        if snapshot is None or not snapshot.records:
            return AnalysisResult(department=self.name, symbol=request.symbol, signal=Signal.unavailable,
                score=0, confidence=0, summary="金利・物価・景気・為替データが未登録です。",
                risks=["マクロ経済データ未接続"])
        records = [row for row in snapshot.records if isinstance(row, dict)]
        dated_records = [(_macro_observation_date(row), index, row)
                         for index, row in enumerate(records)]
        dated = [item for item in dated_records if item[0] is not None]
        undated_count = sum(item[0] is None for item in dated_records)
        invalid_dates = sorted({item[0] for item in dated if item[0].startswith("INVALID:")})
        if invalid_dates or (dated and undated_count):
            reason = "日付形式が不正" if invalid_dates else "日付付き・日付なしが混在"
            return AnalysisResult(
                department=self.name, symbol=request.symbol, signal=Signal.unavailable,
                score=0, confidence=0,
                summary=f"マクロ時系列の{reason}により、最新値を安全に選択できません。",
                evidence=[f"不正日付={invalid_dates}" ] if invalid_dates else [
                    f"日付付き={len(dated)}", f"日付なし={undated_count}"
                ],
                risks=["全てのマクロ観測レコードにdate / as_of / observed_atを付与し、形式を統一してください。"],
                metrics={**input_data_reliability(snapshot), "method_confidence": 0.0},
                data_as_of=snapshot.data_as_of, source=snapshot.source,
                data_quality=snapshot.quality, data_status=snapshot.status,
                limitations=["日付欠損・不正を含む時系列から最新値を推定しません。"],
            )
        if dated:
            observation_date = max(item[0] for item in dated)
            latest_rows = [item[2] for item in dated if item[0] == observation_date]
            regions = {
                str(row.get("region") or row.get("country") or row.get("geography")).strip()
                for row in records
                if row.get("region") or row.get("country") or row.get("geography")
            }
            currencies = {
                str(row.get("currency")).strip().upper()
                for row in records if row.get("currency")
            }
            region_missing = any(
                not (row.get("region") or row.get("country") or row.get("geography"))
                for row in records
            )
            currency_missing = any(not row.get("currency") for row in records)
            if len(regions) > 1 or len(currencies) > 1 or (regions and region_missing) or (currencies and currency_missing):
                reasons = []
                if len(regions) > 1 or (regions and region_missing):
                    reasons.append("地域=" + ", ".join(sorted(regions)) + (" / 未設定あり" if region_missing else ""))
                if len(currencies) > 1 or (currencies and currency_missing):
                    reasons.append("通貨=" + ", ".join(sorted(currencies)) + (" / 未設定あり" if currency_missing else ""))
                return AnalysisResult(
                    department=self.name, symbol=request.symbol, signal=Signal.unavailable,
                    score=0, confidence=0,
                    summary="マクロ時系列に複数の国・地域または通貨の混在・欠損があるため、単一系列として評価できません。",
                    evidence=[f"最新観測日={observation_date}", *reasons],
                    risks=["異なる国・地域・通貨のマクロ指標を混在させず、地域ごと・通貨ごとにデータセットを分けてください。"],
                    metrics={**input_data_reliability(snapshot), "method_confidence": 0.0},
                    data_as_of=snapshot.data_as_of, source=snapshot.source,
                    data_quality=snapshot.quality, data_status=snapshot.status,
                    limitations=["地域・通貨が一部未設定の時系列は、同一系列と仮定しません。"],
                )
            unique_latest = {json.dumps(row, sort_keys=True, ensure_ascii=False, default=str)
                             for row in latest_rows}
            if len(unique_latest) > 1:
                return AnalysisResult(
                    department=self.name, symbol=request.symbol, signal=Signal.unavailable,
                    score=0, confidence=0,
                    summary="マクロ時系列の最新観測日に複数の異なるレコードがあり、単一値を選択できません。",
                    evidence=[f"最新観測日={observation_date}", f"同日レコード数={len(latest_rows)}"],
                    risks=["同日複数レコードを入力順で選ばず、指標・地域ごとにデータセットを分けるか、1行に統合してください。"],
                    metrics={**input_data_reliability(snapshot), "method_confidence": 0.0},
                    data_as_of=snapshot.data_as_of, source=snapshot.source,
                    data_quality=snapshot.quality, data_status=snapshot.status,
                    limitations=["同一観測日の異なるマクロレコードは自動合成しません。"],
                )
            record = latest_rows[-1]
        else:
            record = records[-1] if records else {}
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
                evidence=evidence, metrics={**metrics, "observation_date": observation_date, **input_data_reliability(snapshot), "method_confidence": 0.0},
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
            evidence=evidence, metrics={**metrics, "observation_date": observation_date, "method_confidence": round(min(.7, .2 + .1 * len(scores)), 4)},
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
