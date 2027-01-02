"""共通DB基盤からバックテスト用の日足OHLCVを読み込む。"""
from dataclasses import dataclass
from datetime import date, datetime
import math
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
    latest_status: str
    warnings: list[str]
    data_as_of: date | None


class BacktestDataLoader:
    """保存済みsnapshotを統合し、期間内の検証可能な価格行を返す。"""

    def __init__(self, session: Session):
        self.service = DataService(session)

    def load(self, symbol: str, start: date, end: date) -> BacktestPriceData:
        if not isinstance(symbol, str) or not symbol.strip():
            raise ValueError("symbol is required")
        if start > end:
            raise ValueError("start must be on or before end")
        snapshots = self.service.search_dataset(
            "market", symbol=symbol.strip(), limit=1000
        )
        if not snapshots:
            raise LookupError(f"market data not found: {symbol}")
        snapshots = [
            snapshot for snapshot in snapshots
            if snapshot.timeframe == "1d"
        ]
        if not snapshots:
            raise LookupError(f"daily market data not found: {symbol}")

        # Repositoryは最新snapshot順で返す。各日付は最初に見つかった
        # （取得日時が最も新しい）行を採用し、古いsnapshotから履歴を補完。
        by_date: dict[date, dict[str, Any]] = {}
        invalid_count = 0
        duplicate_count = 0
        contributing_snapshot_ids = set()
        for snapshot in snapshots:
            payload = snapshot.payload if isinstance(snapshot.payload, dict) else {}
            source_rows = payload.get("records", [])
            if not isinstance(source_rows, list):
                invalid_count += 1
                continue
            for row in source_rows:
                if not isinstance(row, dict) or "date" not in row:
                    invalid_count += 1
                    continue
                try:
                    raw_date = row["date"]
                    if isinstance(raw_date, datetime):
                        day = raw_date.date()
                    elif isinstance(raw_date, date):
                        day = raw_date
                    elif isinstance(raw_date, str):
                        try:
                            day = date.fromisoformat(raw_date)
                        except ValueError:
                            day = datetime.fromisoformat(
                                raw_date.replace("Z", "+00:00")
                            ).date()
                    else:
                        raise ValueError("date must be an ISO date or datetime")
                    if not start <= day <= end:
                        continue
                    if snapshot.data_as_of and day > snapshot.data_as_of.date():
                        invalid_count += 1
                        continue
                    normalized = dict(row)
                    normalized["date"] = day.isoformat()
                    for key in ("open", "close"):
                        value = normalized.get(key)
                        if isinstance(value, bool):
                            raise ValueError(f"{key} is boolean")
                        value = float(value)
                        if not math.isfinite(value) or value <= 0:
                            raise ValueError(f"{key} must be positive and finite")
                        normalized[key] = value
                    for key in ("high", "low", "adjusted_close"):
                        if normalized.get(key) is not None:
                            if isinstance(normalized[key], bool):
                                raise ValueError(f"{key} is boolean")
                            value = float(normalized[key])
                            if not math.isfinite(value) or value <= 0:
                                raise ValueError(f"{key} must be positive and finite")
                            normalized[key] = value
                    if "volume" in normalized and normalized["volume"] is not None:
                        volume = normalized["volume"]
                        if isinstance(volume, bool):
                            raise ValueError("volume is boolean")
                        volume = float(volume)
                        if not math.isfinite(volume) or volume < 0 or not volume.is_integer():
                            raise ValueError("volume must be a non-negative whole number")
                        normalized["volume"] = int(volume)
                    high = normalized.get("high")
                    low = normalized.get("low")
                    if high is not None and high < max(normalized["open"], normalized["close"]):
                        raise ValueError("high is below open or close")
                    if low is not None and low > min(normalized["open"], normalized["close"]):
                        raise ValueError("low is above open or close")
                    if high is not None and low is not None and high < low:
                        raise ValueError("high is below low")
                except (KeyError, TypeError, ValueError, OverflowError):
                    invalid_count += 1
                    continue
                if day in by_date:
                    duplicate_count += 1
                    continue
                by_date[day] = normalized
                contributing_snapshot_ids.add(snapshot.id)

        selected = [by_date[day] for day in sorted(by_date)]
        if not selected:
            raise LookupError(f"no valid market records in requested range: {symbol}")

        quality_rank = {"high": 0, "medium": 1, "low": 2, "unavailable": 3}
        status_rank = {"available": 0, "partial": 1, "stale": 2, "unavailable": 3}
        contributing_snapshots = [
            snapshot for snapshot in snapshots
            if snapshot.id in contributing_snapshot_ids
        ]
        quality = max(
            (snapshot.quality for snapshot in contributing_snapshots),
            key=lambda value: quality_rank.get(value, 3),
        )
        status = max(
            (snapshot.status for snapshot in contributing_snapshots),
            key=lambda value: status_rank.get(value, 3),
        )
        warnings = []
        for snapshot in contributing_snapshots:
            for warning in snapshot.warnings or []:
                if warning not in warnings:
                    warnings.append(warning)
        if len(contributing_snapshots) > 1:
            warnings.append(
                f"履歴の連続性を補うため{len(contributing_snapshots)}件の市場snapshotを統合しました。"
            )
        if invalid_count:
            warnings.append(f"不正なOHLCV行{invalid_count}件を除外しました。")
        if duplicate_count:
            warnings.append(
                f"複数snapshot間の日付重複{duplicate_count}件は最新取得snapshotを優先しました。"
            )
        if start != date.min and selected[0]["date"] > start.isoformat():
            warnings.append(
                f"要求開始日{start.isoformat()}より前の価格履歴がなく、"
                f"{selected[0]['date']}から検証します。"
            )
        if end != date.max and selected[-1]["date"] < end.isoformat():
            warnings.append(
                f"要求終了日{end.isoformat()}までの価格履歴がなく、"
                f"{selected[-1]['date']}までを検証します。"
            )

        latest_snapshot = contributing_snapshots[0]
        return BacktestPriceData(
            symbol=symbol.strip(), records=selected, source=latest_snapshot.source,
            quality=quality, status=status,
            latest_status=latest_snapshot.status,
            warnings=warnings,
            data_as_of=latest_snapshot.data_as_of.date() if latest_snapshot.data_as_of else None,
        )
