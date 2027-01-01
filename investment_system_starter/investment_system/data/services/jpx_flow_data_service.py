from datetime import date, datetime, time, timezone
import math

from investment_system.data.services.data_service import DataService


JPX_SOURCE = "jpx:investor_type_weekly"
SUPPORTED_MARKET_SEGMENTS = {
    "TSE_PRIME",
    "TSE_STANDARD",
    "TSE_GROWTH",
    "TOKYO_NAGOYA",
}


class JpxFlowDataService:
    """JPX週次投資部門別統計を市場全体の共通フローとして保存する。"""

    def __init__(self, session):
        self.session = session
        self.data_service = DataService(session)

    @staticmethod
    def normalize_records(*, records, observation_date, market_segment):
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
            if raw_net is None:
                buy = row.get("buy_value")
                sell = row.get("sell_value")
                if buy is None or sell is None:
                    raise ValueError("net_flowまたはbuy_valueとsell_valueが必要です。")
                try:
                    raw_net = float(buy) - float(sell)
                except (TypeError, ValueError) as exc:
                    raise ValueError("売買代金は数値で指定してください。") from exc
            try:
                net_flow = float(raw_net)
            except (TypeError, ValueError) as exc:
                raise ValueError("net_flowは数値で指定してください。") from exc
            if not math.isfinite(net_flow):
                raise ValueError("net_flowに有限値以外は指定できません。")

            normalized.append({
                "date": observation_date.isoformat(),
                "participant": participant,
                "net_flow": net_flow,
                "market_segment": market_segment,
                "unit": "thousand_jpy",
                "currency": "JPY",
                "scope": "market_wide",
            })
        return normalized

    def save_normalized(
        self, *, records, observation_date, market_segment,
        period_start=None, source_url=None, warnings=None,
    ):
        normalized = self.normalize_records(
            records=records,
            observation_date=observation_date,
            market_segment=market_segment,
        )
        observed = date.fromisoformat(normalized[0]["date"])
        if period_start is not None:
            if isinstance(period_start, str):
                try:
                    period_start = date.fromisoformat(period_start)
                except ValueError as exc:
                    raise ValueError("period_startはYYYY-MM-DDで指定してください。") from exc
            if not isinstance(period_start, date) or period_start > observed:
                raise ValueError("period_startは観測週の終了日以前の日付にしてください。")

        warning_list = list(warnings or [])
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
            "source_unit": "thousand_jpy",
            "source_currency": "JPY",
            "source_definition": "buy_value_minus_sell_value",
        }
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
