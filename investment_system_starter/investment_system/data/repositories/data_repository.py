from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from investment_system.data.models import (
    DataSourceRecord,
    MarketDataRecord,
    FundamentalDataRecord,
    MacroDataRecord,
    FlowDataRecord,
)


DATASET_MODELS = {
    "market": MarketDataRecord,
    "fundamental": FundamentalDataRecord,
    "macro": MacroDataRecord,
    "flow": FlowDataRecord,
    "flows": FlowDataRecord,
}


class DataRepository:
    """共通データ基盤のDBアクセス層。"""

    def __init__(self, session: Session):
        self.session = session

    def save_dataset(
        self,
        dataset: str,
        record: dict[str, Any],
    ):
        model = DATASET_MODELS.get(dataset)

        if model is None:
            raise ValueError(
                f"Unsupported dataset: {dataset}"
            )

        item = model(**record)
        self.session.add(item)
        self.session.flush()

        return item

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
        model = DATASET_MODELS.get(dataset)

        if model is None:
            raise ValueError(
                f"Unsupported dataset: {dataset}"
            )

        stmt = select(model)

        if symbol:
            stmt = stmt.where(model.symbol == symbol)

        if market:
            stmt = stmt.where(model.market == market)

        if source:
            stmt = stmt.where(model.source == source)

        if start:
            stmt = stmt.where(model.data_as_of >= start)

        if end:
            stmt = stmt.where(model.data_as_of <= end)

        # 同じ data_as_of のスナップショットが複数ある場合は、
        # 取得日時が新しいものを優先する。id は同時刻の順序を安定させる。
        stmt = (
            stmt
            .order_by(
                model.data_as_of.desc(),
                model.fetched_at.desc(),
                model.id.desc(),
            )
            .limit(max(1, min(limit, 1000)))
        )

        return list(self.session.scalars(stmt).all())

    def register_source(
        self,
        source: dict[str, Any],
    ):
        existing = self.session.scalar(
            select(DataSourceRecord).where(
                DataSourceRecord.source_name
                == source["source_name"]
            )
        )

        if existing:
            for key, value in source.items():
                setattr(existing, key, value)

            self.session.flush()
            return existing

        item = DataSourceRecord(**source)
        self.session.add(item)
        self.session.flush()

        return item

    def list_sources(
        self,
        active_only: bool = False,
    ):
        stmt = select(DataSourceRecord)

        if active_only:
            stmt = stmt.where(
                DataSourceRecord.is_active.is_(True)
            )

        stmt = stmt.order_by(
            DataSourceRecord.source_name
        )

        return list(self.session.scalars(stmt).all())
