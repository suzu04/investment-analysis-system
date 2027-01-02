from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from investment_system.data.repositories.data_repository import (
    DataRepository,
)
from investment_system.data.models import DatasetSnapshotRecord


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

            # 既存の用途別テーブルと共通スナップショットを同一トランザクションで保存する。
            dataset_type = "flow" if dataset == "flows" else dataset
            payload = data["payload"]
            records = payload.get("records", []) if isinstance(payload, dict) else []
            coverage = {}
            if isinstance(records, list) and records:
                first = records[0]
                last = records[-1]
                if isinstance(first, dict) and isinstance(last, dict):
                    coverage = {
                        "start": first.get("date") or first.get("period") or first.get("timestamp"),
                        "end": last.get("date") or last.get("period") or last.get("timestamp"),
                        "records": len(records),
                    }
            shared = DatasetSnapshotRecord(
                dataset_type=dataset_type,
                subject=data.get("symbol"),
                provider=str(data["source"]),
                data_as_of=data.get("data_as_of"),
                fetched_at=data["fetched_at"],
                quality=data["quality"],
                status=data["status"],
                unit=data.get("unit"),
                currency=data.get("currency"),
                # 未指定のタイムゾーンをUTCと推定せず、不明のまま保持する。
                timezone_name=data.get("timezone_name"),
                market=data.get("market") or "unknown",
                timeframe=data.get("timeframe"),
                coverage=coverage,
                payload=payload,
                warnings=data["warnings"],
                schema_version="1.1",
            )
            self.session.add(shared)
            self.session.flush()
            item.shared_dataset_id = shared.id
            self.session.commit()
            self.session.refresh(item)
            self.session.refresh(shared)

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
