"""資金フローの観測値を整理する。異質な指標を恣意的に合成した売買スコアは作らない。"""
import math
from datetime import date, datetime

from investment_system.common.schemas import AnalysisRequest, AnalysisResult, Signal
from investment_system.common.data_reliability import input_data_reliability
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

        records = [row for row in snapshot.records if isinstance(row, dict)]
        original_record_count = len(records)
        symbol_keys = ("symbol", "ticker", "instrument", "instrument_id", "code")
        tagged_records = [
            row for row in records
            if any(row.get(key) is not None and str(row.get(key)).strip() for key in symbol_keys)
        ]
        symbol_filter_applied = bool(tagged_records)
        if not symbol_filter_applied and snapshot.symbol and snapshot.symbol != request.symbol:
            return AnalysisResult(
                department=self.name, symbol=request.symbol, signal=Signal.unavailable,
                score=0, confidence=0,
                summary="資金フロースナップショットの対象銘柄が分析対象と異なり、レコードにも銘柄識別子がありません。",
                risks=[f"スナップショット対象={snapshot.symbol}、分析対象={request.symbol}。別銘柄の値を代用していません。"],
                metrics={**input_data_reliability(snapshot), "symbol_filter_applied": False, "symbol_scope_rejected": True},
                data_as_of=snapshot.data_as_of, source=snapshot.source,
                data_quality=snapshot.quality, data_status=snapshot.status,
                limitations=["共通フロースナップショットでは各レコードにsymbol/ticker等を付与してください。"],
            )
        if symbol_filter_applied:
            records = [
                row for row in tagged_records
                if all(str(row.get(key)).strip() == request.symbol
                       for key in symbol_keys
                       if row.get(key) is not None and str(row.get(key)).strip())
            ]
            if not records:
                return AnalysisResult(
                    department=self.name, symbol=request.symbol, signal=Signal.unavailable,
                    score=0, confidence=0,
                    summary="資金フローデータに分析対象銘柄のレコードがありません。",
                    risks=[f"銘柄コードが {request.symbol} と一致するフローデータがないため、他銘柄の値を代用していません。"],
                    metrics={**input_data_reliability(snapshot), "symbol_filter_applied": True, "available_symbol_count": len(tagged_records)},
                    data_as_of=snapshot.data_as_of, source=snapshot.source,
                    data_quality=snapshot.quality, data_status=snapshot.status,
                    limitations=["銘柄コードの自動変換は行いません。取込前に市場接尾辞を含めて統一してください。"],
                )

        def observation_date(row):
            raw = row.get("date") or row.get("as_of") or row.get("observed_at")
            if raw is None or not str(raw).strip():
                return None
            raw = str(raw).strip()
            try:
                parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
                return parsed.date().isoformat()
            except ValueError:
                try:
                    return date.fromisoformat(raw).isoformat()
                except ValueError:
                    return "INVALID:" + raw

        dated_rows = [(observation_date(row), row) for row in records]
        dated = [(day, row) for day, row in dated_rows if day is not None]
        undated_count = sum(day is None for day, _ in dated_rows)
        if dated and undated_count:
            return AnalysisResult(
                department=self.name, symbol=request.symbol, signal=Signal.unavailable,
                score=0, confidence=0,
                summary="日付付きと日付なしのフローレコードが混在し、新旧を安全に判定できません。",
                risks=["全てのフローレコードにdate / as_of / observed_atを付与してください。"],
                metrics={**input_data_reliability(snapshot), "dated_record_count": len(dated), "undated_record_count": undated_count,
                         "symbol_filter_applied": symbol_filter_applied},
                data_as_of=snapshot.data_as_of, source=snapshot.source,
                data_quality=snapshot.quality, data_status=snapshot.status,
                limitations=["日付なしのレコードを最新データと仮定していません。"],
            )
        invalid_dates = sorted({day for day, _ in dated if day.startswith("INVALID:")})
        if invalid_dates:
            return AnalysisResult(
                department=self.name, symbol=request.symbol, signal=Signal.unavailable,
                score=0, confidence=0,
                summary="フローデータの日付形式を解釈できないため、新旧を安全に判定できません。",
                risks=["date / as_of / observed_at は YYYY-MM-DD またはISO日時形式で登録してください。"],
                metrics={**input_data_reliability(snapshot), "invalid_observation_dates": invalid_dates},
                data_as_of=snapshot.data_as_of, source=snapshot.source,
                data_quality=snapshot.quality, data_status=snapshot.status,
            )
        if dated:
            latest_date = max(day for day, _ in dated)
            latest_rows = [row for day, row in dated if day == latest_date]
            if len(latest_rows) > 1:
                # JPX等の市場全体データに限り、参加者別純売買を個別に保持する。
                # 銘柄別スナップショットの同日複数行は、従来どおり曖昧として停止する。
                participants = [
                    str(row.get("participant") or row.get("investor_type") or "").strip()
                    for row in latest_rows
                ]
                participant_values = {}
                participant_buy_values = {}
                participant_sell_values = {}
                valid_participant_rows = snapshot.symbol is None and not symbol_filter_applied
                gross_values_complete = True
                for participant, row in zip(participants, latest_rows):
                    segment = str(row.get("market_segment") or "").strip()
                    participant_key = f"{segment}::{participant}" if segment else participant
                    try:
                        value = float(row.get("net_flow"))
                    except (TypeError, ValueError):
                        valid_participant_rows = False
                        break
                    if not participant or participant_key in participant_values or not math.isfinite(value):
                        valid_participant_rows = False
                        break
                    participant_values[participant_key] = value
                    buy_raw, sell_raw = row.get("buy_value"), row.get("sell_value")
                    if buy_raw is None and sell_raw is None:
                        gross_values_complete = False
                        continue
                    try:
                        buy_value, sell_value = float(buy_raw), float(sell_raw)
                    except (TypeError, ValueError):
                        valid_participant_rows = False
                        break
                    if (not math.isfinite(buy_value) or not math.isfinite(sell_value)
                            or buy_value < 0 or sell_value < 0
                            or not math.isclose(value, buy_value - sell_value, rel_tol=0.0, abs_tol=0.01)):
                        valid_participant_rows = False
                        break
                    participant_buy_values[participant_key] = buy_value
                    participant_sell_values[participant_key] = sell_value
                if valid_participant_rows:
                    record = {"participant_net_flows": participant_values}
                    if gross_values_complete and len(participant_buy_values) == len(latest_rows):
                        record["participant_buy_values"] = participant_buy_values
                        record["participant_sell_values"] = participant_sell_values
                    observation_date = latest_date
                else:
                    return AnalysisResult(
                        department=self.name, symbol=request.symbol, signal=Signal.unavailable,
                        score=0, confidence=0,
                        summary="最新観測日に複数の資金フローレコードがあります。市場全体の参加者別データとして一意に識別できないため、合算しません。",
                        evidence=[f"最新観測日={latest_date}", f"同日レコード数={len(latest_rows)}"],
                        risks=["同日複数レコードは参加者名と純売買額を確認し、異なる商品・市場・単位を混在させないでください。"],
                        metrics={**input_data_reliability(snapshot), "method_confidence": 0.0},
                        data_as_of=snapshot.data_as_of, source=snapshot.source,
                        data_quality=snapshot.quality, data_status=snapshot.status,
                        limitations=["参加者別データは銘柄識別子のない市場全体スナップショットで、participant または investor_type と net_flow を持つ一意な行に正規化してください。"],
                    )
            else:
                observation_date, record = latest_date, latest_rows[0]
        elif records:
            observation_date, record = None, records[-1]
        else:
            observation_date, record = None, {}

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

        participant_net_flows = record.get("participant_net_flows")
        if isinstance(participant_net_flows, dict) and participant_net_flows:
            metrics["participant_net_flows"] = participant_net_flows
            metrics["participant_count"] = len(participant_net_flows)
            evidence.extend(
                f"参加者別純売買（{participant}）={value:.4g}"
                for participant, value in sorted(participant_net_flows.items())
            )
            participant_buy_values = record.get("participant_buy_values")
            participant_sell_values = record.get("participant_sell_values")
            if isinstance(participant_buy_values, dict) and isinstance(participant_sell_values, dict):
                metrics["participant_buy_values"] = participant_buy_values
                metrics["participant_sell_values"] = participant_sell_values
                metrics["gross_buy_value_total"] = sum(participant_buy_values.values())
                metrics["gross_sell_value_total"] = sum(participant_sell_values.values())
                evidence.append(
                    f"参加者別買付総額={metrics['gross_buy_value_total']:.4g}"
                )
                evidence.append(
                    f"参加者別売却総額={metrics['gross_sell_value_total']:.4g}"
                )

        if not metrics:
            return AnalysisResult(
                department=self.name, symbol=request.symbol, signal=Signal.unavailable,
                score=0, confidence=0, summary="最新レコードに評価可能な資金フロー項目がありません。",
                risks=["対応項目: net_flow, flow_pct, positioning_change, institutional_net, etf_flow"],
                metrics={**input_data_reliability(snapshot), "method_confidence": 0.0},
                data_as_of=snapshot.data_as_of, source=snapshot.source,
                data_quality=snapshot.quality, data_status=snapshot.status,
            )

        metrics.update(input_data_reliability(snapshot))
        metrics["method_confidence"] = 0.25
        metrics.update({
            "observation_date": observation_date,
            "symbol_filter_applied": symbol_filter_applied,
            "scope": "security" if symbol_filter_applied or snapshot.symbol == request.symbol else "market_wide_or_unspecified",
            "excluded_untagged_or_other_symbol_records": (
                original_record_count - len(records) if symbol_filter_applied else 0
            ),
        })
        market_scope_note = (
            ["銘柄識別子のない共通フローデータです。市場全体の参考情報として扱い、分析対象銘柄の売買主体別フローとは解釈しません。"]
            if not symbol_filter_applied and snapshot.symbol is None else []
        )
        return AnalysisResult(
            department=self.name, symbol=request.symbol, signal=Signal.neutral,
            score=0.0, confidence=0.25,
            summary=f"{len(metrics) - 3}項目の資金フロー観測値を整理しました。異なる指標を合成した方向判定は行っていません。",
            evidence=evidence, metrics=metrics,
            risks=["資金フローの符号・単位・対象期間・参加者定義はデータ提供元の定義に依存します。"] + market_scope_note,
            data_as_of=snapshot.data_as_of, source=snapshot.source,
            data_quality=snapshot.quality, data_status=snapshot.status,
            limitations=market_scope_note + [
                "金額系（net_flow / institutional_net / etf_flow）は通貨・倍率を揃えて解釈してください。",
                "flow_pct はパーセントポイント（例: 1.2 = 1.2%）を前提とします。",
                "positioning_change は提供元が定義する数量単位です。取引所・参加者・契約の異なる値を直接比較しないでください。",
                "銘柄コード付きレコードがある場合は分析対象と完全一致する行だけを使用します。銘柄コードの自動変換は行いません。",
                "項目間の単位・意味・対象期間が異なるため、単純平均による総合スコアや強弱判定は行いません。",
                "日付付きと日付なしの混在、解釈不能な日付は分析を停止します。全件日付なしの場合のみ入力順の末尾を使用します。",
            ],
            methodology="対象銘柄の最新観測レコードの項目別抽出。指標間の合成・売買方向の推定は行わない。",
        )
