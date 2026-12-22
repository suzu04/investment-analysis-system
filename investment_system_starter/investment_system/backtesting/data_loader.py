"""共通DB基盤からバックテスト用の日足OHLCVを読み込む。"""
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy.orm import Session
from investment_system.data.services.data_service import DataService


@dataclass
class BacktestPriceData:
    symbol: str
    records: list[dict[str, Any]]
    source: str
    quality: str
    status: str
    warnings: list[str]
    data_as_of: date | None


class BacktestDataLoader:
    """最新の市場データsnapshotを読み、指定期間の価格行を返す。"""

    def __init__(self, session: Session):
        self.service = DataService(session)

    def load(self, symbol: str, start: date, end: date) -> BacktestPriceData:
        if not symbol or not symbol.strip():
            raise ValueError("symbol is required")
        if start > end:
            raise ValueError("start must be on or before end")
        snapshots = self.service.search_dataset("market", symbol=symbol.strip(), limit=1000)
        if not snapshots:
            raise LookupError(f"market data not found: {symbol}")
        snapshot = snapshots[0]
        payload = snapshot.payload if isinstance(snapshot.payload, dict) else {}
        source_rows = payload.get("records", [])
        if not isinstance(source_rows, list):
            raise ValueError("market snapshot records must be a list")
        selected = []
        for row in source_rows:
            if not isinstance(row, dict) or "date" not in row:
                continue
            try:
                day = date.fromisoformat(str(row["date"])[:10])
                if start <= day <= end:
                    normalized = dict(row)
                    normalized["date"] = day.isoformat()
                    for key in ("open", "close"):
                        normalized[key] = float(normalized[key])
                    selected.append(normalized)
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
        selected.sort(key=lambda row: row["date"])
        if not selected:
            raise LookupError(f"no market records in requested range: {symbol}")
        return BacktestPriceData(
            symbol=symbol.strip(), records=selected, source=snapshot.source,
            quality=snapshot.quality, status=snapshot.status,
            warnings=list(snapshot.warnings or []),
            data_as_of=snapshot.data_as_of.date() if snapshot.data_as_of else None,
        )
