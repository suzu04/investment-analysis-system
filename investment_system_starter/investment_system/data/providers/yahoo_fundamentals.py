from datetime import datetime, timezone
import math
from typing import Any


class YahooFinanceFundamentalProvider:
    """yfinanceから取得できる企業財務・バリュエーション項目を共通形式へ変換する。

    Yahoo Financeの非公式公開データを使うベストエフォート型アダプター。
    欠損項目は推測・補完せず、warningsに記録する。
    """

    name = "yahoo_finance"

    @staticmethod
    def _as_date(value: Any) -> str | None:
        if value is None:
            return None
        try:
            timestamp = float(value)
            if not math.isfinite(timestamp) or timestamp <= 0:
                return None
            return datetime.fromtimestamp(timestamp, tz=timezone.utc).date().isoformat()
        except (TypeError, ValueError, OverflowError, OSError):
            return None

    def fetch_fundamentals(self, symbol: str) -> dict[str, Any]:
        normalized_symbol = str(symbol).strip()
        if not normalized_symbol:
            raise ValueError("symbolは必須です。")

        try:
            import yfinance as yf
        except ImportError as exc:
            raise RuntimeError(
                "yfinanceが未インストールです。requirements.txtから依存関係をインストールしてください。"
            ) from exc

        try:
            info = yf.Ticker(normalized_symbol).info
        except Exception as exc:
            raise RuntimeError(f"Yahoo Financeから財務データを取得できませんでした: {exc}") from exc

        if not isinstance(info, dict) or not info:
            raise ValueError(f"財務データがありません。銘柄コードを確認してください: {normalized_symbol}")

        field_map = {
            "revenue_growth": ("revenueGrowth", 1.0),
            "earnings_growth": ("earningsGrowth", 1.0),
            "roe": ("returnOnEquity", 1.0),
            "pe": ("trailingPE", 1.0),
            "pb": ("priceToBook", 1.0),
            # Yahoo FinanceのdebtToEquityはパーセント値のため、
            # 共通契約の比率（80% = 0.8）へ変換する。
            "debt_to_equity": ("debtToEquity", 0.01),
        }

        record: dict[str, Any] = {"symbol": normalized_symbol}
        warnings: list[str] = []
        missing_metrics: list[str] = []
        for target, (source, multiplier) in field_map.items():
            value = info.get(source)
            try:
                number = float(value)
            except (TypeError, ValueError, OverflowError):
                warnings.append(f"{source}が未提供または数値ではないため、{target}を未登録にしました。")
                missing_metrics.append(target)
                continue
            if not math.isfinite(number):
                warnings.append(f"{source}が有限値ではないため、{target}を未登録にしました。")
                missing_metrics.append(target)
                continue
            record[target] = number * multiplier

        period_end = (
            self._as_date(info.get("mostRecentQuarter"))
            or self._as_date(info.get("lastFiscalYearEnd"))
        )
        if period_end:
            record["date"] = period_end
            record["financial_period_end"] = period_end
        else:
            warnings.append("財務データの基準期末日を取得できませんでした。")

        valuation_date = self._as_date(info.get("regularMarketTime"))
        if valuation_date:
            record["valuation_as_of"] = valuation_date
        else:
            warnings.append("バリュエーション指標の市場観測日を取得できませんでした。")

        if not any(key in record for key in field_map):
            raise ValueError(
                f"分析に利用できる財務・バリュエーション項目がありません: {normalized_symbol}"
            )

        warnings.append(
            "Yahoo Financeの非公式公開データをyfinance経由で取得。"
            "財務項目の定義・更新時点・完全性は提供元の仕様を確認してください。"
        )
        if "debt_to_equity" in record:
            warnings.append("debtToEquityはYahoo Financeのパーセント値を100で割り、比率へ正規化しました。")

        data_as_of = (
            datetime.fromisoformat(period_end).replace(tzinfo=timezone.utc)
            if period_end else None
        )
        is_partial = bool(
            missing_metrics
            or not period_end
            or (("pe" in record or "pb" in record) and not valuation_date)
        )
        return {
            "record": record,
            "data_as_of": data_as_of,
            "currency": info.get("financialCurrency") or info.get("currency"),
            "warnings": warnings,
            "is_partial": is_partial,
        }
