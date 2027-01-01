from __future__ import annotations

from datetime import datetime, timezone
import math
import re
from typing import Any

import requests


class BankOfJapanProvider:
    """日本銀行時系列統計APIのコードAPIアダプター。系列コードは利用者が指定する。"""

    name = "bank_of_japan"
    endpoint = "https://www.stat-search.boj.or.jp/api/v1/getDataCode"
    FREQUENCIES = {"M", "Q", "CY", "FY", "CH", "FH", "W", "D"}

    @staticmethod
    def _validate_period(value: str, frequency: str, field: str) -> str:
        patterns = {
            "M": r"^\d{6}$", "W": r"^\d{8}$", "D": r"^\d{8}$",
            "Q": r"^\d{4}0[1-4]$",
            "CY": r"^\d{4}$", "FY": r"^\d{4}$",
            "CH": r"^\d{4}0[1-2]$", "FH": r"^\d{4}0[1-2]$",
        }
        if not re.fullmatch(patterns[frequency], value):
            raise ValueError(f"{field}の形式がfrequency={frequency}に一致しません: {value}")
        return value

    @staticmethod
    def _period_date(period: str, frequency: str) -> str:
        if frequency == "M":
            return f"{period[:4]}-{period[4:6]}-01"
        if frequency in {"W", "D"}:
            return f"{period[:4]}-{period[4:6]}-{period[6:8]}"
        if frequency == "Q":
            month = (int(period[4:]) - 1) * 3 + 1
            return f"{period[:4]}-{month:02d}-01"
        if frequency in {"CH", "FH"}:
            month = 1 if period[4:] == "01" else 7
            return f"{period[:4]}-{month:02d}-01"
        return f"{period}-01-01"

    def fetch_metadata(self, *, db_name: str, timeout: int = 30) -> list[dict[str, Any]]:
        db_name = db_name.strip().upper()
        if not re.fullmatch(r"[A-Z0-9]{2,8}", db_name):
            raise ValueError("BOJのDB名は英数字2〜8文字で指定してください。")
        try:
            response = requests.get(
                "https://www.stat-search.boj.or.jp/api/v1/getMetadata",
                params={"format": "json", "lang": "jp", "db": db_name},
                timeout=timeout,
                headers={"Accept-Encoding": "gzip", "User-Agent": "investment-analysis-system/0.1"},
            )
            response.raise_for_status()
            data = response.json()
        except requests.RequestException as exc:
            raise RuntimeError(f"日本銀行メタデータAPIへの接続に失敗しました: {exc}") from exc
        except ValueError as exc:
            raise RuntimeError("日本銀行メタデータAPIの応答をJSONとして解析できませんでした。") from exc
        if not isinstance(data, dict) or data.get("STATUS") != 200:
            message = data.get("MESSAGE", "応答形式が不正です") if isinstance(data, dict) else "応答形式が不正です"
            raise ValueError(f"日本銀行メタデータAPIエラー: {message}")
        resultset = data.get("RESULTSET")
        if not isinstance(resultset, list):
            raise ValueError("日本銀行メタデータAPIにRESULTSETがありません。")
        return [
            {
                "series_code": item.get("SERIES_CODE"),
                "name": item.get("NAME_OF_TIME_SERIES_J"),
                "unit": item.get("UNIT_J"),
                "frequency": item.get("FREQUENCY"),
                "category": item.get("CATEGORY_J"),
                "start_period": item.get("START_OF_THE_TIME_SERIES"),
                "end_period": item.get("END_OF_THE_TIME_SERIES"),
                "last_update": item.get("LAST_UPDATE"),
                "notes": item.get("NOTES_J"),
            }
            for item in resultset if isinstance(item, dict) and item.get("SERIES_CODE")
        ]

    def fetch_series(
        self, *, db_name: str, series_codes: list[str], frequency: str,
        start_period: str, end_period: str, timeout: int = 30,
    ) -> dict[str, Any]:
        db_name = db_name.strip().upper()
        frequency = frequency.strip().upper()
        codes = [str(code).strip() for code in series_codes]
        if not re.fullmatch(r"[A-Z0-9]{2,8}", db_name):
            raise ValueError("BOJのDB名は英数字2〜8文字で指定してください。")
        if frequency not in self.FREQUENCIES:
            raise ValueError(f"未対応のfrequencyです: {frequency}")
        if not codes or len(codes) > 250 or any(not code for code in codes):
            raise ValueError("系列コードは1〜250件の空欄なしで指定してください。")
        if len(set(codes)) != len(codes):
            raise ValueError("系列コードが重複しています。")
        start = self._validate_period(start_period.strip(), frequency, "start_period")
        end = self._validate_period(end_period.strip(), frequency, "end_period")
        if start > end:
            raise ValueError("start_periodはend_period以前にしてください。")

        params = {
            "format": "json", "lang": "jp", "db": db_name,
            "code": ",".join(codes), "startDate": start, "endDate": end,
        }
        try:
            response = requests.get(
                self.endpoint, params=params, timeout=timeout,
                headers={"Accept-Encoding": "gzip", "User-Agent": "investment-analysis-system/0.1"},
            )
            response.raise_for_status()
            data = response.json()
        except requests.RequestException as exc:
            raise RuntimeError(f"日本銀行APIへの接続に失敗しました: {exc}") from exc
        except ValueError as exc:
            raise RuntimeError("日本銀行APIの応答をJSONとして解析できませんでした。") from exc

        if not isinstance(data, dict) or data.get("STATUS") != 200:
            message = data.get("MESSAGE", "応答形式が不正です") if isinstance(data, dict) else "応答形式が不正です"
            raise ValueError(f"日本銀行APIエラー: {message}")
        if data.get("NEXTPOSITION") not in (None, "", 0, "0"):
            raise ValueError("日本銀行APIの取得上限に達しました。期間または系列数を絞ってください。")

        resultset = data.get("RESULTSET")
        if not isinstance(resultset, list):
            raise ValueError("日本銀行APIにRESULTSETがありません。")
        records = []
        series_metadata = []
        for series in resultset:
            if not isinstance(series, dict):
                continue
            values = series.get("VALUES") or {}
            dates = values.get("SURVEY_DATES") or []
            numbers = values.get("VALUES") or []
            if len(dates) != len(numbers):
                raise ValueError("日本銀行APIの観測日と値の件数が一致しません。")
            code = str(series.get("SERIES_CODE", ""))
            series_metadata.append({
                "series_code": code,
                "name": series.get("NAME_OF_TIME_SERIES_J"),
                "unit": series.get("UNIT_J"),
                "frequency": series.get("FREQUENCY"),
                "category": series.get("CATEGORY_J"),
                "last_update": series.get("LAST_UPDATE"),
            })
            for period, raw_value in zip(dates, numbers):
                if raw_value is None or str(raw_value).strip().lower() in {"", "null"}:
                    continue
                try:
                    value = float(raw_value)
                except (TypeError, ValueError, OverflowError):
                    continue
                if not math.isfinite(value):
                    continue
                period = str(period)
                records.append({
                    "date": self._period_date(period, frequency),
                    "period": period,
                    "value": value,
                    "series_code": code,
                    "series_name": series.get("NAME_OF_TIME_SERIES_J"),
                    "unit": series.get("UNIT_J"),
                    "frequency": series.get("FREQUENCY"),
                })
        if not records:
            raise ValueError("指定した系列コード・期間に有効な観測値がありません。")
        records.sort(key=lambda row: (row["date"], row["series_code"]))
        latest = max(row["date"] for row in records)
        return {
            "records": records,
            "series": series_metadata,
            "data_as_of": datetime.fromisoformat(latest).replace(tzinfo=timezone.utc),
            "api_date": data.get("DATE"),
            "warnings": [
                "日本銀行の公表統計です。系列名・単位・頻度・改定履歴を確認してください。",
                "系列コードは利用者指定です。複数系列の単位や定義が異なる場合、同一指標として合算・比較しないでください。",
            ],
        }
