from datetime import date, datetime, time, timedelta, timezone
import hashlib
import math
from urllib.parse import urljoin, urlsplit
import re

import requests
from sqlalchemy import select

from investment_system.data.models import FlowDataRecord
from investment_system.data.services.data_service import DataService


JPX_SOURCE = "jpx:investor_type_weekly"
JPX_WEEKLY_PAGE = "https://www.jpx.co.jp/markets/statistics-equities/investor-type/index.html"
JPX_WEEKLY_XLSX_RE = re.compile(r"stock_1_w_\d{8}_\d{8}\.xlsx$", re.IGNORECASE)
MAX_JPX_WORKBOOK_BYTES = 25 * 1024 * 1024
SUPPORTED_MARKET_SEGMENTS = {
    "TSE_PRIME",
    "TSE_STANDARD",
    "TSE_GROWTH",
    "TOKYO_NAGOYA",
}
SUPPORTED_FLOW_UNITS = {
    "jpy",
    "thousand_jpy",
    "million_jpy",
    "hundred_million_jpy",
}


class JpxFlowDataService:
    """JPX週次投資部門別統計を市場全体の共通フローとして保存する。"""

    def __init__(self, session):
        self.session = session
        self.data_service = DataService(session)


    @staticmethod
    def _validate_official_url(url):
        try:
            parsed = urlsplit(url)
            hostname = (parsed.hostname or "").lower()
        except (TypeError, ValueError) as exc:
            raise ValueError("JPX公式URLの形式が不正です。") from exc
        if (
            parsed.scheme != "https"
            or not (hostname == "jpx.co.jp" or hostname.endswith(".jpx.co.jp"))
            or parsed.username is not None
            or parsed.password is not None
        ):
            raise ValueError("JPX公式ドメイン以外のURLは取得できません。")
        return url

    @classmethod
    def find_latest_workbook_url(cls, page_html, page_url=JPX_WEEKLY_PAGE):
        """JPX週次ページのリンクから最新の週次Excel URLを見つける。"""
        if not isinstance(page_html, str):
            raise ValueError("JPXページのHTMLが文字列ではありません。")
        matches = re.findall(
            r"""href\s*=\s*["']([^"'<>]+stock_1_w_\d{8}_\d{8}\.xlsx(?:\?[^"'<>]*)?)["']""",
            page_html,
            flags=re.IGNORECASE,
        )
        if not matches:
            raise LookupError("JPX週次ページに取得可能な週次Excelリンクがありません。")
        urls = []
        for href in matches:
            url = cls._validate_official_url(urljoin(page_url, href))
            urls.append(url)
        def date_key(value):
            match = re.search(r"stock_1_w_(\d{8})_(\d{8})\.xlsx", value, re.IGNORECASE)
            return tuple(map(int, match.groups()))
        return max(urls, key=date_key)

    @classmethod
    def _get_official_response(cls, url, *, timeout):
        """JPXドメイン内のリダイレクトだけを追跡し、外部への転送を防ぐ。"""
        current_url = cls._validate_official_url(url)
        for _ in range(6):
            response = requests.get(
                current_url, timeout=timeout, allow_redirects=False
            )
            status_code = getattr(response, "status_code", 200)
            if status_code in {301, 302, 303, 307, 308}:
                location = (response.headers or {}).get("Location")
                if not location:
                    raise ValueError("JPX公式サイトのリダイレクト先がありません。")
                current_url = cls._validate_official_url(
                    urljoin(current_url, location)
                )
                continue
            response.raise_for_status()
            cls._validate_official_url(getattr(response, "url", None) or current_url)
            return response
        raise ValueError("JPX公式サイトのリダイレクト回数が上限を超えました。")

    @classmethod
    def download_latest_workbook(cls, *, timeout=30):
        """JPX公式ページから最新週のExcelを取得。解析前の原本bytesを返す。"""
        page_response = cls._get_official_response(
            JPX_WEEKLY_PAGE, timeout=timeout
        )
        workbook_url = cls.find_latest_workbook_url(
            page_response.text, page_url=page_response.url or JPX_WEEKLY_PAGE
        )
        workbook_response = cls._get_official_response(
            workbook_url, timeout=timeout
        )
        content = workbook_response.content
        if not isinstance(content, bytes) or not content.startswith(b"PK"):
            raise ValueError("JPX週次Excelの形式が不正です（XLSX ZIPヘッダーがありません）。")
        if len(content) > MAX_JPX_WORKBOOK_BYTES:
            raise ValueError("JPX週次Excelが許容サイズを超えています。")
        return {
            "content": content,
            "sha256": hashlib.sha256(content).hexdigest(),
            "source_url": workbook_url,
            "filename": workbook_url.rsplit("/", 1)[-1].split("?", 1)[0],
            "content_type": workbook_response.headers.get("Content-Type"),
        }

    @staticmethod
    def normalize_records(*, records, observation_date, market_segment, source_unit="thousand_jpy"):
        if source_unit not in SUPPORTED_FLOW_UNITS:
            raise ValueError("source_unitは対応するJPY単位を明示してください。")
        if market_segment not in SUPPORTED_MARKET_SEGMENTS:
            raise ValueError("未対応または未指定の市場区分です。市場区分を明示してください。")
        if isinstance(observation_date, datetime):
            observation_date = observation_date.date()
        if isinstance(observation_date, str):
            try:
                observation_date = date.fromisoformat(observation_date)
            except ValueError as exc:
                raise ValueError("observation_dateはYYYY-MM-DDで指定してください。") from exc
        if not isinstance(observation_date, date):
            raise ValueError("observation_dateは必須です。")

        if not isinstance(records, list) or not records:
            raise ValueError("recordsは1件以上の参加者別レコードが必要です。")

        normalized = []
        seen = set()
        for row in records:
            if not isinstance(row, dict):
                raise ValueError("参加者別レコードは辞書形式で指定してください。")
            participant = str(row.get("participant") or "").strip()
            if not participant or participant in seen:
                raise ValueError("参加者名が空欄、または重複しています。")
            seen.add(participant)

            raw_net = row.get("net_flow")
            buy = row.get("buy_value")
            sell = row.get("sell_value")
            calculated_net = None
            if buy is not None or sell is not None:
                if buy is None or sell is None:
                    raise ValueError("buy_valueとsell_valueは両方指定してください。")
                if isinstance(buy, bool) or isinstance(sell, bool):
                    raise ValueError("売買代金に真偽値は指定できません。")
                try:
                    buy_value = float(buy)
                    sell_value = float(sell)
                except (TypeError, ValueError, OverflowError) as exc:
                    raise ValueError("売買代金は数値で指定してください。") from exc
                if not math.isfinite(buy_value) or not math.isfinite(sell_value):
                    raise ValueError("売買代金に有限値以外は指定できません。")
                if buy_value < 0 or sell_value < 0:
                    raise ValueError("売買代金に負数は指定できません。")
                calculated_net = buy_value - sell_value
            if raw_net is None:
                if calculated_net is None:
                    raise ValueError("net_flowまたはbuy_valueとsell_valueが必要です。")
                raw_net = calculated_net
            if isinstance(raw_net, bool):
                raise ValueError("net_flowに真偽値は指定できません。")
            try:
                net_flow = float(raw_net)
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError("net_flowは数値で指定してください。") from exc
            if not math.isfinite(net_flow):
                raise ValueError("net_flowに有限値以外は指定できません。")
            if calculated_net is not None and not math.isclose(
                net_flow, calculated_net, rel_tol=0.0, abs_tol=0.01
            ):
                raise ValueError("net_flowとbuy_value-sell_valueが一致しません。")

            normalized_row = {
                "date": observation_date.isoformat(),
                "participant": participant,
                "net_flow": net_flow,
                "market_segment": market_segment,
                "unit": source_unit,
                "currency": "JPY",
                "scope": "market_wide",
            }
            # 売買代金を受け取った場合は、純売買だけでなく売買の総額も保持する。
            # 後続の分析で売買の偏り・売買規模を検証できるようにする。
            if calculated_net is not None:
                normalized_row["buy_value"] = buy_value
                normalized_row["sell_value"] = sell_value
            normalized.append(normalized_row)
        return normalized

    def _find_existing_identical(self, *, observed, payload):
        """同一週・同一市場区分・同一内容の再取込を重複保存しない。"""
        if not callable(getattr(self.session, "scalars", None)):
            return None
        day_start = datetime.combine(observed, time.min, tzinfo=timezone.utc)
        day_end = day_start + timedelta(days=1)
        statement = select(FlowDataRecord).where(
            FlowDataRecord.source == JPX_SOURCE,
            FlowDataRecord.data_as_of >= day_start,
            FlowDataRecord.data_as_of < day_end,
        )
        for existing in self.session.scalars(statement).all():
            data_as_of = existing.data_as_of
            if data_as_of is None or data_as_of.date() != observed:
                continue
            old_payload = existing.payload or {}
            # 出典URLや取得時刻だけが変わった再取得は同一データとして扱う。
            stable_keys = (
                "records", "market_segment", "period_start", "period_end",
                "scope", "source_unit", "source_currency", "source_definition", "source_sha256",
            )
            if all(old_payload.get(key) == payload.get(key) for key in stable_keys):
                return existing
        return None

    def save_normalized(
        self, *, records, observation_date, market_segment,
        period_start=None, source_url=None, source_sha256=None, warnings=None,
        source_unit="thousand_jpy",
    ):
        normalized = self.normalize_records(
            records=records,
            observation_date=observation_date,
            market_segment=market_segment,
            source_unit=source_unit,
        )
        observed = date.fromisoformat(normalized[0]["date"])
        if period_start is not None:
            if isinstance(period_start, datetime):
                period_start = period_start.date()
            if isinstance(period_start, str):
                try:
                    period_start = date.fromisoformat(period_start)
                except ValueError as exc:
                    raise ValueError("period_startはYYYY-MM-DDで指定してください。") from exc
            if not isinstance(period_start, date) or period_start > observed:
                raise ValueError("period_startは観測週の終了日以前の日付にしてください。")

        if source_url is not None:
            if not isinstance(source_url, str) or not source_url.strip():
                raise ValueError("source_urlは空でないJPX公式URLを指定してください。")
            try:
                parsed_url = urlsplit(source_url.strip())
                hostname = (parsed_url.hostname or "").lower()
            except ValueError as exc:
                raise ValueError("source_urlは有効なHTTPSのJPX公式URLを指定してください。") from exc
            if (
                parsed_url.scheme != "https"
                or not (hostname == "jpx.co.jp" or hostname.endswith(".jpx.co.jp"))
                or parsed_url.username is not None
                or parsed_url.password is not None
            ):
                raise ValueError("source_urlはHTTPSのJPX公式ドメインを指定してください。")

        if source_sha256 is not None:
            if (
                not isinstance(source_sha256, str)
                or re.fullmatch(r"[0-9a-fA-F]{64}", source_sha256.strip()) is None
            ):
                raise ValueError("source_sha256は64桁のSHA-256 16進文字列で指定してください。")
            source_sha256 = source_sha256.strip().lower()

        if warnings is None:
            warning_list = []
        elif isinstance(warnings, list) and all(isinstance(item, str) for item in warnings):
            warning_list = list(warnings)
        else:
            raise ValueError("warningsは文字列の配列で指定してください。")
        warning_list.append(
            "JPX投資部門別統計は市場全体の集計であり、個別銘柄の売買フローではありません。"
        )
        warning_list.append(
            "調査対象は資本金30億円以上の総合取引参加者です。"
        )
        payload = {
            "records": normalized,
            "provider": "jpx",
            "dataset": "weekly_investor_type",
            "scope": "market_wide",
            "market_segment": market_segment,
            "period_start": period_start.isoformat() if period_start else None,
            "period_end": observed.isoformat(),
            "source_url": source_url,
            "source_sha256": source_sha256,
            "source_unit": source_unit,
            "source_currency": "JPY",
            "source_definition": "buy_value_minus_sell_value",
        }
        existing = self._find_existing_identical(
            observed=observed, payload=payload
        )
        if existing is not None:
            return existing

        return self.data_service.save_dataset(
            dataset="flows",
            record={
                "symbol": None,
                "market": "JP",
                "timeframe": "1w",
                "data_as_of": datetime.combine(observed, time.min, tzinfo=timezone.utc),
                "fetched_at": datetime.now(timezone.utc),
                "source": JPX_SOURCE,
                "quality": "medium",
                "status": "available",
                "unit": "thousand_jpy",
                "currency": "JPY",
                "timezone_name": "Asia/Tokyo",
                "payload": payload,
                "warnings": list(dict.fromkeys(warning_list)),
            },
        )
