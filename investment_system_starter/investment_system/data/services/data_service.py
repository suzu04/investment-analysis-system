from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from investment_system.data.repositories.data_repository import (
    DataRepository,
)


SUPPORTED_DATASETS = {
    "market",
    "fundamental",
    "macro",
    "flow",
    "flows",
}

REQUIRED_FIELDS = {
    "source",
    "payload",
}


class DataService:
    """共通データの検証・保存・検索を担当する。"""

    def __init__(self, session: Session):
        self.session = session
        self.repository = DataRepository(session)

    def save_dataset(
        self,
        dataset: str,
        record: dict[str, Any],
    ):
        if dataset not in SUPPORTED_DATASETS:
            raise ValueError(
                f"Unsupported dataset: {dataset}"
            )

        missing = REQUIRED_FIELDS - record.keys()

        if missing:
            raise ValueError(
                f"Missing required fields: {sorted(missing)}"
            )

        if not isinstance(record["payload"], dict):
            raise ValueError(
                "payload must be a dictionary"
            )

        data = dict(record)

        data.setdefault("market", "unknown")
        data.setdefault("quality", "unavailable")
        data.setdefault("status", "available")
        data.setdefault("warnings", [])
        data.setdefault(
            "fetched_at",
            datetime.now(timezone.utc),
        )

        try:
            item = self.repository.save_dataset(
                dataset,
                data,
            )

            self.session.commit()
            self.session.refresh(item)

            return item

        except Exception:
            self.session.rollback()
            raise

    def search_dataset(
        self,
        dataset: str,
        symbol: str | None = None,
        market: str | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        source: str | None = None,
        limit: int = 100,
    ):
        if dataset not in SUPPORTED_DATASETS:
            raise ValueError(
                f"Unsupported dataset: {dataset}"
            )

        if start and end and start > end:
            raise ValueError(
                "start must be earlier than or equal to end"
            )

        return self.repository.search_dataset(
            dataset=dataset,
            symbol=symbol,
            market=market,
            start=start,
            end=end,
            source=source,
            limit=limit,
        )

    def register_source(
        self,
        source: dict[str, Any],
    ):
        if not source.get("source_name"):
            raise ValueError(
                "source_name is required"
            )

        try:
            item = self.repository.register_source(
                source
            )

            self.session.commit()
            self.session.refresh(item)

            return item

        except Exception:
            self.session.rollback()
            raise

    def list_sources(
        self,
        active_only: bool = False,
    ):
        return self.repository.list_sources(
            active_only=active_only
        )
