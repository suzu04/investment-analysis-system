"""ユーザー指定条件から売買シナリオと数量目安を計算する。発注は行わない。"""
from __future__ import annotations

from typing import Any
import math


from investment_system.common.schemas import (
    AnalysisRequest, AnalysisResult, Signal,
)
from investment_system.common.data_reliability import input_data_reliability_for_snapshots
from investment_system.departments.base import AnalysisDepartment


def _num(value: Any) -> float | None:
    # boolはPython上intの派生型なので、数値として誤受理しない。
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _observation_date(row: dict[str, Any]) -> str | None:
    for key in ("date", "as_of", "updated_at", "created_at"):
        value = row.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return None


def _unique_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """入力順に依存しないよう、内容が完全一致する重複だけを除く。"""
    unique = {}
    for row in rows:
        key = repr(sorted((str(k), repr(v)) for k, v in row.items()))
        unique[key] = row
    return list(unique.values())


class TradePlanningAnalysis(AnalysisDepartment):
    """指定されたentry/stop/targetと資金制約からシナリオを数値化する。"""

    name = "trade_planning"

    def analyze(self, request: AnalysisRequest) -> AnalysisResult:
        snapshot = request.datasets.get("trade_planning_input")
        if snapshot is None or not snapshot.records:
            return self._unavailable(
                request.symbol,
                "売買シナリオの入力がありません。",
                ["trade_planning_input未登録"],
                ["entry_price、stop_price、target_price、capital等を登録してください。"],
            )

        candidates = [
            row for row in snapshot.records
            if isinstance(row, dict)
            and (not row.get("symbol") or str(row.get("symbol")).strip() == request.symbol)
        ]
        if not candidates:
            return self._unavailable(
                request.symbol,
                "対象銘柄に一致する売買シナリオがありません。",
                ["対象銘柄のシナリオ未登録"],
                ["保有明細のsymbolと分析対象を一致させてください。"],
                snapshot,
            )
        dated_candidates = [( _observation_date(item), item) for item in candidates]
        dated = [(date, item) for date, item in dated_candidates if date]
        if dated:
            latest_date = max(date for date, _ in dated)
            latest_rows = _unique_rows([item for date, item in dated if date == latest_date])
        else:
            latest_date = None
            latest_rows = _unique_rows(candidates)
        if len(latest_rows) != 1:
            reason = (
                f"最新シナリオ日付 {latest_date} に異なる複数レコードがあります。"
                if latest_date else "シナリオに日付がなく、複数レコードの新旧を判定できません。"
            )
            return self._unavailable(
                request.symbol,
                "対象シナリオを一意に選択できないため計算を中止しました。",
                [reason, "入力順による自動選択は行いません。"],
                ["date / as_of / updated_at / created_at を付与し、対象シナリオを明確にしてください。"],
                snapshot,
            )
        row = latest_rows[0]
        side = str(row.get("side", "long")).strip().lower()
        entry = _num(row.get("entry_price"))
        stop = _num(row.get("stop_price"))
        target = _num(row.get("target_price"))
        capital = _num(row.get("capital"))
        risk_pct = _num(row.get("risk_budget_pct"))
        allocation_pct = _num(row.get("max_allocation_pct"))
        lot_size = _num(row.get("lot_size", 1))
        fee_rate = _num(row.get("fee_rate", 0.0))
        slippage_rate = _num(row.get("slippage_rate", 0.0))

        missing = [
            key for key, value in (
                ("entry_price", entry), ("stop_price", stop),
                ("target_price", target), ("capital", capital),
                ("risk_budget_pct", risk_pct),
                ("max_allocation_pct", allocation_pct),
                ("lot_size", lot_size), ("fee_rate", fee_rate),
                ("slippage_rate", slippage_rate),
            ) if value is None
        ]
        if missing:
            return self._unavailable(
                request.symbol,
                "シナリオ計算に必要な入力項目が不足しています。",
                ["入力不足: " + ", ".join(missing)],
                ["不足項目を補ってから再実行してください。"],
                snapshot,
            )

        assert entry is not None and stop is not None and target is not None
        assert capital is not None and risk_pct is not None and allocation_pct is not None
        assert lot_size is not None and fee_rate is not None and slippage_rate is not None

        errors = []
        if side not in {"long", "short"}:
            errors.append("sideはlongまたはshortを指定してください。")
        if min(entry, stop, target, capital, lot_size) <= 0:
            errors.append("価格・資金・lot_sizeは正数で指定してください。")
        if not 0 < risk_pct <= 1:
            errors.append("risk_budget_pctは0より大きく1以下（例: 0.01=1%）です。")
        if not 0 < allocation_pct <= 1:
            errors.append("max_allocation_pctは0より大きく1以下（例: 0.2=20%）です。")
        if fee_rate < 0 or slippage_rate < 0 or fee_rate + slippage_rate >= 0.5:
            errors.append("fee_rate・slippage_rateは0以上、合計0.5未満で指定してください。")
        if lot_size < 1 or not lot_size.is_integer():
            errors.append("lot_sizeは1以上の整数で指定してください。")
        if side == "long" and not (stop < entry < target):
            errors.append("longでは stop_price < entry_price < target_price が必要です。")
        if side == "short" and not (target < entry < stop):
            errors.append("shortでは target_price < entry_price < stop_price が必要です。")
        if errors:
            return self._unavailable(
                request.symbol, "入力条件に矛盾があるため計算を中止しました。",
                errors, ["価格水準や資金制約を確認してください。"], snapshot,
            )

        stop_distance = abs(entry - stop)
        target_distance = abs(target - entry)
        round_trip_rate = 2.0 * (fee_rate + slippage_rate)
        estimated_loss_per_unit = stop_distance + (entry + stop) * (fee_rate + slippage_rate)
        estimated_gain_per_unit = target_distance - (entry + target) * (fee_rate + slippage_rate)
        if estimated_loss_per_unit <= 0:
            return self._unavailable(
                request.symbol, "コスト込みの損失幅を算出できません。",
                ["stop幅またはコスト設定を確認してください。"],
                ["手数料・スリッページは往復分を概算しています。"], snapshot,
            )

        risk_budget = capital * risk_pct
        allocation_limit = capital * allocation_pct
        raw_risk_units = risk_budget / estimated_loss_per_unit
        raw_allocation_units = allocation_limit / entry
        raw_units = min(raw_risk_units, raw_allocation_units)
        if not all(math.isfinite(value) for value in (
            estimated_loss_per_unit, estimated_gain_per_unit, risk_budget,
            allocation_limit, raw_risk_units, raw_allocation_units, raw_units,
        )):
            return self._unavailable(
                request.symbol, "入力値から計算した中間値が数値範囲を超えました。",
                ["資金・価格・コストの組み合わせが大きすぎるため数量計算を中止しました。"],
                ["入力値の単位と桁数を確認してください。"], snapshot,
            )
        quantity = math.floor(raw_units / lot_size) * int(lot_size)
        notional = quantity * entry
        estimated_stop_loss = quantity * estimated_loss_per_unit
        estimated_target_profit = quantity * estimated_gain_per_unit
        gross_rr = target_distance / stop_distance
        net_rr = estimated_gain_per_unit / estimated_loss_per_unit if estimated_gain_per_unit > 0 else None
        if not all(math.isfinite(value) for value in (
            notional, estimated_stop_loss, estimated_target_profit, gross_rr,
        )) or (net_rr is not None and not math.isfinite(net_rr)):
            return self._unavailable(
                request.symbol, "数量・損益の計算結果が数値範囲を超えました。",
                ["計算結果が有限な数値にならないため、シナリオを出力しません。"],
                ["入力値の単位と桁数を確認してください。"], snapshot,
            )

        market_snapshot = request.datasets.get("market")
        latest_market_price = None
        market_observations = 0
        market_observation_date = None
        market_data_ambiguous = False
        if market_snapshot and market_snapshot.records:
            market_rows = [item for item in market_snapshot.records if isinstance(item, dict)]
            matching_rows = [
                item for item in market_rows
                if not item.get("symbol") or str(item.get("symbol")).strip() == request.symbol
            ]
            dated_market = [( _observation_date(item), item) for item in matching_rows]
            dated_market = [(date, item) for date, item in dated_market if date]
            if dated_market:
                market_observation_date = max(date for date, _ in dated_market)
                latest_market_rows = [item for date, item in dated_market if date == market_observation_date]
            else:
                latest_market_rows = matching_rows if len(matching_rows) == 1 else []
            latest_closes = {
                value for item in latest_market_rows
                if (value := _num(item.get("close"))) is not None and value > 0
            }
            market_observations = len(matching_rows)
            if len(latest_closes) == 1:
                latest_market_price = float(next(iter(latest_closes)))
            elif len(latest_closes) > 1:
                market_data_ambiguous = True

        risks = []
        if quantity == 0:
            risks.append("資金・許容損失・売買単位の制約により、算出数量は0です。")
        if estimated_gain_per_unit <= 0:
            risks.append("目標到達時の想定利益はコスト控除後で0以下です。")
        if latest_market_price is None:
            risks.append("最新市場価格との乖離は未確認です。")
        if market_data_ambiguous:
            risks.append("最新市場日付に異なる終値が複数あり、入力順で価格を選択していません。")
        if latest_market_price is not None and abs(latest_market_price / entry - 1) >= 0.03:
            risks.append("入力エントリー価格と最新終値に3%以上の乖離があります。")
        if allocation_pct > risk_pct:
            risks.append("最大投資枠と許容損失枠は別の制約です。数量は両方の小さい方で制限しています。")

        reliability_inputs = {"trade_planning_input": snapshot}
        if market_snapshot is not None:
            reliability_inputs["market"] = market_snapshot
        metrics = {
            **input_data_reliability_for_snapshots(reliability_inputs),
            "method_confidence": 0.65 if latest_market_price is not None else 0.45,
            "side": side,
            "entry_price": entry,
            "stop_price": stop,
            "target_price": target,
            "stop_distance": stop_distance,
            "target_distance": target_distance,
            "gross_reward_risk_ratio": gross_rr,
            "net_reward_risk_ratio": net_rr,
            "capital": capital,
            "risk_budget_pct": risk_pct,
            "risk_budget_amount": risk_budget,
            "max_allocation_pct": allocation_pct,
            "max_allocation_amount": allocation_limit,
            "lot_size": int(lot_size),
            "fee_rate_per_side": fee_rate,
            "slippage_rate_per_side": slippage_rate,
            "estimated_loss_per_unit_including_cost": estimated_loss_per_unit,
            "estimated_gain_per_unit_including_cost": estimated_gain_per_unit,
            "quantity": quantity,
            "notional": notional,
            "estimated_stop_loss": estimated_stop_loss,
            "estimated_target_profit": estimated_target_profit,
            "capital_usage_pct": notional / capital,
            "risk_budget_usage_pct": estimated_stop_loss / risk_budget if risk_budget else None,
            "latest_market_close": latest_market_price,
            "market_observations": market_observations,
            "market_observation_date": market_observation_date,
            "market_price_gap_pct": (entry / latest_market_price - 1) if latest_market_price else None,
            "round_trip_cost_rate_approx": round_trip_rate,
        }
        return AnalysisResult(
            department=self.name,
            symbol=request.symbol,
            signal=Signal.neutral,
            score=0.0,
            confidence=0.65 if latest_market_price is not None else 0.45,
            summary="入力された価格水準・資金制約に基づく売買シナリオを計算しました。方向性の推奨や発注指示ではありません。",
            evidence=[
                f"想定数量: {quantity}（売買単位 {int(lot_size)}）",
                f"ストップ到達時の概算損失: {estimated_stop_loss:,.2f}",
                f"目標到達時の概算損益: {estimated_target_profit:,.2f}",
                f"コスト前リスクリワード: {gross_rr:.2f}",
            ],
            risks=risks,
            metrics=metrics,
            data_as_of=snapshot.data_as_of,
            source=snapshot.source,
            data_quality=snapshot.quality,
            data_status=snapshot.status,
            limitations=[
                "entry_price・stop_price・target_price・資金制約は利用者入力であり、システムが最適水準を推定したものではありません。",
                "手数料・スリッページは片道率を往復に適用した概算です。税金、金利、借株料、ギャップ、約定拒否、流動性インパクトは含みません。",
                "shortは売建可能性、信用規制、証拠金、強制決済条件を確認していません。",
                "数量は許容損失と最大投資枠の単純制約であり、実際の注文可能数量を保証しません。",
                "本分析はシナリオ整理であり、投資助言・注文・自動執行を行いません。",
            ],
            methodology="許容損失額=capital×risk_budget_pct。1単位あたり損失=entry-stop幅+往復コスト概算。数量=min(許容損失額/単位損失, 最大投資額/entry)をlot_size単位で切り下げ。",
        )

    @staticmethod
    def _unavailable(
        symbol: str,
        summary: str,
        risks: list[str],
        limitations: list[str],
        snapshot=None,
    ) -> AnalysisResult:
        return AnalysisResult(
            department="trade_planning",
            symbol=symbol,
            signal=Signal.unavailable,
            score=0.0,
            confidence=0.0,
            summary=summary,
            risks=risks,
            limitations=limitations,
            data_as_of=snapshot.data_as_of if snapshot else None,
            source=snapshot.source if snapshot else "unavailable",
            data_quality=snapshot.quality if snapshot else "unavailable",
            data_status=snapshot.status if snapshot else "unavailable",
            methodology="入力条件検証とコスト控除後の数量・損益シナリオ計算",
        )
