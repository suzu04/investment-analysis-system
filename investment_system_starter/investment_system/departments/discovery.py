"""複数銘柄の観測指標を横断整理するスクリーニング部門。"""
from __future__ import annotations
from collections import defaultdict
import json
from datetime import date, datetime, timezone
from statistics import pstdev
from typing import Any
import math
from investment_system.common.schemas import AnalysisRequest, AnalysisResult, DataStatus, Signal
from investment_system.common.data_reliability import input_data_reliability_for_snapshots
from investment_system.departments.base import AnalysisDepartment
from investment_system.departments.market_series import normalize_market_frame


def _num(value: Any) -> float | None:
    try:
        x = float(value)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def _symbol(row: dict) -> str:
    return str(row.get("symbol") or row.get("ticker") or "").strip()


def _row_date(row: dict) -> str | None:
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


def _age_days(value: Any) -> int | None:
    if value is None:
        return None
    try:
        observed = date.fromisoformat(str(value)[:10])
        return (datetime.now(timezone.utc).date() - observed).days
    except (TypeError, ValueError):
        return None


def _latest_rows(records: list[dict]) -> dict[str, dict]:
    """各銘柄の最新行を返す。同日競合や日付不明の混在は推測せず除外する。"""
    grouped = defaultdict(list)
    for row in records:
        if isinstance(row, dict) and _symbol(row):
            grouped[_symbol(row)].append(row)
    result = {}
    for symbol, rows in grouped.items():
        dated = [( _row_date(row), row) for row in rows]
        dated_rows = [(day, row) for day, row in dated if day is not None]
        undated_count = sum(day is None for day, _ in dated)
        if dated_rows and undated_count:
            continue
        if any(day.startswith("INVALID:") for day, _ in dated_rows):
            continue
        if dated_rows:
            latest_date = max(day for day, _ in dated_rows)
            latest_rows = [row for day, row in dated_rows if day == latest_date]
        else:
            latest_rows = rows
        distinct = {json.dumps(row, sort_keys=True, ensure_ascii=False, default=str)
                    for row in latest_rows}
        if len(distinct) == 1:
            result[symbol] = latest_rows[0]
    return result


def _news_key(item: dict) -> tuple:
    url = str(item.get("url") or "").strip().lower()
    if url:
        return ("url", url)
    return ("text", str(item.get("date") or "")[:10],
            str(item.get("source") or "").strip().lower(),
            " ".join(str(item.get("title") or "").lower().split()))


