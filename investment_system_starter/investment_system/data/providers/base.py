from datetime import date
from typing import Protocol, Any


class MarketDataProvider(Protocol):
    """株価データ提供元の共通インターフェース。"""

    name: str

    def fetch_prices(
        self,
        symbol: str,
        start: date,
        end: date,
        interval: str = "1d",
    ) -> list[dict[str, Any]]:
        """start以上、end未満の価格データを共通形式で返す。"""
        ...
