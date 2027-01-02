from datetime import date
from typing import Any

import pandas as pd


class YahooFinanceProvider:
    """yfinance経由でYahoo Financeの日足価格データを取得する。

    Yahoo Financeの公開APIを利用する非公式アダプター。
    個人の調査・検証用途を想定し、取引所公式データとして扱わない。
    """

    name = "yahoo_finance"

    def fetch_prices(
        self,
        symbol: str,
        start: date,
        end: date,
        interval: str = "1d",
    ) -> list[dict[str, Any]]:
        if interval != "1d":
            raise ValueError("現バージョンで取得できるintervalは1dのみです。")

        try:
            import yfinance as yf
        except ImportError as exc:
            raise RuntimeError(
                "yfinanceが未インストールです。requirements.txtから依存関係をインストールしてください。"
            ) from exc

        try:
            frame = yf.Ticker(symbol).history(
                start=start.isoformat(),
                end=end.isoformat(),
                interval=interval,
                auto_adjust=False,
                actions=False,
                raise_errors=True,
            )
        except Exception as exc:
            raise RuntimeError(f"Yahoo Financeからの取得に失敗しました: {exc}") from exc

        if frame is None or frame.empty:
            raise ValueError(
                f"価格データがありません。銘柄コード・期間を確認してください: {symbol}"
            )

        rows: list[dict[str, Any]] = []
        dropped = 0
        for timestamp, row in frame.iterrows():
            required = ("Open", "High", "Low", "Close")
            if any(pd.isna(row.get(column)) for column in required):
                dropped += 1
                continue

            trading_date = pd.Timestamp(timestamp).date().isoformat()

            def optional_number(column: str):
                value = row.get(column)
                if value is None or pd.isna(value):
                    return None
                return float(value)

            volume = optional_number("Volume")
            rows.append({
                "date": trading_date,
                "open": optional_number("Open"),
                "high": optional_number("High"),
                "low": optional_number("Low"),
                "close": optional_number("Close"),
                "adjusted_close": optional_number("Adj Close"),
                "volume": int(volume) if volume is not None else None,
            })

        if not rows:
            raise ValueError(
                f"有効な価格データがありません。取得元の応答を確認してください: {symbol}"
            )

        rows.sort(key=lambda item: item["date"])
        if dropped:
            # 呼び出し側で品質警告として扱えるように例外ではなく属性に保持する。
            self.last_warnings = [f"OHLC欠損により{dropped}行を除外しました。"]
        else:
            self.last_warnings = []
        return rows
