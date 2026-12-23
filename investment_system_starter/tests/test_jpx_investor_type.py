from datetime import date

from openpyxl import Workbook

from investment_system.data.providers.jpx_investor_type import (
    JPXDataError,
    discover_latest_weekly_excel,
    parse_weekly_workbook,
)


def test_discover_latest_weekly_excel_uses_official_host_and_latest_period():
    html = """
    <a href="/files/stock_1_w_20261207_20261211.xlsx">new</a>
    <a href="https://evil.example/stock_1_w_20261214_20261218.xlsx">bad host</a>
    <a href="/files/stock_1_w_20261130_20261204.xlsx">old</a>
    """
    url, start, end = discover_latest_weekly_excel(html)
    assert url == "https://www.jpx.co.jp/files/stock_1_w_20261207_20261211.xlsx"
    assert start == date(2026, 12, 7)
    assert end == date(2026, 12, 11)


def test_parse_weekly_workbook_extracts_market_wide_net_values():
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "売買状況"
    sheet.append(["市場", "金額", "金額", "金額"])
    sheet.append(["", "海外投資家", "個人", "投資信託"])
    sheet.append(["", "差引", "差引", "差引"])
    sheet.append(["プライム", 1250000, -320000, 45000])
    sheet.append(["スタンダード", 12000, -8000, 1000])
    from io import BytesIO
    stream = BytesIO()
    workbook.save(stream)
    workbook.close()

    rows = parse_weekly_workbook(
        stream.getvalue(), date(2026, 12, 7), date(2026, 12, 11)
    )
    prime = next(row for row in rows if row["market_segment"] == "prime")
    assert prime["foreign_investors_net_yen"] == 1_250_000_000
    assert prime["individuals_net_yen"] == -320_000_000
    assert prime["investment_trusts_net_yen"] == 45_000_000
    assert prime["unit"] == "JPY"


def test_parse_weekly_workbook_fails_closed_on_unknown_layout():
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["JPX", "unknown"])
    sheet.append(["data", 123])
    from io import BytesIO
    stream = BytesIO()
    workbook.save(stream)
    workbook.close()

    try:
        parse_weekly_workbook(stream.getvalue(), date(2026, 1, 1), date(2026, 1, 2))
    except JPXDataError as exc:
        assert "レイアウト変更" in str(exc)
    else:
        raise AssertionError("unknown workbook layout must not be accepted")



def test_jpx_flow_analysis_uses_share_metrics_when_value_metrics_are_absent():
    from datetime import datetime, timezone

    from investment_system.common.schemas import (
        AnalysisRequest, DataQuality, DataStatus, DatasetSnapshot,
    )
    from investment_system.departments.flows import FlowAnalysis

    snapshot = DatasetSnapshot(
        dataset="flows",
        symbol=None,
        market="JP",
        timeframe="1w",
        source="jpx_official_investor_type_weekly",
        data_as_of=datetime(2026, 12, 11, tzinfo=timezone.utc),
        quality=DataQuality.medium,
        status=DataStatus.available,
        records=[
            {
                "market_segment": "prime",
                "unit": "shares",
                "foreign_investors_net_shares": 2_000_000_000,
                "individuals_net_shares": -500_000_000,
            },
            {
                "market_segment": "standard",
                "unit": "shares",
                "foreign_investors_net_shares": 100_000_000,
            },
        ],
    )
    result = FlowAnalysis().analyze(
        AnalysisRequest(
            symbol="7203.T", market="JP", datasets={"flows": snapshot}
        )
    )

    assert result.signal.value in ("bullish", "neutral", "bearish")
    assert "市場全体" in result.summary
    assert result.metrics["foreign_investors_net_shares"] == 2_000_000_000
    assert "海外投資家純売買=2000.0百万株" in result.evidence
