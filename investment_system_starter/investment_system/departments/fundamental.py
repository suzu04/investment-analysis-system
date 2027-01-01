"""財務・バリュエーション分析。存在する財務項目だけを評価する。"""
import json
from datetime import date, datetime
import numpy as np
from investment_system.common.schemas import AnalysisRequest, AnalysisResult, Signal
from investment_system.common.data_reliability import input_data_reliability
from investment_system.departments.base import AnalysisDepartment


class FundamentalAnalysis(AnalysisDepartment):
    name = "fundamental"

    def analyze(self, request: AnalysisRequest) -> AnalysisResult:
        snapshot = request.datasets.get("fundamental")
        if snapshot is None or not snapshot.records:
            return AnalysisResult(department=self.name, symbol=request.symbol, signal=Signal.unavailable,
                score=0, confidence=0, summary="財務データが未登録です。",
                risks=["財務諸表・バリュエーションデータ未接続"])
        records = [row for row in snapshot.records if isinstance(row, dict)]
        symbol_keys = ("symbol", "ticker", "instrument", "instrument_id", "code")
        tagged_records = [
            row for row in records
            if any(row.get(key) is not None and str(row.get(key)).strip() for key in symbol_keys)
        ]
        symbol_scope_exclusions = 0
        if tagged_records:
            matching_records = [
                row for row in tagged_records
                if all(
                    str(row.get(key)).strip() == request.symbol
                    for key in symbol_keys
                    if row.get(key) is not None and str(row.get(key)).strip()
                )
            ]
            symbol_scope_exclusions = len(records) - len(matching_records)
            records = matching_records
            if not records:
                return AnalysisResult(
                    department=self.name, symbol=request.symbol, signal=Signal.unavailable,
                    score=0, confidence=0,
                    summary="共通財務データに分析対象銘柄のレコードがありません。",
                    risks=[f"対象銘柄 {request.symbol} と一致する財務レコードがないため、他銘柄の値で代用していません。"],
                    metrics={**input_data_reliability(snapshot),
                        "symbol_filter_applied": True,
                        "excluded_other_or_untagged_record_count": symbol_scope_exclusions,
                    },
                    data_as_of=snapshot.data_as_of, source=snapshot.source,
                    data_quality=snapshot.quality, data_status=snapshot.status,
                    limitations=["銘柄識別子がある共通スナップショットは、要求銘柄と完全一致する行だけを使用します。"],
                )
        if (
            records and not tagged_records
            and snapshot.symbol is not None
            and str(snapshot.symbol).strip() != request.symbol
        ):
            return AnalysisResult(
                department=self.name, symbol=request.symbol, signal=Signal.unavailable,
                score=0, confidence=0,
                summary="銘柄共通スナップショットですが、財務レコードに銘柄識別子がありません。",
                risks=[
                    f"スナップショット対象={snapshot.symbol}、分析対象={request.symbol}。"
                    "銘柄を特定できない財務レコードを流用していません。"
                ],
                metrics={**input_data_reliability(snapshot), "symbol_filter_applied": False, "symbol_scope_rejected": True},
                data_as_of=snapshot.data_as_of, source=snapshot.source,
                data_quality=snapshot.quality, data_status=snapshot.status,
                limitations=["共通スナップショットでは各財務レコードにsymbol/ticker等を付与してください。"],
            )
        if not records:
            return AnalysisResult(department=self.name, symbol=request.symbol, signal=Signal.unavailable,
                score=0, confidence=0, summary="財務データに有効なレコードがありません。",
                risks=["財務レコードが空、またはオブジェクト形式ではありません。"],
                data_as_of=snapshot.data_as_of, source=snapshot.source,
                data_quality=snapshot.quality, data_status=snapshot.status)
        def observation_key(row):
            return str(row.get("date") or row.get("as_of") or row.get("period_end") or "").strip()

        def canonical_observation_date(value):
            """ISO日付・ISO日時を暦日に正規化し、解釈不能な日付を拒否する。"""
            try:
                parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                try:
                    parsed_date = date.fromisoformat(value)
                except ValueError:
                    return None
                return parsed_date.isoformat()
            return parsed.date().isoformat()

        dated_records = [(observation_key(row), row) for row in records]
        dated = [(raw_date, canonical_observation_date(raw_date))
                 for raw_date, _ in dated_records if raw_date]
        if any(not raw_date for raw_date, _ in dated_records) and any(raw_date for raw_date, _ in dated_records):
            return AnalysisResult(
                department=self.name, symbol=request.symbol, signal=Signal.unavailable,
                score=0, confidence=0,
                summary="日付付きと日付なしの財務レコードが混在し、新旧を安全に判定できません。",
                risks=["全ての財務レコードにdate / as_of / period_endを付与してください。"],
                metrics={**input_data_reliability(snapshot), "dated_record_count": len(dated), "undated_record_count": sum(not raw_date for raw_date, _ in dated_records),
                         "symbol_filter_applied": bool(tagged_records),
                         "excluded_other_or_untagged_record_count": symbol_scope_exclusions},
                data_as_of=snapshot.data_as_of, source=snapshot.source,
                data_quality=snapshot.quality, data_status=snapshot.status,
                limitations=["日付なしのレコードを最新データと仮定していません。"],
            )
        invalid_dates = [raw_date for raw_date, canonical in dated if canonical is None]
        if invalid_dates:
            return AnalysisResult(
                department=self.name, symbol=request.symbol, signal=Signal.unavailable,
                score=0, confidence=0,
                summary="財務データの日付形式を解釈できないため、新旧を安全に判定できません。",
                evidence=[f"解釈できない日付={value}" for value in invalid_dates[:5]],
                risks=["date / as_of / period_end は YYYY-MM-DD またはISO日時形式で登録してください。"],
                metrics={**input_data_reliability(snapshot), "invalid_observation_dates": invalid_dates,
                         "symbol_filter_applied": bool(tagged_records),
                         "excluded_other_or_untagged_record_count": symbol_scope_exclusions},
                data_as_of=snapshot.data_as_of, source=snapshot.source,
                data_quality=snapshot.quality, data_status=snapshot.status,
                limitations=["日付形式が不明な財務レコードは自動変換・推測していません。"],
            )
        if dated:
            latest_date = max(canonical for _, canonical in dated)
            latest_records = [
                row for raw_date, row in dated_records
                if raw_date and canonical_observation_date(raw_date) == latest_date
            ]
        else:
            latest_date = None
            latest_records = records
        unique_records = {
            json.dumps(row, sort_keys=True, ensure_ascii=False, default=str)
            for row in latest_records
        }
        if dated and len(unique_records) > 1:
            return AnalysisResult(department=self.name, symbol=request.symbol, signal=Signal.unavailable,
                score=0, confidence=0,
                summary="最新の財務日付に異なる複数レコードがあり、対象期間・会計定義を特定できません。",
                evidence=[f"最新日付={latest_date or '不明'}", f"同日レコード数={len(latest_records)}"],
                risks=["同一最新日付の財務レコードを入力順で選択していません。期間・連結/単体・指標定義を分けて登録してください。"],
                metrics={**input_data_reliability(snapshot), "observation_date": latest_date, "ambiguous_record_count": len(latest_records),
                         "symbol_filter_applied": bool(tagged_records),
                         "excluded_other_or_untagged_record_count": symbol_scope_exclusions},
                data_as_of=snapshot.data_as_of, source=snapshot.source,
                data_quality=snapshot.quality, data_status=snapshot.status,
                limitations=["同一日付の複数レコードは自動統合せず、データの対象期間と会計定義を確認する必要があります。"])
        if not dated and len(unique_records) > 1:
            return AnalysisResult(department=self.name, symbol=request.symbol, signal=Signal.unavailable,
                score=0, confidence=0,
                summary="財務レコードに日付がなく、複数レコードの新旧を判定できません。",
                risks=["date / as_of / period_end のいずれかを付与してください。"],
                metrics={**input_data_reliability(snapshot), "ambiguous_record_count": len(latest_records),
                         "symbol_filter_applied": bool(tagged_records),
                         "excluded_other_or_untagged_record_count": symbol_scope_exclusions},
                data_as_of=snapshot.data_as_of, source=snapshot.source,
                data_quality=snapshot.quality, data_status=snapshot.status)
        record = latest_records[0]
        group_components = {
            "growth": [], "profitability": [], "valuation": [], "leverage": [],
        }
        evidence, metrics = [], input_data_reliability(snapshot)
        metrics["symbol_filter_applied"] = bool(tagged_records)
        metrics["excluded_other_or_untagged_record_count"] = symbol_scope_exclusions
        accounting_scope = (
            record.get("accounting_scope") or record.get("consolidation")
            or record.get("statement_scope") or record.get("financial_scope")
        )
        if accounting_scope is not None and str(accounting_scope).strip():
            metrics["accounting_scope"] = str(accounting_scope).strip()
        else:
            metrics["accounting_scope"] = "unspecified"
        if latest_date:
            metrics["observation_date"] = latest_date
        if record.get("period_end") is not None:
            metrics["period_end"] = str(record.get("period_end"))
        if record.get("fiscal_period") is not None:
            metrics["fiscal_period"] = str(record.get("fiscal_period"))
        def add(key, group, transform, label):
            units = record.get("units") if isinstance(record.get("units"), dict) else {}
            unit = record.get(f"{key}_unit", units.get(key))
            normalized_unit = str(unit).strip().lower() if unit is not None else None
            ratio_units = {"ratio", "decimal_ratio", "fraction", "decimal"}
            multiple_units = {"multiple", "x", "times"}
            expected_units = ratio_units if key in {
                "revenue_growth", "earnings_growth", "roe", "debt_to_equity"
            } else multiple_units
            if normalized_unit is not None and normalized_unit not in expected_units:
                invalid_units[key] = normalized_unit
                evidence.append(f"{label}: 単位={normalized_unit}のため評価対象外")
                return
            value = record.get(key)
            try:
                value = float(value)
            except (TypeError, ValueError):
                return
            if not np.isfinite(value):
                return
            metrics[key] = value
            group_components[group].append(float(np.clip(transform(value), -1, 1)))
            evidence.append(f"{label}={value:.3g}")
        invalid_units = {}
        add("revenue_growth", "growth", lambda x: x * 3, "売上成長率")
        add("earnings_growth", "growth", lambda x: x * 2, "利益成長率")
        add("roe", "profitability", lambda x: (x - 0.08) * 5, "ROE")
        add("pe", "valuation", lambda x: (18 - x) / 18 if x > 0 else -1, "PER")
        add("pb", "valuation", lambda x: (2.0 - x) / 2 if x > 0 else -1, "PBR")
        add("debt_to_equity", "leverage", lambda x: -1.0 if x < 0 else (1.0 - x) / 2, "D/E")
        metric_count = sum(len(values) for values in group_components.values())
        group_scores = {
            group: float(np.mean(values))
            for group, values in group_components.items() if values
        }
        if not group_scores:
            missing_metrics = [
                key for key in (
                    "revenue_growth", "earnings_growth", "roe", "pe", "pb", "debt_to_equity"
                ) if key not in metrics
            ]
            unavailable_metrics = {
                "accounting_scope": metrics["accounting_scope"],
                "observation_date": latest_date,
                "invalid_metric_units": invalid_units,
                "available_metric_count": 0,
                "available_group_count": 0,
                "metric_coverage": 0.0,
                "missing_metrics": missing_metrics,
            }
            return AnalysisResult(
                department=self.name, symbol=request.symbol, signal=Signal.unavailable,
                score=0, confidence=0,
                summary="財務データに評価可能な数値項目がありません。",
                evidence=evidence,
                risks=[
                    "必要項目: revenue_growth, earnings_growth, roe, pe, pb, debt_to_equity",
                    *([f"単位不適合で除外した項目: {', '.join(sorted(invalid_units))}"] if invalid_units else []),
                ],
                metrics={**unavailable_metrics, **input_data_reliability(snapshot),
                         "symbol_filter_applied": bool(tagged_records),
                         "excluded_other_or_untagged_record_count": symbol_scope_exclusions},
                data_as_of=snapshot.data_as_of, source=snapshot.source,
                data_quality=snapshot.quality, data_status=snapshot.status,
                limitations=[
                    "単位不適合の項目は評価せず、invalid_metric_unitsに記録します。",
                    "単位未設定の値は既定単位を前提とするため、入力元で単位を確認してください。",
                ],
            )
        metrics["method_confidence"] = round(min(.8, .2 + .15 * len(group_scores)), 4)
        metrics["invalid_metric_units"] = invalid_units
        metrics["available_metric_count"] = metric_count
        metrics["available_group_count"] = len(group_scores)
        metrics["metric_coverage"] = round(metric_count / 6, 4)
        metrics["group_scores"] = {key: round(value, 4) for key, value in group_scores.items()}
        metrics["missing_metrics"] = [
            key for key in (
                "revenue_growth", "earnings_growth", "roe", "pe", "pb", "debt_to_equity"
            ) if key not in metrics
        ]
        score = float(np.mean(list(group_scores.values())))
        return AnalysisResult(department=self.name, symbol=request.symbol,
            signal=Signal.bullish if score >= .2 else Signal.bearish if score <= -.2 else Signal.neutral,
            score=round(score, 4), confidence=round(min(.8, .2 + .15 * len(group_scores)), 4),
            summary=f"{metric_count}項目・{len(group_scores)}分類の財務・バリュエーション指標を評価しました。",
            evidence=evidence, metrics=metrics,
            risks=["業種差・会計基準・一時損益を補正していない初期スコアです。"],
            data_as_of=snapshot.data_as_of, source=snapshot.source,
            data_quality=snapshot.quality, data_status=snapshot.status,
            limitations=[
                "revenue_growth / earnings_growth / roe / debt_to_equity は小数比率（例: 0.12 = 12%）を前提とします。12 のようなパーセントポイント入力は 0.12 に変換してください。列単位を指定する場合は ratio / decimal_ratio / fraction / decimal を使用し、percent等の別単位は評価対象外にします。",
                "pe / pb は倍率（multiple / x / times）を前提とします。単位が明示され、倍率以外の場合は評価対象外にします。",
                "accounting_scope / consolidation / statement_scope / financial_scope があれば分析結果に記録します。未設定の場合は連結/単体不明として表示し、比較時に定義を確認してください。",
                "pe / pb は倍率、debt_to_equity は負債÷自己資本の比率（例: 0.8）を前提とします。負のD/Eは自己資本が負である可能性を示すため、初期スコアでは強いリスク値（-1）として扱います。列ごとの単位・会計期間・連結/単体の定義を揃えてください。",
                "snapshot.unit はデータセット全体の単位であり、列ごとの単位を検証しません。単位不明の値はスコアを比較可能なものとして扱わないでください。",
            ],
            methodology="成長性・収益性・PER/PBR・財務レバレッジのルールベース評価（単位前提はlimitations参照）")
