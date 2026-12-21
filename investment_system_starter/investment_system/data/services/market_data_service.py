from datetime import date, datetime, time, timezone
from typing import Any

from sqlalchemy.orm import Session

from investment_system.data.providers.registry import get_provider
from investment_system.data.services.data_service import DataService


class MarketDataService:
    """外部取得した市場データを既存の共通データ基盤へ保存する。"""

    def __init__(self, session: Session):
        self.session = session
        self.data_service = DataService(session)

    def fetch_and_store(
        self,
        *,
        symbol: str,
        market: str,
        start: date,
        end: date,
        provider_name: str = "yahoo_finance",
        interval: str = "1d",
    ):
        if start >= end:
            raise ValueError("startはendより前の日付を指定してください。")
        if not symbol.strip():
            raise ValueError("symbolは必須です。")
        if interval != "1d":
            raise ValueError("現バージョンで取得できるintervalは1dのみです。")

        provider = get_provider(provider_name)
        records = provider.fetch_prices(
            symbol=symbol.strip(),
            start=start,
            end=end,
            interval=interval,
        )
        if not records:
            raise ValueError("データ提供元から有効な価格データが返されませんでした。")

        dates = [date.fromisoformat(row["date"]) for row in records]
        latest_date = max(dates)
        data_as_of = datetime.combine(latest_date, time.min, tzinfo=timezone.utc)
        fetched_at = datetime.now(timezone.utc)

        warnings = list(getattr(provider, "last_warnings", []))
        warnings.append(
            "Yahoo Financeの公開データをyfinance経由で取得。公式取引所データではなく、"
            "正確性・完全性・遅延の不存在を保証しません。"
        )
        quality = "medium"
        status = "partial" if len(warnings) > 1 else "available"

        saved = self.data_service.save_dataset(
            dataset="market",
            record={
                "symbol": symbol.strip(),
                "market": market,
                "timeframe": interval,
                "data_as_of": data_as_of,
                "fetched_at": fetched_at,
                "source": f"{provider_name}:yfinance",
                "quality": quality,
                "status": status,
                "payload": {
                    "records": records,
                    "provider": provider_name,
                    "interval": interval,
                    "adjustment": "unadjusted_ohlc_with_adjusted_close",
                },
                "warnings": warnings,
            },
        )
        return saved, len(records), warnings
