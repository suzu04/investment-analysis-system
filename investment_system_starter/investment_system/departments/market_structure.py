"""先物・オプション・ポジショニングを入力データの範囲内で整理する部門。"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime
import json
from typing import Any
import math

from investment_system.common.schemas import AnalysisRequest, AnalysisResult, Signal
from investment_system.common.data_reliability import input_data_reliability_for_snapshots
from investment_system.departments.base import AnalysisDepartment


def _num(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _expiry_key(value: Any) -> str:
    return str(value or "")


def _observation_date(row: dict) -> str | None:
    value = row.get("date") or row.get("as_of") or row.get("observed_at") or row.get("report_date")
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


def _scoped_records(
    records: list[dict], symbol: str, snapshot_symbol: str | None = None
) -> tuple[list[dict], int]:
    """レコード内識別子とスナップショット対象の双方を照合する。"""
    keys = ("underlying_symbol", "underlying", "root_symbol", "ticker", "symbol")
    valid = [row for row in records if isinstance(row, dict)]
    tagged = [row for row in valid if any(str(row.get(key) or "").strip() for key in keys)]
    if not tagged:
        if snapshot_symbol and snapshot_symbol != symbol:
            return [], len(valid)
        return valid, 0
    selected = [
        row for row in tagged
        if all(str(row.get(key)).strip() == symbol
               for key in keys if row.get(key) is not None and str(row.get(key)).strip())
    ]
    return selected, len(valid) - len(selected)


def _latest_unique_rows(records: list[dict]) -> list[dict]:
    """最新観測日の行だけを返し、日付混在・同日競合は除外する。"""
    if not records:
        return []
    dated = [(_observation_date(row), row) for row in records]
    if all(day is None for day, _ in dated):
        return records
    if any(day is None or day.startswith("INVALID:") for day, _ in dated):
        return []
    latest = max(day for day, _ in dated)
    rows = [row for day, row in dated if day == latest]
    # 同日の複数行はオプションのstrikeや先物の限月など正当な複数観測を許容する。
    return rows


class MarketStructureAnalysis(AnalysisDepartment):
    """デリバティブ市場の観測値を集計。方向性シグナルや未観測値の推定はしない。"""

    name = "market_structure"

    def analyze(self, request: AnalysisRequest) -> AnalysisResult:
        datasets = request.datasets
        used = {key: snap for key, snap in datasets.items()
                if key in {"derivatives", "options_surface", "futures", "positioning", "flows"}}
        if not used or not any(s.records for s in used.values()):
            return AnalysisResult(
                department=self.name, symbol=request.symbol,
                signal=Signal.unavailable, score=0.0, confidence=0.0,
                summary="先物・オプション・ポジショニングの分析可能なデータがありません。",
                risks=["市場構造データ未登録"],
                limitations=[
                    "取引所・契約データまたは出典を確認した手動データを登録してください。",
                    "先物ベーシスは futures の価格と market の最新closeを直接比較します。同一原資産・通貨・価格倍率・観測時点であることを入力側で確認してください。",
                    "限月間の価格差をロール調整せず集計するため、複数限月の建玉・出来高合計は単一契約の連続系列を意味しません。",
                ],
                methodology="入力された市場構造データの記述統計。欠損値は推定しない。",
            )

        metrics: dict[str, Any] = {}
        evidence: list[str] = []
        risks: list[str] = []
        limitations: list[str] = []
        scope_exclusions = {}
        spot = None
        spot_as_of = None
        market = datasets.get("market")
        if market and market.records:
            market_rows, excluded = _scoped_records(market.records, request.symbol, market.symbol)
            scope_exclusions["market"] = excluded
            market_rows = [r for r in market_rows if _num(r.get("close")) is not None]
            dated_market = [( _observation_date(r), r) for r in market_rows]
            if dated_market and all(day and not day.startswith("INVALID:") for day, _ in dated_market):
                latest_date = max(day for day, _ in dated_market)
                latest_rows = [r for day, r in dated_market if day == latest_date]
                closes = {_num(r.get("close")) for r in latest_rows}
                if len(closes) == 1:
                    spot = next(iter(closes))
                    spot_as_of = latest_date
                else:
                    risks.append("現物データの最新観測日に異なる終値が複数あるためベーシスを算出しません。")
            elif market_rows and not any(day for day, _ in dated_market):
                if len({_num(r.get("close")) for r in market_rows}) == 1:
                    spot = _num(market_rows[-1].get("close"))

        # Futures: retain expiry granularity; basis only when a comparable spot is supplied.
        futures = datasets.get("futures")
        if futures and futures.records:
            rows, excluded = _scoped_records(futures.records, request.symbol, futures.symbol)
            scope_exclusions["futures"] = excluded
            rows = _latest_unique_rows(rows)
            contracts = []
            for row in rows:
                price = _num(row.get("close", row.get("price", row.get("last"))))
                oi = _num(row.get("open_interest"))
                volume = _num(row.get("volume"))
                item = {
                    "contract": row.get("contract", row.get("symbol")),
                    "expiry": row.get("expiry"),
                    "price": price, "open_interest": oi, "volume": volume,
                }
                futures_as_of = _observation_date(row)
                currencies_match = (
                    futures.currency == market.currency
                    if market is not None and futures.currency is not None and market.currency is not None
                    else futures.currency is None and (market is None or market.currency is None)
                )
                units_match = (
                    futures.unit == market.unit
                    if market is not None and futures.unit is not None and market.unit is not None
                    else futures.unit is None and (market is None or market.unit is None)
                )
                if (price is not None and spot is not None and spot > 0
                        and futures_as_of and spot_as_of
                        and futures_as_of == spot_as_of
                        and currencies_match and units_match):
                    item["basis"] = price - spot
                    item["basis_pct"] = price / spot - 1
                contracts.append(item)
            valid_prices = [x for x in contracts if x["price"] is not None]
            metrics["futures_contracts"] = contracts
            if valid_prices:
                metrics["futures_contract_count"] = len(valid_prices)
                if spot is not None and spot > 0 and not (currencies_match and units_match):
                    limitations.append("現物と先物の通貨または価格単位が一致・確認できないためベーシスは未算出です。")
                elif spot is not None and spot > 0:
                    evidence.append("先物ベーシスを入力先物価格とmarket終値の組合せで算出")
                else:
                    limitations.append("現物・指数の同日比較価格がないためベーシスは未算出です。")
            expiries = sorted({_expiry_key(x["expiry"]) for x in contracts if x["expiry"]})
            by_expiry = defaultdict(lambda: {"open_interest": 0.0, "volume": 0.0,
                                             "open_interest_count": 0, "volume_count": 0})
            for item in contracts:
                expiry_key = _expiry_key(item["expiry"]) or "unspecified"
                for field in ("open_interest", "volume"):
                    value = item[field]
                    if value is not None and value >= 0:
                        by_expiry[expiry_key][field] += value
                        by_expiry[expiry_key][field + "_count"] += 1
            if any(v["open_interest_count"] for v in by_expiry.values()):
                metrics["futures_open_interest_by_expiry"] = {
                    expiry: {"total": values["open_interest"],
                             "contract_count": values["open_interest_count"]}
                    for expiry, values in by_expiry.items() if values["open_interest_count"]
                }
            if any(v["volume_count"] for v in by_expiry.values()):
                metrics["futures_volume_by_expiry"] = {
                    expiry: {"total": values["volume"],
                             "contract_count": values["volume_count"]}
                    for expiry, values in by_expiry.items() if values["volume_count"]
                }
            if len(expiries) > 1:
                metrics["futures_expiries"] = expiries
                risks.append("複数限月の建玉・出来高は限月別に分離しました。限月間の単純合算は行いません。")

        # Options: ratios are computed only with both call and put observations.
        options = datasets.get("options_surface")
        if options and options.records:
            rows, excluded = _scoped_records(options.records, request.symbol, options.symbol)
            scope_exclusions["options_surface"] = excluded
            rows = _latest_unique_rows(rows)
            iv_by_expiry = defaultdict(list)
            for row in rows:
                expiry = _expiry_key(row.get("expiry")) or "unspecified"
                iv = _num(row.get("iv"))
                if iv is not None and iv >= 0:
                    iv_by_expiry[expiry].append(iv)
            valid_ivs = [x for values in iv_by_expiry.values() for x in values]
            if valid_ivs:
                metrics["options_iv_by_expiry"] = {
                    expiry: {"min": min(values), "mean": sum(values) / len(values),
                             "max": max(values), "observations": len(values)}
                    for expiry, values in iv_by_expiry.items()
                }
                evidence.append(f"オプションIV観測数={len(valid_ivs)}（満期別）")
            totals = {}
            for expiry in sorted({_expiry_key(r.get("expiry")) or "unspecified" for r in rows}):
                expiry_rows = [r for r in rows
                               if (_expiry_key(r.get("expiry")) or "unspecified") == expiry]
                expiry_totals = {}
                for field in ("open_interest", "volume"):
                    call = put = 0.0
                    has_call = has_put = False
                    for row in expiry_rows:
                        cp = str(row.get("call_put", row.get("type", ""))).lower()
                        value = _num(row.get(field))
                        if value is None or value < 0:
                            continue
                        if cp in {"call", "c"}:
                            call += value
                            has_call = True
                        elif cp in {"put", "p"}:
                            put += value
                            has_put = True
                    if has_call and has_put and call > 0:
                        expiry_totals[field] = {
                            "call": call, "put": put, "put_call_ratio": put / call}
                if expiry_totals:
                    totals[expiry] = expiry_totals
            if totals:
                metrics["options_totals_by_expiry"] = totals
                evidence.append("満期別にコール・プットの建玉/出来高比率を集計")
            # Compare IV skew only for same expiry and comparable absolute delta.
            skew_groups = defaultdict(lambda: {"put": [], "call": []})
            for row in rows:
                expiry = row.get("expiry")
                delta = _num(row.get("delta"))
                iv = _num(row.get("iv"))
                cp = str(row.get("call_put", row.get("type", ""))).lower()
                if expiry and delta is not None and iv is not None:
                    side = "put" if cp in {"put", "p"} else "call" if cp in {"call", "c"} else None
                    if side:
                        skew_groups[str(expiry)][side].append((abs(delta), iv))
            skew = []
            for expiry, sides in skew_groups.items():
                for put_delta, put_iv in sides["put"]:
                    matches = [(abs(call_delta-put_delta), call_iv)
                               for call_delta, call_iv in sides["call"]
                               if abs(call_delta-put_delta) <= 0.05]
                    if matches:
                        call_iv = min(matches, key=lambda x: x[0])[1]
                        skew.append({"expiry": expiry, "abs_delta": put_delta,
                                     "put_iv_minus_call_iv": put_iv-call_iv})
            if skew:
                metrics["options_delta_skew"] = skew
            if not valid_ivs:
                limitations.append("有効なIVがないためIV水準・スキューは未算出です。")

        # Positioning: preserve source participant labels; compare explicit observations.
        positioning = datasets.get("positioning")
        if positioning and positioning.records:
            grouped = defaultdict(list)
            scoped_positioning, excluded = _scoped_records(positioning.records, request.symbol, positioning.symbol)
            scope_exclusions["positioning"] = excluded
            for row in scoped_positioning:
                participant = str(row.get("participant", row.get("category", "unspecified")))
                instrument = str(row.get("instrument", row.get("contract", row.get("symbol", "unspecified"))))
                source = str(row.get("source") or "unspecified")
                currency = str(row.get("currency") or positioning.currency or "unspecified").upper()
                unit = str(row.get("unit") or positioning.unit or "unspecified").lower()
                group_key = (participant, instrument, source, currency, unit)
                net = _num(row.get("net_position"))
                if net is None:
                    long_pos, short_pos = _num(row.get("long")), _num(row.get("short"))
                    if long_pos is not None and short_pos is not None:
                        net = long_pos - short_pos
                if net is not None:
                    grouped[group_key].append({
                        "date": _observation_date(row),
                        "net_position": net,
                        "change_net": _num(row.get("change_net")),
                        "source": row.get("source"),
                    })
            summary = {}
            for (participant, instrument, source, currency, unit), observations in grouped.items():
                dated = [x for x in observations if x["date"]]
                if dated and len(dated) != len(observations):
                    limitations.append("ポジショニングの日時付き・日時なしレコードが混在する区分は除外しました。")
                    continue
                if any(x["date"].startswith("INVALID:") for x in dated):
                    limitations.append("不正な観測日を含むポジショニング区分を除外しました。")
                    continue
                if dated:
                    latest_date = max(x["date"] for x in dated)
                    latest_rows = [x for x in dated if x["date"] == latest_date]
                    distinct_latest = {json.dumps(x, sort_keys=True, ensure_ascii=False, default=str)
                                       for x in latest_rows}
                    if len(distinct_latest) > 1:
                        limitations.append("同一観測日に競合するポジショニング値がある区分は除外しました。")
                        continue
                    latest = latest_rows[0]
                    prior_dates = sorted({x["date"] for x in dated if x["date"] < latest_date})
                    prior_rows = [x for x in dated if x["date"] == prior_dates[-1]] if prior_dates else []
                    prior = prior_rows[0] if prior_rows else None
                else:
                    latest = observations[-1]
                    prior = observations[-2] if len(observations) >= 2 else None
                change = latest["change_net"]
                if change is None and prior is not None:
                    change = latest["net_position"] - prior["net_position"]
                label_parts = [participant, instrument, source]
                if currency != "UNSPECIFIED" or unit != "unspecified":
                    label_parts.extend((currency, unit))
                label = " | ".join(label_parts)
                summary[label] = {
                    "participant": participant, "instrument": instrument, "source": source,
                    "currency": currency, "unit": unit,
                    "latest_net_position": latest["net_position"],
                    "change_net": change,
                    "observation_count": len(observations),
                    "as_of": latest["date"] or None,
                }
            if summary:
                metrics["positioning_by_participant"] = summary
                evidence.append(f"ポジショニング集計対象={len(summary)}区分")
            else:
                limitations.append("参加者別のnet_positionまたはlong/shortが不足しています。")

        # JPX investor-type flows are market-wide context, not security-specific positioning.
        # Keep this as a separate evidence block and never use it to calculate a stock signal.
        flow_snapshot = datasets.get("flows")
        if flow_snapshot and flow_snapshot.records:
            flow_rows = [row for row in flow_snapshot.records if isinstance(row, dict)]
            flow_dates = [(_observation_date(row), row) for row in flow_rows]
            if any(day is None or day.startswith("INVALID:") for day, _ in flow_dates):
                limitations.append("JPX投資部門別フローに日付欠損・不正値があるため市場構造側への連携を除外しました。")
            else:
                latest_flow_date = max(day for day, _ in flow_dates)
                latest_flow_rows = [row for day, row in flow_dates if day == latest_flow_date]
                participants = {}
                duplicate_or_invalid = False
                for row in latest_flow_rows:
                    participant = str(row.get("participant") or row.get("investor_type") or "").strip()
                    net = _num(row.get("net_flow"))
                    if not participant or participant in participants or net is None:
                        duplicate_or_invalid = True
                        break
                    participants[participant] = {"net_flow": net}
                    buy, sell = _num(row.get("buy_value")), _num(row.get("sell_value"))
                    if buy is not None and sell is not None and buy >= 0 and sell >= 0:
                        if not math.isclose(net, buy - sell, rel_tol=0.0, abs_tol=0.01):
                            duplicate_or_invalid = True
                            break
                        participants[participant]["buy_value"] = buy
                        participants[participant]["sell_value"] = sell
                if duplicate_or_invalid:
                    limitations.append("JPX投資部門別フローの参加者重複または売買金額不整合により市場構造側への連携を除外しました。")
                elif participants and flow_snapshot.symbol is None:
                    metrics["jpx_investor_flows"] = {
                        "scope": "market_wide",
                        "observation_date": latest_flow_date,
                        "market_segment": next((row.get("market_segment") for row in latest_flow_rows
                                                if row.get("market_segment")), None),
                        "unit": flow_snapshot.unit or "unspecified",
                        "currency": flow_snapshot.currency or "unspecified",
                        "participants": participants,
                    }
                    evidence.append(
                        f"JPX市場全体・投資部門別フローを参照（{latest_flow_date}、{len(participants)}部門）"
                    )
                    limitations.append(
                        "JPX投資部門別売買は市場全体の集計であり、分析対象銘柄の需給・個別銘柄の機関投資家売買を示しません。"
                    )
                elif participants:
                    limitations.append("銘柄指定スナップショットのJPXフローは市場全体データとして扱えないため除外しました。")

        # Explicit aggregate derivatives metrics may be passed through, never inferred.
        derivatives = datasets.get("derivatives")
        if derivatives and derivatives.records:
            direct_fields = (
                "vix", "implied_volatility", "put_call_ratio", "dealer_gamma",
                "gamma_exposure", "volatility_index", "term_structure_slope",
            )
            explicit = {}
            scoped_derivatives, excluded = _scoped_records(derivatives.records, request.symbol, derivatives.symbol)
            scope_exclusions["derivatives"] = excluded
            dated_derivatives = [( _observation_date(row), row) for row in scoped_derivatives]
            if dated_derivatives and all(day and not day.startswith("INVALID:") for day, _ in dated_derivatives):
                latest_date = max(day for day, _ in dated_derivatives)
                scoped_derivatives = [row for day, row in dated_derivatives if day == latest_date]
            elif any(day for day, _ in dated_derivatives):
                scoped_derivatives = []
                limitations.append("derivativesの観測日が欠損・不正なレコードと混在するため、集計値を除外しました。")
            for row in scoped_derivatives:
                for field in direct_fields:
                    value = _num(row.get(field))
                    if value is not None:
                        explicit.setdefault(field, set()).add(value)
            explicit = {field: next(iter(values)) for field, values in explicit.items()
                        if len(values) == 1}
            if explicit:
                metrics["reported_derivatives_metrics"] = explicit
                evidence.append("derivativesの集計指標は提供元の値をそのまま記録")

        if scope_exclusions:
            metrics["symbol_scope_exclusions"] = scope_exclusions
            if any(scope_exclusions.values()):
                risks.append("共通スナップショットから対象銘柄以外の市場構造レコードを除外しました。")
        reliability_inputs = dict(used)
        if market is not None and market.records:
            reliability_inputs["market"] = market
        source_snapshots = list(used.values())
        statuses = {getattr(s.status, "value", str(s.status)) for s in source_snapshots}
        missing = sorted({"derivatives", "options_surface", "futures", "positioning"} - set(used))
        empty = sorted(k for k, s in used.items() if not s.records)
        if missing:
            risks.append("未登録データ種別: " + ", ".join(missing))
        if empty:
            risks.append("レコードが空のデータ種別: " + ", ".join(empty))
        if any(x in statuses for x in {"partial", "stale", "unavailable"}):
            risks.append("入力データにpartial/stale/unavailableが含まれます。")
        if not metrics:
            return AnalysisResult(
                department=self.name, symbol=request.symbol,
                signal=Signal.unavailable, score=0.0, confidence=0.0,
                summary="登録データはありますが、利用可能な市場構造指標を算出できませんでした。",
                risks=risks or ["分析可能な数値項目がありません"],
                metrics=input_data_reliability_for_snapshots(reliability_inputs),
                data_as_of=max((s.data_as_of for s in source_snapshots if s.data_as_of), default=None),
                source=", ".join(sorted({s.source for s in source_snapshots})),
                data_quality=source_snapshots[0].quality,
                data_status=source_snapshots[0].status,
                limitations=limitations + ["各レコードの項目名・単位・基準日を確認してください。"],
                methodology="入力された市場構造データの記述統計。欠損値は推定しない。",
            )

        limitations.extend([
            "本部門は市場構造の観測値を整理するもので、方向性の売買シグナルを生成しません。",
            "ディーラーガンマ、顧客属性、機関投資家の意図は、明示的な提供元データがない限り推定しません。",
            "オプションIVの単位（例: 0.25または25）と年率化方式は提供元定義を維持してください。",
            "先物ベーシスは先物と現物の観測日・通貨・データセット単位が一致する場合のみ算出します。契約倍率・原資産の一致も入力側で確認してください。",
            "ポジショニングの前期比は参加者・商品・出典・通貨・数量単位ごとに分離します。",
        ])
        primary = next(iter(used.values()))
        method_confidence = min(0.8, 0.3 + 0.1 * len(metrics))
        metrics.update(input_data_reliability_for_snapshots(reliability_inputs))
        metrics["method_confidence"] = round(method_confidence, 4)
        as_of_values = [s.data_as_of for s in source_snapshots if s.data_as_of]
        return AnalysisResult(
            department=self.name, symbol=request.symbol,
            signal=Signal.neutral, score=0.0, confidence=method_confidence,
            summary=f"{len(metrics)}種類の市場構造指標を入力データから整理しました。方向性判断は行っていません。",
            evidence=evidence, risks=risks, metrics=metrics,
            data_as_of=max(as_of_values, default=None),
            source=", ".join(sorted({s.source for s in source_snapshots})),
            data_quality=primary.quality, data_status=primary.status,
            limitations=limitations,
            methodology="先物限月・ベーシス、オプションIV/put-call比率/同限月デルタ近似スキュー、参加者別ネットポジション、提供元集計値を入力値から集計。JPX投資部門別フローは市場全体の参考情報として分離して保持。",
        )
