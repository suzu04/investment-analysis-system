"""業種ごとの価格・資金フロー・ファンダメンタルズを横断集計する。"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime
from statistics import median
from typing import Any
import math

from investment_system.common.schemas import AnalysisRequest, AnalysisResult, DataStatus, Signal
from investment_system.common.data_reliability import input_data_reliability_for_snapshots
from investment_system.departments.base import AnalysisDepartment
from investment_system.departments.market_series import normalize_market_frame


def _number(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _canonical_date(value: Any) -> str | None:
    """ISO日付・日時を暦日に統一し、解釈できない日付は拒否する。"""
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


def _row_observation_date(row: dict, keys: tuple[str, ...] = ("date", "as_of", "period_end")) -> str | None:
    for key in keys:
        value = row.get(key)
        if value is not None and str(value).strip():
            return _canonical_date(value)
    return None


def _latest_by_symbol(records: list[dict]) -> tuple[dict[str, dict], set[str]]:
    """Return latest rows; reject ambiguous dates and conflicting latest observations."""
    grouped = defaultdict(list)
    for row in records:
        symbol = str(row.get("symbol") or row.get("ticker") or "").strip()
        if symbol:
            grouped[symbol].append(row)
    result = {}
    ambiguous = set()
    for symbol, rows in grouped.items():
        dated = [(_row_observation_date(row), row) for row in rows]
        dates = [value for value, _ in dated]
        if any(value is None for value in dates) and any(value is not None for value in dates):
            ambiguous.add(symbol)
            continue
        if any(value is not None and value.startswith("INVALID:") for value in dates):
            ambiguous.add(symbol)
            continue
        latest_date = max((value for value in dates if value is not None), default=None)
        latest_rows = [row for value, row in dated if value == latest_date] if latest_date else rows
        unique_rows = {
            repr(sorted(row.items()))
            for row in latest_rows
        }
        if len(unique_rows) > 1:
            ambiguous.add(symbol)
            continue
        if latest_rows:
            result[symbol] = latest_rows[0]
    return result, ambiguous

class SectorAnalysis(AnalysisDepartment):
    """セクターの相対状況を観測値から比較。銘柄推奨や売買シグナルは生成しない。"""

    name = "sector"

    def analyze(self, request: AnalysisRequest) -> AnalysisResult:
        datasets = request.datasets
        membership = datasets.get("sector_membership")
        if membership is None or not membership.records:
            return AnalysisResult(
                department=self.name, symbol=request.symbol, signal=Signal.unavailable,
                score=0.0, confidence=0.0,
                summary="セクター所属データがありません。比較対象銘柄と業種の対応表が必要です。",
                risks=["sector_membership未登録"],
                limitations=["symbol/tickerとsectorを含む所属データを登録してください。"],
                methodology="入力された構成銘柄・業種対応表を基準に集計。",
            )

        membership_by_symbol = defaultdict(list)
        for row in membership.records:
            symbol = str(row.get("symbol") or row.get("ticker") or "").strip()
            sector = str(row.get("sector") or row.get("industry") or "").strip()
            if symbol and sector:
                membership_by_symbol[symbol].append(row)

        members = {}
        ambiguous_membership_symbols = set()
        for symbol, rows in membership_by_symbol.items():
            dated_rows = [
                (_row_observation_date(row, ("effective_date", "as_of", "date")), row)
                for row in rows
            ]
            dates = [value for value, _ in dated_rows]
            if any(value is None for value in dates) and any(value is not None for value in dates):
                ambiguous_membership_symbols.add(symbol)
                continue
            if any(value is not None and value.startswith("INVALID:") for value in dates):
                ambiguous_membership_symbols.add(symbol)
                continue
            latest_date = max((value for value in dates if value is not None), default=None)
            latest_rows = [row for value, row in dated_rows if value == latest_date] if latest_date else rows
            unique_rows = {repr(sorted(row.items())) for row in latest_rows}
            if len(unique_rows) > 1:
                ambiguous_membership_symbols.add(symbol)
                continue
            row = latest_rows[0]
            sector = str(row.get("sector") or row.get("industry") or "").strip()
            region = str(row.get("region") or "").strip()
            members[symbol] = {
                "sector": sector,
                "region": region or None,
                "sector_key": f"{region} / {sector}" if region else sector,
                "weight": _number(row.get("weight")),
            }
        if not members:
            return AnalysisResult(
                department=self.name, symbol=request.symbol, signal=Signal.unavailable,
                score=0.0, confidence=0.0,
                summary="セクター所属データに有効な銘柄・業種の組合せがありません。",
                risks=["symbol/tickerまたはsector/industryが不足"],
            )

        market = datasets.get("market")
        market_by_symbol = defaultdict(list)
        if market:
            for row in market.records:
                symbol = str(row.get("symbol") or row.get("ticker") or "").strip()
                close = _number(row.get("close"))
                if symbol in members:
                    market_by_symbol[symbol].append({
                        "date": str(row.get("date") or ""),
                        "close": close,
                        "volume": _number(row.get("volume")),
                    })

        price_stats = {}
        market_diagnostics = {
            "raw_records": 0, "invalid_close_rows": 0,
            "invalid_date_rows": 0, "duplicate_date_rows": 0,
            "observations": 0,
        }
        for symbol, rows in market_by_symbol.items():
            frame, diagnostics = normalize_market_frame(rows)
            for key in market_diagnostics:
                market_diagnostics[key] += diagnostics[key]
            if frame.empty:
                continue
            closes = frame["close"].tolist()
            volumes = frame["volume"].tolist() if "volume" in frame else [None] * len(frame)
            momentum = closes[-1] / closes[-21] - 1 if len(closes) >= 21 and closes[-21] else None
            daily = closes[-1] / closes[-2] - 1 if len(closes) >= 2 and closes[-2] else None
            vol_ratio = None
            volume_window = volumes[-20:]
            if len(volume_window) == 20 and all(x is not None and _number(x) is not None and x >= 0 for x in volume_window):
                avg20 = sum(volume_window) / 20
                avg5 = sum(volume_window[-5:]) / 5
                vol_ratio = avg5 / avg20 if avg20 else None
            last_date = (
                frame.iloc[-1]["date"].date().isoformat()
                if "date" in frame and hasattr(frame.iloc[-1]["date"], "date")
                else str(frame.iloc[-1].get("date", "")) if "date" in frame else ""
            )
            price_stats[symbol] = {
                "momentum_20": momentum, "daily_return": daily,
                "volume_ratio_5d_20d": vol_ratio, "observations": len(closes),
                "data_as_of": last_date or None,
            }

        fundamental = datasets.get("fundamental")
        fundamentals, ambiguous_fundamental_symbols = _latest_by_symbol(fundamental.records) if fundamental else ({}, set())
        flows = datasets.get("flows")
        flow_rows, ambiguous_flow_symbols = _latest_by_symbol(flows.records) if flows else ({}, set())
        earnings = datasets.get("earnings")
        earnings_rows, ambiguous_earnings_symbols = _latest_by_symbol(earnings.records) if earnings else ({}, set())

        sectors = defaultdict(list)
        # 同名セクターでも地域が異なる市場は別々に集計する。
        for symbol, info in members.items():
            sectors[info["sector_key"]].append(symbol)

        sector_results = {}
        for sector, symbols in sorted(sectors.items()):
            sector_price_stats = [price_stats[s] for s in symbols if s in price_stats]
            market_as_of_dates = sorted({
                row["data_as_of"] for row in sector_price_stats if row.get("data_as_of")
            })
            market_period_aligned = (
                bool(sector_price_stats)
                and len(market_as_of_dates) == 1
                and all(row.get("data_as_of") for row in sector_price_stats)
            )
            # 終値の最終観測日が異なる銘柄を同じ期間の相対比較に混ぜない。
            price_values = [
                row["momentum_20"] for row in sector_price_stats
                if market_period_aligned and row["momentum_20"] is not None
            ]
            daily_values = [
                row["daily_return"] for row in sector_price_stats
                if market_period_aligned and row["daily_return"] is not None
            ]
            volume_values = [
                row["volume_ratio_5d_20d"] for row in sector_price_stats
                if market_period_aligned and row["volume_ratio_5d_20d"] is not None
            ]
            sector_fundamentals = [fundamentals[s] for s in symbols if s in fundamentals]
            sector_flows = [flow_rows[s] for s in symbols if s in flow_rows]
            sector_earnings = [earnings_rows[s] for s in symbols if s in earnings_rows]

            def period_key(row):
                return str(
                    row.get("period_end") or row.get("fiscal_period")
                    or row.get("period") or row.get("date") or ""
                ).strip()

            fundamental_periods = sorted({period_key(row) for row in sector_fundamentals})
            earnings_periods = sorted({period_key(row) for row in sector_earnings})
            fundamental_period_aligned = (
                bool(sector_fundamentals) and len(fundamental_periods) == 1
                and bool(fundamental_periods[0])
            )

            def accounting_scope(row):
                value = (
                    row.get("accounting_scope") or row.get("consolidation")
                    or row.get("statement_scope") or row.get("financial_scope")
                )
                return str(value).strip().lower() if value is not None and str(value).strip() else None

            fundamental_scopes = sorted({
                scope for row in sector_fundamentals
                for scope in [accounting_scope(row)] if scope is not None
            })
            missing_scope_count = sum(accounting_scope(row) is None for row in sector_fundamentals)
            fundamental_scope_aligned = (
                len(fundamental_scopes) <= 1 and not (fundamental_scopes and missing_scope_count)
            )

            def metric_unit(row, key):
                units = row.get("units") if isinstance(row.get("units"), dict) else {}
                value = row.get(f"{key}_unit", units.get(key))
                return str(value).strip().lower() if value is not None and str(value).strip() else None

            def metric_unit_aligned(rows, key):
                present = [row for row in rows if _number(row.get(key)) is not None]
                if not present:
                    return True, None
                units = {metric_unit(row, key) for row in present}
                # All-unknown units are retained as legacy input, but never mixed
                # with explicitly tagged values or with a different unit label.
                if len(units) > 1:
                    return False, sorted(str(unit) for unit in units)
                unit = next(iter(units)) if units else None
                if unit is not None:
                    ratio_units = {"ratio", "decimal_ratio", "fraction", "decimal"}
                    multiple_units = {"multiple", "x", "times"}
                    expected_units = ratio_units if key in {
                        "revenue_growth", "earnings_growth", "roe", "debt_to_equity"
                    } else multiple_units
                    if unit not in expected_units:
                        return False, [unit, "unsupported_for_metric"]
                return True, unit

            fundamental_metric_unit_alignment = {
                key: metric_unit_aligned(sector_fundamentals, key)
                for key in ("revenue_growth", "earnings_growth", "roe", "pe", "pb", "debt_to_equity")
            }
            earnings_period_aligned = (
                bool(sector_earnings) and len(earnings_periods) == 1
                and bool(earnings_periods[0])
            )

            def median_field(rows, key):
                vals = [_number(row.get(key)) for row in rows]
                vals = [x for x in vals if x is not None]
                return median(vals) if vals else None

            # 銘柄間の資金フローは、同一観測日である場合だけ横断比較する。
            # 金額系は合計せず中央値を返し、通貨・倍率の異なる値の誤集計を避ける。
            flow_dates = {
                _row_observation_date(row) or ""
                for row in sector_flows
            }
            flow_metrics = {}
            flow_metric_alignment = {}
            flow_period_aligned = (
                len(flow_dates) == 1 and "" not in flow_dates
                and not any(value.startswith("INVALID:") for value in flow_dates)
            )

            def flow_currency(row):
                value = row.get("currency")
                if value is None and isinstance(row.get("currencies"), dict):
                    value = row["currencies"].get("default")
                if value is None and flows is not None:
                    value = getattr(flows, "currency", None)
                return str(value).strip().upper() if value is not None and str(value).strip() else None

            def flow_unit(row, key):
                units = row.get("units") if isinstance(row.get("units"), dict) else {}
                value = row.get(f"{key}_unit", units.get(key))
                if value is None and flows is not None:
                    value = getattr(flows, "unit", None)
                return str(value).strip().lower() if value is not None and str(value).strip() else None

            if flow_period_aligned:
                for key in ("net_flow", "flow_pct", "etf_flow", "institutional_net"):
                    present = [row for row in sector_flows if _number(row.get(key)) is not None]
                    if not present:
                        continue
                    currencies = {flow_currency(row) for row in present}
                    units = {flow_unit(row, key) for row in present}
                    # 金額系は通貨も照合。全件未設定は旧データ互換として残すが、
                    # 明示値と未設定値の混在や異なる通貨・単位は集計しない。
                    currency_required = key in {"net_flow", "etf_flow", "institutional_net"}
                    currency_aligned = (
                        len(currencies) == 1 if currency_required else True
                    )
                    unit_aligned = len(units) == 1
                    aligned = currency_aligned and unit_aligned
                    flow_metric_alignment[key] = {
                        "aligned": aligned,
                        "currencies": sorted(str(value) for value in currencies),
                        "units": sorted(str(value) for value in units),
                    }
                    if aligned:
                        flow_metrics[key + "_median"] = median(
                            [_number(row.get(key)) for row in present]
                        )
            sector_results[sector] = {
                "constituent_count": len(symbols),
                "market_coverage_count": len(sector_price_stats),
                "market_period_aligned": market_period_aligned,
                "market_as_of_dates": market_as_of_dates,
                "momentum_20_median": median(price_values) if price_values else None,
                "momentum_20_positive_ratio": (
                    sum(x > 0 for x in price_values) / len(price_values) if price_values else None
                ),
                "daily_return_median": median(daily_values) if daily_values else None,
                "volume_ratio_5d_20d_median": median(volume_values) if volume_values else None,
                "fundamental_coverage_count": len(sector_fundamentals),
                "fundamental_period_aligned": fundamental_period_aligned,
                "fundamental_periods": fundamental_periods,
                "fundamental_scope_aligned": fundamental_scope_aligned,
                "fundamental_scopes": fundamental_scopes,
                "fundamental_scope_missing_count": missing_scope_count,
                "fundamental_metric_unit_alignment": {
                    key: {"aligned": value[0], "unit": value[1]}
                    for key, value in fundamental_metric_unit_alignment.items()
                },
                "revenue_growth_median": median_field(sector_fundamentals, "revenue_growth") if fundamental_period_aligned and fundamental_scope_aligned and fundamental_metric_unit_alignment["revenue_growth"][0] else None,
                "earnings_growth_median": median_field(sector_fundamentals, "earnings_growth") if fundamental_period_aligned and fundamental_scope_aligned and fundamental_metric_unit_alignment["earnings_growth"][0] else None,
                "roe_median": median_field(sector_fundamentals, "roe") if fundamental_period_aligned and fundamental_scope_aligned and fundamental_metric_unit_alignment["roe"][0] else None,
                "pe_median": median_field(sector_fundamentals, "pe") if fundamental_period_aligned and fundamental_scope_aligned and fundamental_metric_unit_alignment["pe"][0] else None,
                "flow_coverage_count": len(sector_flows),
                "flow_period_aligned": flow_period_aligned,
                "flow_as_of_dates": sorted(flow_dates),
                "flow_metric_alignment": flow_metric_alignment,
                "flow_medians": flow_metrics,
                "earnings_coverage_count": len(sector_earnings),
                "earnings_period_aligned": earnings_period_aligned,
                "earnings_periods": earnings_periods,
                "earnings_surprise_pct_median": (
                    median([v for row in sector_earnings
                            for v in [_number(row.get("surprise_pct", row.get("eps_surprise_pct")))]
                            if v is not None]) if earnings_period_aligned and any(
                                _number(row.get("surprise_pct", row.get("eps_surprise_pct"))) is not None
                                for row in sector_earnings) else None
                ),
                "symbols": symbols,
            }

        momentum_rank = sorted(
            [(sector, values["momentum_20_median"]) for sector, values in sector_results.items()
             if values["momentum_20_median"] is not None],
            key=lambda x: x[1], reverse=True,
        )
        for rank, (sector, value) in enumerate(momentum_rank, 1):
            sector_results[sector]["momentum_rank"] = rank

        coverage_counts = {
            "market": sum(bool(v) for v in price_stats.values()),
            "fundamental": len(fundamentals),
            "flows": len(flow_rows),
            "earnings": len(earnings_rows),
        }
        risks = []
        if ambiguous_membership_symbols:
            risks.append("所属データの同一最新日付に異なる複数レコードがある銘柄を集計から除外: " + ", ".join(sorted(ambiguous_membership_symbols)))
        missing_types = [key for key in ("market", "fundamental", "flows", "earnings")
                         if key not in datasets or not datasets[key].records]
        if missing_types:
            risks.append("未取得または未登録の比較データ: " + ", ".join(missing_types))
        if not price_stats:
            risks.append("価格履歴がないため相対強度を算出できません。")
        if ambiguous_fundamental_symbols:
            risks.append("財務データの同一最新日付に異なる複数レコードがある銘柄を集計から除外: " + ", ".join(sorted(ambiguous_fundamental_symbols)))
        if ambiguous_flow_symbols:
            risks.append("資金フローデータの同一最新日付に異なる複数レコードがある銘柄を集計から除外: " + ", ".join(sorted(ambiguous_flow_symbols)))
        if ambiguous_earnings_symbols:
            risks.append("決算データの同一最新日付に異なる複数レコードがある銘柄を集計から除外: " + ", ".join(sorted(ambiguous_earnings_symbols)))
        unaligned_fundamental = [name for name, values in sector_results.items()
                                 if values["fundamental_coverage_count"] and not values["fundamental_period_aligned"]]
        unaligned_fundamental_scope = [name for name, values in sector_results.items()
                                       if values["fundamental_coverage_count"] and not values["fundamental_scope_aligned"]]
        unaligned_fundamental_units = [
            name for name, values in sector_results.items()
            if values["fundamental_coverage_count"] and any(
                not item["aligned"]
                for item in values["fundamental_metric_unit_alignment"].values()
            )
        ]
        unaligned_earnings = [name for name, values in sector_results.items()
                              if values["earnings_coverage_count"] and not values["earnings_period_aligned"]]
        unaligned_flows = [name for name, values in sector_results.items()
                           if values["flow_coverage_count"] and not values["flow_period_aligned"]]
        unaligned_market = [name for name, values in sector_results.items()
                            if values["market_coverage_count"] and not values["market_period_aligned"]]
        if unaligned_fundamental:
            risks.append("財務の会計期間が揃わないため中央値を算出していない業種: " + ", ".join(unaligned_fundamental))
        if unaligned_fundamental_scope:
            risks.append("財務データの連結/単体など会計範囲が混在または一部不明のため中央値を算出していない業種: " + ", ".join(unaligned_fundamental_scope))
        if unaligned_fundamental_units:
            risks.append("財務指標の単位が混在または一部不明のため該当指標の中央値を算出していない業種: " + ", ".join(unaligned_fundamental_units))
        if unaligned_earnings:
            risks.append("決算の比較期間が揃わないためサプライズ中央値を算出していない業種: " + ", ".join(unaligned_earnings))
        if unaligned_flows:
            risks.append("資金フローの観測日が揃わないため中央値を算出していない業種: " + ", ".join(unaligned_flows))
        unaligned_flow_metrics = [
            f"{sector_name}/{metric_name}"
            for sector_name, values in sector_results.items()
            for metric_name, alignment in values["flow_metric_alignment"].items()
            if not alignment["aligned"]
        ]
        if unaligned_flow_metrics:
            risks.append("資金フローの通貨または単位が混在・一部不明のため該当指標の中央値を算出していない: " + ", ".join(unaligned_flow_metrics))
        if unaligned_market:
            risks.append("価格データの最終観測日が揃わないため相対モメンタム等を算出していない業種: " + ", ".join(unaligned_market))
        if market_diagnostics["invalid_close_rows"] + market_diagnostics["invalid_date_rows"] + market_diagnostics["duplicate_date_rows"]:
            risks.append("市場データの不正終値・不正日付・重複日を除外して集計しました。")
        limitations = [
            "セクター集計は登録された構成銘柄に依存し、未登録銘柄や指数構成変更を自動補正しません。",
            "同一銘柄の所属レコードは最新のeffective_date/as_of/dateを採用し、同一最新日付に異なる所属がある場合は集計から除外します。所属日付がない場合は全レコードを同一時点として扱います。",
            "regionが登録された銘柄は地域/セクター単位で分離します。region未設定の銘柄は地域不明としてセクター名だけで集計されるため、異なる地域を混在させないよう地域情報を登録してください。",
            "価格モメンタムは構成銘柄の単純中央値であり、時価総額加重セクター指数ではありません。",
            "価格・騰落率・出来高の横断比較は構成銘柄の最終観測日が一致する場合のみ算出します。休日・取引所カレンダー差を含め、日付が一致しない場合は比較値を出しません。",
            "資金フローは銘柄別最新レコードの観測日が一致する場合のみ中央値を算出します。net_flow/etf_flow/institutional_netは通貨と列単位が一致する場合のみ集計し、明示値と未設定値の混在も抑止します。全件未設定の旧データは互換性のため集計しますが比較可能性は保証しません。flow_pctは列単位を照合します。",
            "財務・決算指標は銘柄間で会計期間キー（period_end/fiscal_period/period/date）が一致する場合のみ横断集計します。不一致または未設定の場合は中央値を出しません。",
            "財務指標は連結/単体などのaccounting_scope/consolidation/statement_scope/financial_scopeが一致する場合のみ集計します。全銘柄で未設定の場合は範囲不明として従来値を表示しますが、比較可能性は保証しません。明示値と未設定値の混在、または異なる範囲の混在時は中央値を抑止します。",
            "財務指標ごとの単位は{指標名}_unitまたはunits辞書で照合します。全件未設定の場合は従来値を表示しますが単位の一致は保証しません。単位ラベルの混在・明示値と未設定値の混在時は該当指標の中央値を抑止します。",
            "相対順位は登録対象内の順位であり、市場全体に対する順位ではありません。",
        ]
        all_snapshots = [snap for snap in datasets.values()]
        as_of = max((s.data_as_of for s in all_snapshots if s.data_as_of), default=None)
        sources = sorted({s.source for s in all_snapshots})
        primary = membership
        metrics = {
            **input_data_reliability_for_snapshots({
                key: datasets[key] for key in ("sector_membership", "market", "fundamental", "flows", "earnings")
                if key in datasets
            }),
            "method_confidence": round(min(0.8, 0.25 + 0.1 * sum(bool(x) for x in coverage_counts.values())), 4),
            "sector_count": len(sector_results),
            "constituent_count": len(members),
            "ambiguous_membership_symbols": sorted(ambiguous_membership_symbols),
            "coverage_counts": coverage_counts,
            "ambiguous_latest_record_symbols": {
                "fundamental": sorted(ambiguous_fundamental_symbols),
                "flows": sorted(ambiguous_flow_symbols),
                "earnings": sorted(ambiguous_earnings_symbols),
            },
            "market_series_diagnostics": market_diagnostics,
            "sectors": sector_results,
            "relative_strength_ranking": [
                {"rank": rank, "sector": sector, "momentum_20_median": value}
                for rank, (sector, value) in enumerate(momentum_rank, 1)
            ],
        }
        evidence = [
            f"業種数={len(sector_results)}",
            f"構成銘柄数={len(members)}",
            f"価格モメンタム算出銘柄数={len(price_stats)}",
        ]
        return AnalysisResult(
            department=self.name, symbol=request.symbol, signal=Signal.neutral,
            score=0.0, confidence=min(0.8, 0.25 + 0.1 * sum(bool(x) for x in coverage_counts.values())),
            summary=f"{len(sector_results)}業種・{len(members)}銘柄の相対強度、資金フロー、業績指標を集計しました。",
            evidence=evidence, risks=risks, metrics=metrics,
            data_as_of=as_of, source=", ".join(sources),
            data_quality=primary.quality,
            data_status=DataStatus.partial if market_diagnostics["invalid_close_rows"] + market_diagnostics["invalid_date_rows"] + market_diagnostics["duplicate_date_rows"] else primary.status,
            limitations=limitations,
            methodology="構成銘柄の20営業日モメンタム・騰落比率・出来高比率の中央値、銘柄別財務/フロー/決算データの業種別集計。売買方向の判定は行わない。",
        )
