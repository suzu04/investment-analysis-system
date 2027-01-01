"""先物・オプション・ポジショニングを入力データの範囲内で整理する部門。"""
from __future__ import annotations

from collections import defaultdict
from typing import Any
import math

from investment_system.common.schemas import AnalysisRequest, AnalysisResult, Signal
from investment_system.departments.base import AnalysisDepartment


def _num(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _expiry_key(value: Any) -> str:
    return str(value or "")


class MarketStructureAnalysis(AnalysisDepartment):
    """デリバティブ市場の観測値を集計。方向性シグナルや未観測値の推定はしない。"""

    name = "market_structure"

    def analyze(self, request: AnalysisRequest) -> AnalysisResult:
        datasets = request.datasets
        used = {key: snap for key, snap in datasets.items()
                if key in {"derivatives", "options_surface", "futures", "positioning"}}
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
        spot = None
        spot_as_of = None
        market = datasets.get("market")
        if market and market.records:
            market_rows = [r for r in market.records if isinstance(r, dict)
                           and _num(r.get("close")) is not None]
            dated_market = [r for r in market_rows if r.get("date") or r.get("as_of")]
            if dated_market:
                latest_market = max(dated_market,
                    key=lambda r: str(r.get("date") or r.get("as_of")))
                spot = _num(latest_market.get("close"))
                spot_as_of = str(latest_market.get("date") or latest_market.get("as_of"))
            elif market_rows:
                spot = _num(market_rows[-1].get("close"))

        # Futures: retain expiry granularity; basis only when a comparable spot is supplied.
        futures = datasets.get("futures")
        if futures and futures.records:
            rows = [r for r in futures.records if isinstance(r, dict)]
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
                futures_as_of = row.get("date") or row.get("as_of") or row.get("observed_at")
                if (price is not None and spot is not None and spot > 0
                        and futures_as_of and spot_as_of
                        and str(futures_as_of)[:10] == spot_as_of[:10]):
                    item["basis"] = price - spot
                    item["basis_pct"] = price / spot - 1
                contracts.append(item)
            valid_prices = [x for x in contracts if x["price"] is not None]
            metrics["futures_contracts"] = contracts
            if valid_prices:
                metrics["futures_contract_count"] = len(valid_prices)
                if spot is not None and spot > 0:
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
            rows = [r for r in options.records if isinstance(r, dict)]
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
            for row in positioning.records:
                if not isinstance(row, dict):
                    continue
                participant = str(row.get("participant", row.get("category", "unspecified")))
                instrument = str(row.get("instrument", row.get("contract", row.get("symbol", "unspecified"))))
                source = str(row.get("source") or "unspecified")
                group_key = (participant, instrument, source)
                net = _num(row.get("net_position"))
                if net is None:
                    long_pos, short_pos = _num(row.get("long")), _num(row.get("short"))
                    if long_pos is not None and short_pos is not None:
                        net = long_pos - short_pos
                if net is not None:
                    grouped[group_key].append({
                        "date": str(row.get("date", row.get("report_date", ""))),
                        "net_position": net,
                        "change_net": _num(row.get("change_net")),
                        "source": row.get("source"),
                    })
            summary = {}
            for (participant, instrument, source), observations in grouped.items():
                dated = [x for x in observations if x["date"]]
                if dated:
                    latest_date = max(x["date"] for x in dated)
                    latest_rows = [x for x in dated if x["date"] == latest_date]
                    latest = latest_rows[-1]
                    prior_dates = sorted({x["date"] for x in dated if x["date"] < latest_date})
                    prior = ([x for x in dated if x["date"] == prior_dates[-1]][-1]
                             if prior_dates else None)
                else:
                    latest = observations[-1]
                    prior = observations[-2] if len(observations) >= 2 else None
                change = latest["change_net"]
                if change is None and prior is not None:
                    change = latest["net_position"] - prior["net_position"]
                label = " | ".join((participant, instrument, source))
                summary[label] = {
                    "participant": participant, "instrument": instrument, "source": source,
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

        # Explicit aggregate derivatives metrics may be passed through, never inferred.
        derivatives = datasets.get("derivatives")
        if derivatives and derivatives.records:
            direct_fields = (
                "vix", "implied_volatility", "put_call_ratio", "dealer_gamma",
                "gamma_exposure", "volatility_index", "term_structure_slope",
            )
            explicit = {}
            for row in derivatives.records:
                if not isinstance(row, dict):
                    continue
                for field in direct_fields:
                    value = _num(row.get(field))
                    if value is not None:
                        explicit[field] = value
            if explicit:
                metrics["reported_derivatives_metrics"] = explicit
                evidence.append("derivativesの集計指標は提供元の値をそのまま記録")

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
            "先物ベーシスは先物と現物の観測日が一致する場合のみ算出します。対象・通貨・契約倍率の一致は入力側で確認してください。",
        ])
        primary = next(iter(used.values()))
        as_of_values = [s.data_as_of for s in source_snapshots if s.data_as_of]
        return AnalysisResult(
            department=self.name, symbol=request.symbol,
            signal=Signal.neutral, score=0.0, confidence=min(0.8, 0.3 + 0.1*len(metrics)),
            summary=f"{len(metrics)}種類の市場構造指標を入力データから整理しました。方向性判断は行っていません。",
            evidence=evidence, risks=risks, metrics=metrics,
            data_as_of=max(as_of_values, default=None),
            source=", ".join(sorted({s.source for s in source_snapshots})),
            data_quality=primary.quality, data_status=primary.status,
            limitations=limitations,
            methodology="先物限月・ベーシス、オプションIV/put-call比率/同限月デルタ近似スキュー、参加者別ネットポジション、提供元集計値を入力値から集計。",
        )