class DiscoveryAnalysis(AnalysisDepartment):
    """価格・フロー・デリバティブ・ニュースの銘柄別観測値を整理。買い推奨はしない."""
    name = "discovery"

    def analyze(self, request: AnalysisRequest) -> AnalysisResult:
        datasets = request.datasets
        market = datasets.get("market")
        if market is None or not market.records:
            return AnalysisResult(
                department=self.name, symbol=request.symbol, signal=Signal.unavailable,
                score=0.0, confidence=0.0,
                summary="銘柄横断の市場データがありません。symbol/date/closeを含むmarketデータが必要です。",
                risks=["marketデータ未登録"],
                limitations=["複数銘柄を同一subjectのmarketデータセットにrecordsとして登録してください。"],
                methodology="銘柄別価格系列から相対強度・出来高・変動率を個別算出。",
            )
        grouped = defaultdict(list)
        for row in market.records:
            if not isinstance(row, dict):
                continue
            symbol = _symbol(row)
            if symbol:
                grouped[symbol].append({
                    "date": str(row.get("date") or ""),
                    "close": _num(row.get("close")),
                    "volume": _num(row.get("volume")),
                })
        candidates = {}
        market_diagnostics = {
            "raw_records": 0, "invalid_close_rows": 0,
            "invalid_date_rows": 0, "duplicate_date_rows": 0,
            "observations": 0,
        }
        for symbol, rows in grouped.items():
            frame, diagnostics = normalize_market_frame(rows)
            for key in market_diagnostics:
                market_diagnostics[key] += diagnostics[key]
            if frame.empty:
                continue
            closes = frame["close"].tolist()
            volumes = frame["volume"].tolist() if "volume" in frame else [None] * len(frame)
            returns = [closes[i] / closes[i-1] - 1 for i in range(1, len(closes)) if closes[i-1] > 0]
            m20 = closes[-1] / closes[-21] - 1 if len(closes) >= 21 else None
            m60 = closes[-1] / closes[-61] - 1 if len(closes) >= 61 else None
            breakout = closes[-1] > max(closes[-21:-1]) if len(closes) >= 21 else None
            volume_ratio = None
            volume_window = volumes[-25:]
            if len(volume_window) == 25 and all(v is not None and v >= 0 for v in volume_window):
                base, recent = volume_window[:20], volume_window[20:]
                avg_base = sum(base) / len(base)
                volume_ratio = (sum(recent) / len(recent)) / avg_base if avg_base > 0 else None
            vol20 = pstdev(returns[-20:]) * math.sqrt(252) if len(returns) >= 20 else None
            last_date = str(frame.iloc[-1].get("date", "")) if "date" in frame else ""
            candidates[symbol] = {
                "latest_close": closes[-1], "data_as_of": last_date or None,
                "observations": len(closes), "momentum_20": m20, "momentum_60": m60,
                "breakout_20d": breakout, "volume_ratio_5d_vs_prior20d": volume_ratio,
                "realized_volatility_20d_annualized": vol20,
            }
        flows = datasets.get("flows")
        derivatives = datasets.get("derivatives")
        news = datasets.get("news")
        flow_rows = _latest_rows(flows.records) if flows else {}
        derivative_rows = _latest_rows(derivatives.records) if derivatives else {}
        news_rows = defaultdict(list)
        if news:
            for row in news.records:
                if isinstance(row, dict) and _symbol(row):
                    published = row.get("date") or row.get("published_at") or row.get("as_of")
                    age = _age_days(published)
                    news_rows[_symbol(row)].append({
                        "date": published,
                        "age_days": age,
                        "freshness": ("fresh" if age is not None and 0 <= age <= 3
                                      else "stale" if age is not None and age > 3
                                      else "unknown"),
                        "title": row.get("title") or row.get("headline"),
                        "source": row.get("source") or row.get("publisher"),
                        "url": row.get("url"), "provider_sentiment": row.get("sentiment"),
                    })
        flow_fields = ("net_flow", "flow_pct", "institutional_net", "etf_flow",
                       "positioning_change", "foreign_net", "margin_balance_change")
        derivative_fields = ("vix", "implied_volatility", "put_call_ratio",
                             "dealer_gamma", "gamma_exposure", "volatility_index")
        for symbol, item in candidates.items():
            f, d = flow_rows.get(symbol, {}), derivative_rows.get(symbol, {})
            item["reported_flows"] = {k: _num(f.get(k)) for k in flow_fields if _num(f.get(k)) is not None}
            item["reported_derivatives"] = {k: _num(d.get(k)) for k in derivative_fields if _num(d.get(k)) is not None}
            for label, row in (("flows", f), ("derivatives", d)):
                observed = _row_date(row)
                item[label + "_as_of"] = observed
                age = _age_days(observed)
                item[label + "_age_days"] = age
                freshness_limit = 10 if label == "flows" else 1
                item[label + "_freshness"] = (
                    "fresh" if age is not None and 0 <= age <= freshness_limit
                    else "stale" if age is not None and age > freshness_limit else "unknown")
            unique_news = {}
            for article in news_rows.get(symbol, []):
                unique_news.setdefault(_news_key(article), article)
            ordered_news = sorted(unique_news.values(),
                                  key=lambda x: str(x.get("date") or ""), reverse=True)
            item["news"] = ordered_news[:10]
            item["news_count"] = len(ordered_news)
            item["news_duplicate_count"] = len(news_rows.get(symbol, [])) - len(ordered_news)
            item["news_fresh_count"] = sum(x["freshness"] == "fresh" for x in ordered_news)
            item["news_stale_count"] = sum(x["freshness"] == "stale" for x in ordered_news)

        def ranking(metric):
            rows = [(s, v[metric]) for s, v in candidates.items() if v.get(metric) is not None]
            rows.sort(key=lambda x: x[1], reverse=True)
            return [{"rank": i, "symbol": s, metric: val} for i, (s, val) in enumerate(rows, 1)]

        for metric in ("momentum_20", "momentum_60", "volume_ratio_5d_vs_prior20d",
                       "realized_volatility_20d_annualized"):
            rank_map = {r["symbol"]: r["rank"] for r in ranking(metric)}
            for symbol, item in candidates.items():
                item[metric + "_rank"] = rank_map.get(symbol)
        coverage = {
            "market_symbols": len(candidates),
            "flow_symbols": sum(bool(flow_rows.get(s)) for s in candidates),
            "derivatives_symbols": sum(bool(derivative_rows.get(s)) for s in candidates),
            "news_symbols": sum(bool(news_rows.get(s)) for s in candidates),
        }
        missing = [name for name, key in (("flows", "flow_symbols"), ("derivatives", "derivatives_symbols"), ("news", "news_symbols")) if coverage[key] == 0]
        risks = []
        if missing:
            risks.append("未登録または対象銘柄に紐づくデータがない種別: " + ", ".join(missing))
        if any(v["momentum_20"] is None for v in candidates.values()):
            risks.append("20営業日モメンタムは21本未満の銘柄では未算出です。")
        if any(v["momentum_60"] is None for v in candidates.values()):
            risks.append("60営業日モメンタムは61本未満の銘柄では未算出です。")
        if market_diagnostics["invalid_close_rows"] + market_diagnostics["invalid_date_rows"] + market_diagnostics["duplicate_date_rows"]:
            risks.append("市場データの不正終値・不正日付・重複日を除外して集計しました。")
        snapshots = list(datasets.values())
        metrics = {
            "candidate_count": len(candidates), "coverage": coverage, "candidates": candidates,
            "market_series_diagnostics": market_diagnostics,
            "method_confidence": 0.25,
            **input_data_reliability_for_snapshots({k: datasets[k] for k in ("market", "flows", "derivatives", "news") if k in datasets}),
            "rankings": {
                "momentum_20": ranking("momentum_20"), "momentum_60": ranking("momentum_60"),
                "volume_expansion": ranking("volume_ratio_5d_vs_prior20d"),
                "realized_volatility": ranking("realized_volatility_20d_annualized"),
            },
        }
        return AnalysisResult(
            department=self.name, symbol=request.symbol, signal=Signal.neutral, score=0.0,
            confidence=0.25,
            summary=f"{len(candidates)}銘柄について相対強度・出来高・変動率と補助データの有無を整理しました。買い推奨は行いません。",
            evidence=[f"価格データ対象銘柄数={len(candidates)}",
                      f"20営業日モメンタム算出銘柄数={sum(v['momentum_20'] is not None for v in candidates.values())}",
                      f"出来高比率算出銘柄数={sum(v['volume_ratio_5d_vs_prior20d'] is not None for v in candidates.values())}"],
            risks=risks, metrics=metrics,
            data_as_of=max((s.data_as_of for s in snapshots if s.data_as_of), default=None),
            source=", ".join(sorted({s.source for s in snapshots})),
            data_quality=market.quality,
            data_status=DataStatus.partial if market_diagnostics["invalid_close_rows"] + market_diagnostics["invalid_date_rows"] + market_diagnostics["duplicate_date_rows"] else market.status,
            limitations=[
                "各ランキングは指標別の並び替えであり、総合買い順位・投資推奨ではありません。",
                "価格指標は登録された銘柄集合に限定され、上場廃止銘柄や過去の構成変更を自動補正しません。",
                "出来高比率は直近5本平均と、その直前20本平均の比率です。異常値・株式分割の影響を確認してください。",
                "フロー・デリバティブは提供元が明示した銘柄別観測値のみを表示し、OHLCVから推定しません。",
                "ニュースはURLまたは日付・出典・見出しで重複を除き、3日超をstale、日付不明をunknownとして表示します。古い記事も削除せず履歴として保持します。",
                "フローは10日、デリバティブは1日を目安に鮮度を表示します。正式な鮮度判定はデータセット側の種別別基準を優先してください。",
                "複数データの基準日時・通貨・単位・銘柄コード体系を揃えてください。",
            ],
            methodology="銘柄別20/60営業日モメンタム、20日高値更新、直近5本/直前20本出来高比、20日実現変動率を算出。フロー・デリバティブ・ニュースは明示入力を銘柄別に付加し、指標別順位を出力。",
        )
