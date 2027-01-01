"""ポートフォリオ構成・集中度・任意の保有銘柄リターン系列を分析する。"""
from __future__ import annotations

from collections import defaultdict
from typing import Any

import numpy as np

from investment_system.common.schemas import (
    AnalysisRequest, AnalysisResult, DataQuality, DataStatus, Signal,
)
from investment_system.common.data_reliability import input_data_reliability
from investment_system.departments.base import AnalysisDepartment


def _number(value: Any) -> float | None:
    if isinstance(value, (bool, np.bool_)):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if np.isfinite(number) else None


def _holding_value(item: dict[str, Any]) -> float | None:
    value = _number(item.get("market_value"))
    if value is not None and value > 0:
        return value
    quantity, price = _number(item.get("quantity")), _number(item.get("price"))
    if quantity is not None and price is not None and quantity > 0 and price > 0:
        calculated = quantity * price
        return calculated if np.isfinite(calculated) else None
    return None


class PortfolioAnalysis(AnalysisDepartment):
    """入力された保有明細から配分・集中度を算出する。売買判断は行わない。"""

    name = "portfolio"

    def analyze(self, request: AnalysisRequest) -> AnalysisResult:
        snapshot = request.datasets.get("portfolio_input")
        if snapshot is None or not snapshot.records:
            return AnalysisResult(
                department=self.name, symbol=request.symbol,
                signal=Signal.unavailable, score=0.0, confidence=0.0,
                summary="ポートフォリオの保有明細が登録されていません。",
                risks=["portfolio_input未登録"],
                limitations=["保有銘柄・数量・評価額または構成比を登録してください。"],
                methodology="保有明細の評価額・構成比集計",
            )

        holdings = [
            item for item in snapshot.records
            if isinstance(item, dict) and str(item.get("symbol", "")).strip()
        ]
        if not holdings:
            return AnalysisResult(
                department=self.name, symbol=request.symbol,
                signal=Signal.unavailable, score=0.0, confidence=0.0,
                summary="有効な保有明細がありません。",
                risks=["symbolを含む保有明細がありません"],
                data_as_of=snapshot.data_as_of, source=snapshot.source,
                data_quality=snapshot.quality, data_status=snapshot.status,
                limitations=["各明細にsymbolとmarket_value、またはquantity・priceを指定してください。"],
                methodology="保有明細の評価額・構成比集計",
            )

        currencies = {
            str(item.get("currency")).strip().upper()
            for item in holdings
            if item.get("currency") is not None and str(item.get("currency")).strip()
        }
        currency_missing = [
            str(item.get("symbol")) for item in holdings
            if item.get("currency") is None or not str(item.get("currency")).strip()
        ]
        # 金額ベースの構成比は同一通貨であることが前提。為替換算機能がないため混在を拒否する。
        if (len(currencies) > 1 or (currencies and currency_missing)) and all(_holding_value(item) is not None for item in holdings):
            return AnalysisResult(
                department=self.name, symbol=request.symbol,
                signal=Signal.unavailable, score=0.0, confidence=0.0,
                summary="異なる通貨の評価額が混在しているため、正しいポートフォリオ構成比を算出できません。",
                metrics={
                    **input_data_reliability(snapshot),
                    "holding_count": len(holdings),
                    "currencies": sorted(currencies),
                    "currency_missing_symbols": currency_missing,
                },
                risks=["通貨換算未実装のため、異なる通貨のmarket_valueやquantity×priceを合算していません。"],
                data_as_of=snapshot.data_as_of, source=snapshot.source,
                data_quality=snapshot.quality, data_status=snapshot.status,
                limitations=["全保有明細を同一の基準通貨に換算した評価額で登録してください。"],
                methodology="通貨整合性を確認したうえで保有明細の評価額・構成比を集計",
            )

        values = [_holding_value(item) for item in holdings]
        value_mode = all(value is not None for value in values)
        explicit_weights = [_number(item.get("weight")) for item in holdings]
        weight_total = (
            float(np.sum(np.asarray(explicit_weights, dtype=float)))
            if all(weight is not None for weight in explicit_weights)
            else float("nan")
        )
        weight_mode = (
            all(weight is not None and weight >= 0 for weight in explicit_weights)
            and np.isfinite(weight_total) and weight_total > 0
        )

        if value_mode:
            amounts = np.asarray(values, dtype=float)
            total_value = float(amounts.sum())
            if not np.isfinite(total_value) or total_value <= 0:
                return AnalysisResult(
                    department=self.name, symbol=request.symbol,
                    signal=Signal.unavailable, score=0.0, confidence=0.0,
                    summary="保有評価額の合計が数値範囲外のため、構成比を算出できません。",
                    metrics={**input_data_reliability(snapshot), "holding_count": len(holdings)},
                    risks=["評価額合計が有限な正数になりません。入力値の単位・桁数を確認してください。"],
                    data_as_of=snapshot.data_as_of, source=snapshot.source,
                    data_quality=snapshot.quality, data_status=snapshot.status,
                    limitations=["全保有明細の評価額を有限な数値で登録してください。"],
                    methodology="評価額合計の数値範囲を検証してから構成比を集計",
                )
            weights = amounts / total_value
            weight_source = "market_valueまたはquantity×price"
        elif weight_mode:
            raw_weights = np.asarray(explicit_weights, dtype=float)
            weights = raw_weights / weight_total
            total_value = None
            weight_source = "入力weightを合計100%に正規化"
        else:
            missing_symbols = [
                str(item.get("symbol")) for item, value in zip(holdings, values)
                if value is None
            ]
            return AnalysisResult(
                department=self.name, symbol=request.symbol,
                signal=Signal.unavailable, score=0.0, confidence=0.0,
                summary="評価額または全銘柄分の構成比が揃っていないため、配分を算出できません。",
                metrics={**input_data_reliability(snapshot), "holding_count": len(holdings), "missing_valuation_symbols": missing_symbols},
                risks=["保有明細の評価額・構成比不足"],
                data_as_of=snapshot.data_as_of, source=snapshot.source,
                data_quality=snapshot.quality, data_status=snapshot.status,
                limitations=["全明細にmarket_value（またはquantityとprice）、もしくはweightを指定してください。"],
                methodology="保有明細の評価額・構成比集計",
            )

        symbols = [str(item.get("symbol")).strip() for item in holdings]
        ranked = sorted(
            [
                {"symbol": symbol, "weight": float(weight),
                 "market_value": float(value) if value_mode else None}
                for symbol, weight, value in zip(symbols, weights, values)
            ],
            key=lambda item: item["weight"], reverse=True,
        )
        hhi = float(np.sum(np.square(weights)))
        effective_holdings = float(1.0 / hhi) if hhi > 0 else 0.0

        exposures: dict[str, dict[str, float]] = {
            "asset_class": defaultdict(float),
            "sector": defaultdict(float),
            "region": defaultdict(float),
            "currency": defaultdict(float),
        }
        for item, weight in zip(holdings, weights):
            for key in exposures:
                label = str(item.get(key) or "未分類")
                exposures[key][label] += float(weight)
        exposure_result = {
            key: {label: round(value, 8) for label, value in sorted(group.items(), key=lambda pair: pair[1], reverse=True)}
            for key, group in exposures.items()
            if any(label != "未分類" for label in group)
        }

        risks = []
        if float(weights.max()) >= 0.25:
            risks.append("単一保有の構成比が25%以上です。")
        if hhi >= 0.18:
            risks.append("HHIが0.18以上で、保有銘柄の集中が高い可能性があります。")
        if any("未分類" in group for group in exposures.values()):
            risks.append("資産クラス・業種・地域・通貨の一部が未分類です。")

        # リターン系列は日付が明示され、全銘柄で同一順序の場合だけ集計する。
        return_arrays = []
        return_date_sequences = []
        returns_currency_compatible = len(currencies) == 1 and not currency_missing
        duplicate_symbols = len(set(symbols)) != len(symbols)
        if not returns_currency_compatible:
            risks.append("複数通貨または通貨不明の保有があるため、為替変動を含まないdaily_returnsからポートフォリオ変動率を算出していません。")
        elif duplicate_symbols:
            risks.append("同一symbolの保有明細が複数あるため、相関行列の銘柄キーが一意にならず、daily_returnsの集計を省略しました。")
        else:
            for item in holdings:
                raw = item.get("daily_returns")
                raw_dates = item.get("return_dates")
                if (
                    not isinstance(raw, list) or len(raw) < 2
                    or not isinstance(raw_dates, list)
                    or len(raw_dates) != len(raw)
                    or not all(isinstance(value, str) and value.strip() for value in raw_dates)
                    or len(set(raw_dates)) != len(raw_dates)
                ):
                    return_arrays = []
                    return_date_sequences = []
                    break
                array = np.asarray([_number(value) for value in raw], dtype=float)
                if not np.isfinite(array).all():
                    return_arrays = []
                    return_date_sequences = []
                    break
                return_arrays.append(array)
                return_date_sequences.append(tuple(raw_dates))

        return_metrics = {}
        dates_aligned = (
            bool(return_date_sequences)
            and len(set(return_date_sequences)) == 1
        )
        if return_arrays and dates_aligned and len({len(array) for array in return_arrays}) == 1:
            matrix = np.vstack(return_arrays)
            portfolio_returns = np.dot(weights, matrix)
            if len(portfolio_returns) >= 2:
                return_metrics = {
                    "annualized_volatility": float(np.std(portfolio_returns, ddof=1) * np.sqrt(252)),
                    "worst_daily_return": float(np.min(portfolio_returns)),
                    "best_daily_return": float(np.max(portfolio_returns)),
                    "return_observations": int(len(portfolio_returns)),
                    "return_dates": list(return_date_sequences[0]),
                    "correlation_matrix": {
                        symbols[i]: {
                            symbols[j]: float(np.corrcoef(matrix[i], matrix[j])[0, 1])
                            if np.std(matrix[i]) > 0 and np.std(matrix[j]) > 0 else None
                            for j in range(len(symbols))
                        }
                        for i in range(len(symbols))
                    },
                }
        else:
            risks.append("保有銘柄ごとのdaily_returnsに同一順序のreturn_datesが揃っていないため、相関・ポートフォリオ変動率は未算出です。")

        metrics = {
            **input_data_reliability(snapshot),
            "method_confidence": round(min(0.85, 0.35 + len(holdings) * 0.025), 4),
            "holding_count": len(holdings),
            "total_market_value": total_value,
            "weight_source": weight_source,
            "top_holding_weight": float(weights.max()),
            "top_5_weight": float(sum(item["weight"] for item in ranked[:5])),
            "hhi": hhi,
            "effective_holdings": effective_holdings,
            "holdings": ranked,
            "exposures": exposure_result,
            **return_metrics,
        }
        return AnalysisResult(
            department=self.name, symbol=request.symbol,
            signal=Signal.neutral, score=0.0,
            confidence=round(min(0.85, 0.35 + len(holdings) * 0.025), 4),
            summary=f"{len(holdings)}銘柄の保有構成と集中度を集計しました。方向性の売買シグナルではありません。",
            evidence=[
                f"上位1銘柄の構成比: {float(weights.max()):.2%}",
                f"上位5銘柄の構成比: {metrics['top_5_weight']:.2%}",
                f"実効保有銘柄数: {effective_holdings:.2f}",
            ],
            risks=risks, metrics=metrics,
            data_as_of=snapshot.data_as_of, source=snapshot.source,
            data_quality=snapshot.quality, data_status=snapshot.status,
            limitations=[
                "評価額・構成比は入力された保有明細の時点値であり、リアルタイム残高ではありません。",
                "daily_returnsを使う相関・変動率は、全銘柄で同じreturn_dates・順序・頻度・通貨に揃っている場合に限り有効です。",
                "異なる通貨の評価額は換算できないため、混在する入力は分析を停止します。",
                "税金、売買コスト、流動性、未接続の資産・負債は評価していません。",
                "本分析は構成把握であり、最適配分や売買推奨を生成しません。",
            ],
            methodology="market_valueまたはquantity×priceから構成比を算出。HHI=構成比平方和、実効保有銘柄数=1/HHI。全明細に同一のreturn_dates順序でdaily_returnsがある場合のみ加重リターンと相関を算出。",
        )
