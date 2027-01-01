from datetime import datetime, timezone

from sqlalchemy.orm import Session

from investment_system.data.providers.bank_of_japan import BankOfJapanProvider
from investment_system.data.services.data_service import DataService


BOJ_SOURCE = "bank_of_japan:timeseries_api"


class MacroDataService:
    """BOJ各統計DBの最新スナップショットを束ね、共通マクロデータとして保存する。"""

    def __init__(self, session: Session):
        self.session = session
        self.data_service = DataService(session)

    def fetch_and_store(
        self, *, db_name: str, series_codes: list[str], frequency: str,
        start_period: str, end_period: str,
    ):
        provider = BankOfJapanProvider()
        normalized_db = db_name.upper()
        fetched = provider.fetch_series(
            db_name=normalized_db, series_codes=series_codes, frequency=frequency,
            start_period=start_period, end_period=end_period,
        )

        # DB単位で直近スナップショットを維持する。同一DBを再取得した場合は
        # そのDBだけを新しい取得結果に置き換え、他DBの系列は残す。
        existing = self.data_service.search_dataset(
            dataset="macro", symbol=None, source=BOJ_SOURCE, limit=1000,
        )
        latest_by_db = {}
        for item in existing:
            payload = item.payload if isinstance(item.payload, dict) else {}
            # 統合済みスナップショットはDBごとの子ペイロードから最新値を復元する。
            nested = payload.get("db_snapshots")
            if isinstance(nested, dict) and nested:
                candidates = nested.items()
            else:
                candidates = [(payload.get("db_name"), payload)]
            for candidate_db, candidate_payload in candidates:
                existing_db = str(candidate_db or "").upper()
                if (
                    existing_db and existing_db != normalized_db
                    and isinstance(candidate_payload, dict)
                ):
                    latest_by_db.setdefault(existing_db, (item, candidate_payload))

        db_payloads = {}
        for existing_db, (item, payload) in latest_by_db.items():
            old_records = payload.get("records", [])
            if not isinstance(old_records, list):
                continue
            tagged = []
            for row in old_records:
                if isinstance(row, dict):
                    tagged.append({**row, "db_name": existing_db})
            db_payloads[existing_db] = {
                "records": tagged,
                "series": [
                    {**series, "db_name": existing_db}
                    for series in payload.get("series", [])
                    if isinstance(series, dict)
                ],
                "frequency": payload.get("frequency"),
                "api_date": payload.get("api_date"),
            }

        current_records = [
            {**row, "db_name": normalized_db}
            for row in fetched["records"]
        ]
        db_payloads[normalized_db] = {
            "records": current_records,
            "series": [
                {**series, "db_name": normalized_db}
                for series in fetched["series"]
            ],
            "frequency": frequency.upper(),
            "api_date": fetched["api_date"],
        }

        # 同じDB・系列・観測日の再取得は新しい値で置換する。
        merged_by_key = {}
        merged_series = {}
        for source_db, payload in db_payloads.items():
            for row in payload["records"]:
                key = (
                    source_db,
                    str(row.get("series_code") or ""),
                    str(row.get("date") or row.get("period") or ""),
                )
                merged_by_key[key] = row
            for series in payload["series"]:
                key = (source_db, str(series.get("series_code") or ""))
                merged_series[key] = series

        merged_records = sorted(
            merged_by_key.values(),
            key=lambda row: (
                str(row.get("date") or ""),
                str(row.get("db_name") or ""),
                str(row.get("series_code") or ""),
            ),
        )
        merged_series_list = sorted(
            merged_series.values(),
            key=lambda row: (row.get("db_name", ""), row.get("series_code", "")),
        )
        dates = [str(row.get("date")) for row in merged_records if row.get("date")]
        latest_date = max(dates) if dates else fetched["data_as_of"].date().isoformat()
        data_as_of = datetime.fromisoformat(latest_date).replace(tzinfo=timezone.utc)
        frequencies = {str(item.get("frequency") or "").upper() for item in db_payloads.values()}
        timeframe = next(iter(frequencies)) if len(frequencies) == 1 else "MIXED"
        warnings = list(dict.fromkeys(
            [warning for warning in fetched["warnings"]]
            + [
                "複数の日本銀行統計DBを統合しています。観測頻度・単位・定義は系列ごとに異なり、同じ期間の値として一律比較しません。"
            ]
        ))

        saved = self.data_service.save_dataset(
            dataset="macro",
            record={
                "symbol": None,
                "market": "JP",
                "timeframe": timeframe,
                "data_as_of": data_as_of,
                "fetched_at": datetime.now(timezone.utc),
                "source": BOJ_SOURCE,
                "quality": "high",
                "status": "available",
                "unit": "series_specific",
                "currency": None,
                "timezone_name": "Asia/Tokyo",
                "payload": {
                    "records": merged_records,
                    "series": merged_series_list,
                    "db_snapshots": db_payloads,
                    "db_names": sorted(db_payloads),
                    "provider": provider.name,
                    "api_date": fetched["api_date"],
                },
                "warnings": warnings,
            },
        )
        return saved, warnings
