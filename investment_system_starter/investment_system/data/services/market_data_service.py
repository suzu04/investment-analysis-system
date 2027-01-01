from datetime import date, datetime, time, timezone
import math
from typing import Any

from sqlalchemy.orm import Session

from investment_system.data.providers.registry import get_provider
from investment_system.data.services.data_service import DataService


class MarketDataService:
    """外部取得した市場データを検証し、既存の共通データ基盤へ保存する。"""

    def __init__(self, session: Session):
        self.session = session
        self.data_service = DataService(session)

    @staticmethod
    def _validate_records(
        records: list[dict[str, Any]],
        start: date,
        end: date,
    ) -> tuple[list[dict[str, Any]], list[str]]:
        """OHLCVを共通形式に整え、不正行・期間外行を保存対象から除外する。"""
        by_date: dict[str, dict[str, Any]] = {}
        invalid_count = 0
        out_of_range_count = 0
        duplicate_count = 0
        conflicting_duplicate_dates: set[str] = set()

        for row in records:
            if not isinstance(row, dict):
                invalid_count += 1
                continue

            try:
                trading_date = date.fromisoformat(str(row["date"]))
                if not start <= trading_date < end:
                    out_of_range_count += 1
                    continue

                if any(isinstance(row.get(key), bool) for key in ("open", "high", "low", "close")):
                    raise ValueError("OHLC values cannot be boolean")
                prices = {
                    key: float(row[key])
                    for key in ("open", "high", "low", "close")
                }
                if any(not math.isfinite(value) or value <= 0 for value in prices.values()):
                    raise ValueError("OHLC must be finite positive numbers")

                open_price = prices["open"]
                high_price = prices["high"]
                low_price = prices["low"]
                close_price = prices["close"]
                if high_price < max(open_price, low_price, close_price):
                    raise ValueError("high is below another OHLC value")
                if low_price > min(open_price, high_price, close_price):
                    raise ValueError("low is above another OHLC value")

                adjusted_close = row.get("adjusted_close")
                if adjusted_close is not None:
                    if isinstance(adjusted_close, bool):
                        raise ValueError("adjusted_close cannot be boolean")
                    adjusted_close = float(adjusted_close)
                    if not math.isfinite(adjusted_close) or adjusted_close <= 0:
                        raise ValueError("adjusted_close must be positive when provided")

                volume = row.get("volume")
                if volume is not None:
                    if isinstance(volume, bool):
                        raise ValueError("volume cannot be boolean")
                    volume_number = float(volume)
                    if not math.isfinite(volume_number) or volume_number < 0:
                        raise ValueError("volume must be a non-negative number")
                    if not volume_number.is_integer():
                        raise ValueError("volume must be a whole number")
                    volume = int(volume_number)

                normalized = {
                    "date": trading_date.isoformat(),
                    "open": open_price,
                    "high": high_price,
                    "low": low_price,
                    "close": close_price,
                    "adjusted_close": adjusted_close,
                    "volume": volume,
                }
            except (KeyError, TypeError, ValueError, OverflowError):
                invalid_count += 1
                continue

            key = normalized["date"]
            if key in conflicting_duplicate_dates:
                duplicate_count += 1
                continue
            if key in by_date:
                duplicate_count += 1
                if by_date[key] != normalized:
                    # 同一日付で値が食い違う場合、受信順で勝者を決めず当該日を除外する。
                    conflicting_duplicate_dates.add(key)
                    del by_date[key]
                # 完全一致の重複は先に受信した同一レコードへ集約する。
                continue
            by_date[key] = normalized

        validated = [by_date[key] for key in sorted(by_date)]
        warnings = []
        if invalid_count:
            warnings.append(f"OHLCV形式・価格整合性の検証で{invalid_count}行を除外しました。")
        if out_of_range_count:
            warnings.append(f"指定期間外のデータを{out_of_range_count}行除外しました。")
        if duplicate_count:
            warnings.append(f"同一日付の重複データ{duplicate_count}行を検出しました。")
        if conflicting_duplicate_dates:
            warnings.append(
                f"内容が競合する同一日付データ{len(conflicting_duplicate_dates)}日分を除外しました。"
            )
        return validated, warnings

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
        fetched_records = provider.fetch_prices(
            symbol=symbol.strip(),
            start=start,
            end=end,
            interval=interval,
        )
        records, validation_warnings = self._validate_records(
            fetched_records, start, end
        )
        if not records:
            raise ValueError("検証後に有効な価格データが残りませんでした。")

        dates = [date.fromisoformat(row["date"]) for row in records]
        latest_date = max(dates)
        data_as_of = datetime.combine(latest_date, time.min, tzinfo=timezone.utc)
        fetched_at = datetime.now(timezone.utc)

        warnings = list(getattr(provider, "last_warnings", []))
        warnings.extend(validation_warnings)
        warnings.append(
            "Yahoo Financeの公開データをyfinance経由で取得。公式取引所データではなく、"
            "正確性・完全性・遅延の不存在を保証しません。"
        )
        quality = "medium"
        status = "partial" if validation_warnings or getattr(provider, "last_warnings", []) else "available"

        payload = {
            "records": records,
            "provider": provider_name,
            "interval": interval,
            "adjustment": "unadjusted_ohlc_with_adjusted_close",
        }
        source_name = f"{provider_name}:yfinance"
        saved = self.data_service.save_dataset(
            dataset="market",
            record={
                "symbol": symbol.strip(),
                "market": market,
                "timeframe": interval,
                "data_as_of": data_as_of,
                "fetched_at": fetched_at,
                "source": source_name,
                "quality": quality,
                "status": status,
                "payload": payload,
                "warnings": warnings,
            },
        )

        return saved, len(records), warnings
