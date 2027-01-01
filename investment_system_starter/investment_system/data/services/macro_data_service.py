from datetime import datetime, timezone

from sqlalchemy.orm import Session

from investment_system.data.providers.bank_of_japan import BankOfJapanProvider
from investment_system.data.services.data_service import DataService


class MacroDataService:
    """BOJマクロ時系列を共通スナップショット基盤へ保存する。"""

    def __init__(self, session: Session):
        self.session = session
        self.data_service = DataService(session)

    def fetch_and_store(
        self, *, db_name: str, series_codes: list[str], frequency: str,
        start_period: str, end_period: str,
    ):
        provider = BankOfJapanProvider()
        fetched = provider.fetch_series(
            db_name=db_name, series_codes=series_codes, frequency=frequency,
            start_period=start_period, end_period=end_period,
        )
        records = fetched["records"]
        saved = self.data_service.save_dataset(
            dataset="macro",
            record={
                "symbol": None,
                "market": "JP",
                "timeframe": frequency.upper(),
                "data_as_of": fetched["data_as_of"],
                "fetched_at": datetime.now(timezone.utc),
                "source": "bank_of_japan:timeseries_api",
                "quality": "high",
                "status": "available",
                "unit": "series_specific",
                "currency": None,
                "timezone_name": "Asia/Tokyo",
                "payload": {
                    "records": records,
                    "series": fetched["series"],
                    "db_name": db_name.upper(),
                    "frequency": frequency.upper(),
                    "provider": provider.name,
                    "api_date": fetched["api_date"],
                },
                "warnings": fetched["warnings"],
            },
        )
        return saved, fetched["warnings"]
