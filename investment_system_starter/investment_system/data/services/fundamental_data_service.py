from datetime import datetime, timezone

from sqlalchemy.orm import Session

from investment_system.data.providers.registry import get_fundamental_provider
from investment_system.data.services.data_service import DataService


class FundamentalDataService:
    """企業財務データを取得し、既存の共通スナップショット基盤へ保存する。"""

    def __init__(self, session: Session):
        self.session = session
        self.data_service = DataService(session)

    def fetch_and_store(self, *, symbol: str, market: str, provider_name: str = "yahoo_finance"):
        if not symbol.strip():
            raise ValueError("symbolは必須です。")

        provider = get_fundamental_provider(provider_name)
        fetched = provider.fetch_fundamentals(symbol.strip())
        record = fetched.get("record")
        if not isinstance(record, dict) or not record:
            raise ValueError("財務データ提供元から有効なレコードを取得できませんでした。")

        warnings = list(fetched.get("warnings") or [])
        status = "partial" if fetched.get("is_partial", False) else "available"
        saved = self.data_service.save_dataset(
            dataset="fundamental",
            record={
                "symbol": symbol.strip(),
                "market": market,
                "timeframe": "latest",
                "data_as_of": fetched.get("data_as_of"),
                "fetched_at": datetime.now(timezone.utc),
                "source": f"{provider_name}:fundamental",
                "quality": "medium",
                "status": status,
                "unit": "mixed_ratio_and_multiple",
                "currency": fetched.get("currency"),
                "timezone_name": "UTC",
                "payload": {"records": [record], "provider": provider_name},
                "warnings": warnings,
            },
        )
        return saved, warnings
