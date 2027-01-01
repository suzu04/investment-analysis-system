from datetime import date
from types import SimpleNamespace

import pytest

from investment_system.data.services import jpx_flow_data_service as module


def test_jpx_flow_service_saves_market_wide_records_with_explicit_scope(monkeypatch):
    captured = {}

    class FakeDataService:
        def __init__(self, session):
            pass

        def save_dataset(self, *, dataset, record):
            captured.update(dataset=dataset, record=record)
            return SimpleNamespace(payload=record["payload"])

    monkeypatch.setattr(module, "DataService", FakeDataService)
    saved = module.JpxFlowDataService(object()).save_normalized(
        records=[
            {"participant": "海外投資家", "buy_value": 1200, "sell_value": 900},
            {"participant": "個人", "net_flow": -150},
        ],
        observation_date="2026-12-18",
        period_start="2026-12-14",
        market_segment="TSE_PRIME",
        source_url="https://www.jpx.co.jp/example.xlsx",
    )

    record = captured["record"]
    assert captured["dataset"] == "flows"
    assert record["symbol"] is None
    assert record["market"] == "JP"
    assert record["timeframe"] == "1w"
    assert record["unit"] == "thousand_jpy"
    assert record["currency"] == "JPY"
    assert record["payload"]["scope"] == "market_wide"
    assert record["payload"]["market_segment"] == "TSE_PRIME"
    assert record["payload"]["records"][0]["net_flow"] == 300
    assert record["payload"]["records"][0]["buy_value"] == 1200
    assert record["payload"]["records"][0]["sell_value"] == 900
    assert record["payload"]["records"][0]["date"] == "2026-12-18"
    assert any("個別銘柄" in warning for warning in record["warnings"])
    assert saved.payload is record["payload"]


@pytest.mark.parametrize("segment", [None, "ALL_MARKETS", "TSE_PRIME;TSE_GROWTH"])
def test_jpx_flow_service_rejects_missing_or_mixed_market_segment(segment):
    with pytest.raises(ValueError, match="市場区分"):
        module.JpxFlowDataService.normalize_records(
            records=[{"participant": "海外投資家", "net_flow": 10}],
            observation_date=date(2026, 12, 18),
            market_segment=segment,
        )


def test_jpx_flow_service_rejects_duplicate_participants():
    with pytest.raises(ValueError, match="重複"):
        module.JpxFlowDataService.normalize_records(
            records=[
                {"participant": "海外投資家", "net_flow": 10},
                {"participant": "海外投資家", "net_flow": 20},
            ],
            observation_date="2026-12-18",
            market_segment="TSE_PRIME",
        )


def test_jpx_flow_service_rejects_non_finite_net_flow():
    with pytest.raises(ValueError, match="有限値"):
        module.JpxFlowDataService.normalize_records(
            records=[{"participant": "海外投資家", "net_flow": float("nan")}],
            observation_date="2026-12-18",
            market_segment="TSE_PRIME",
        )


def test_jpx_flow_service_requires_net_or_buy_and_sell_values():
    with pytest.raises(ValueError, match="buy_value"):
        module.JpxFlowDataService.normalize_records(
            records=[{"participant": "海外投資家", "buy_value": 100}],
            observation_date="2026-12-18",
            market_segment="TSE_PRIME",
        )


def test_jpx_flow_service_rejects_inconsistent_net_and_buy_sell_values():
    with pytest.raises(ValueError, match="一致しません"):
        module.JpxFlowDataService.normalize_records(
            records=[{
                "participant": "海外投資家",
                "net_flow": 301,
                "buy_value": 1200,
                "sell_value": 900,
            }],
            observation_date="2026-12-18",
            market_segment="TSE_PRIME",
        )


@pytest.mark.parametrize("row", [
    {"participant": "海外投資家", "buy_value": -1, "sell_value": 0},
    {"participant": "海外投資家", "buy_value": 1, "sell_value": float("inf")},
    {"participant": "海外投資家", "buy_value": 1},
])
def test_jpx_flow_service_rejects_invalid_buy_sell_values(row):
    with pytest.raises(ValueError):
        module.JpxFlowDataService.normalize_records(
            records=[row],
            observation_date="2026-12-18",
            market_segment="TSE_PRIME",
        )



@pytest.mark.parametrize("row", [
    {"participant": "海外投資家", "net_flow": True},
    {"participant": "海外投資家", "buy_value": True, "sell_value": 0},
    {"participant": "海外投資家", "buy_value": 100, "sell_value": False},
])
def test_jpx_flow_service_rejects_boolean_money_values(row):
    with pytest.raises(ValueError, match="真偽値"):
        module.JpxFlowDataService.normalize_records(
            records=[row],
            observation_date="2026-12-18",
            market_segment="TSE_PRIME",
        )

def test_jpx_flow_service_rejects_overflowing_numeric_values():
    with pytest.raises(ValueError, match="数値"):
        module.JpxFlowDataService.normalize_records(
            records=[{"participant": "海外投資家", "net_flow": 10**400}],
            observation_date="2026-12-18",
            market_segment="TSE_PRIME",
        )


def test_jpx_flow_service_rejects_non_string_warning_payload(monkeypatch):
    class FakeDataService:
        def __init__(self, session):
            pass

        def save_dataset(self, *, dataset, record):
            return SimpleNamespace(payload=record["payload"])

    monkeypatch.setattr(module, "DataService", FakeDataService)
    with pytest.raises(ValueError, match="warnings"):
        module.JpxFlowDataService(object()).save_normalized(
            records=[{"participant": "海外投資家", "net_flow": 10}],
            observation_date="2026-12-18",
            market_segment="TSE_PRIME",
            warnings="bad warning",
        )



def test_jpx_flow_service_normalizes_datetime_period_start_to_date(monkeypatch):
    captured = {}

    class FakeDataService:
        def __init__(self, session):
            pass

        def save_dataset(self, *, dataset, record):
            captured["record"] = record
            return SimpleNamespace(payload=record["payload"])

    monkeypatch.setattr(module, "DataService", FakeDataService)
    module.JpxFlowDataService(object()).save_normalized(
        records=[{"participant": "海外投資家", "net_flow": 10}],
        observation_date="2026-12-18",
        period_start=__import__("datetime").datetime(2026, 12, 14, 9, 30),
        market_segment="TSE_PRIME",
    )
    assert captured["record"]["payload"]["period_start"] == "2026-12-14"


@pytest.mark.parametrize("source_url", [
    "http://www.jpx.co.jp/example.xlsx",
    "https://example.com/example.xlsx",
    "https://jpx.co.jp.example.com/example.xlsx",
    "https://user:pass@www.jpx.co.jp/example.xlsx",
])
def test_jpx_flow_service_rejects_non_official_source_url(monkeypatch, source_url):
    class FakeDataService:
        def __init__(self, session):
            pass

        def save_dataset(self, *, dataset, record):
            return SimpleNamespace(payload=record["payload"])

    monkeypatch.setattr(module, "DataService", FakeDataService)
    with pytest.raises(ValueError, match="JPX公式ドメイン"):
        module.JpxFlowDataService(object()).save_normalized(
            records=[{"participant": "海外投資家", "net_flow": 10}],
            observation_date="2026-12-18",
            market_segment="TSE_PRIME",
            source_url=source_url,
        )



def test_jpx_flow_service_rejects_malformed_source_url(monkeypatch):
    class FakeDataService:
        def __init__(self, session):
            pass

        def save_dataset(self, *, dataset, record):
            return SimpleNamespace(payload=record["payload"])

    monkeypatch.setattr(module, "DataService", FakeDataService)
    with pytest.raises(ValueError, match="有効なHTTPS"):
        module.JpxFlowDataService(object()).save_normalized(
            records=[{"participant": "海外投資家", "net_flow": 10}],
            observation_date="2026-12-18",
            market_segment="TSE_PRIME",
            source_url="https://[invalid-host/example.xlsx",
        )



def test_find_latest_jpx_workbook_url_selects_latest_official_link():
    html = """
    <a href="/markets/statistics-equities/investor-type/a-att/stock_1_w_20261207_20261211.xlsx">old</a>
    <a href="/markets/statistics-equities/investor-type/b-att/stock_1_w_20261214_20261218.xlsx">new</a>
    """
    url = module.JpxFlowDataService.find_latest_workbook_url(html)
    assert url.endswith("stock_1_w_20261214_20261218.xlsx")
    assert url.startswith("https://www.jpx.co.jp/")


def test_find_latest_jpx_workbook_url_rejects_missing_link():
    with pytest.raises(LookupError, match="リンクがありません"):
        module.JpxFlowDataService.find_latest_workbook_url("<html>no workbook</html>")


def test_find_latest_jpx_workbook_url_rejects_non_jpx_host():
    html = '<a href="https://example.com/stock_1_w_20261214_20261218.xlsx">bad</a>'
    with pytest.raises(ValueError, match="JPX公式ドメイン"):
        module.JpxFlowDataService.find_latest_workbook_url(html)


def test_download_latest_jpx_workbook_uses_official_link_and_returns_original_bytes(monkeypatch):
    class FakeResponse:
        def __init__(self, *, text="", content=b"", url="", headers=None):
            self.text = text
            self.content = content
            self.url = url
            self.headers = headers or {}

        def raise_for_status(self):
            pass

    responses = [
        FakeResponse(
            text='<a href="/attach/stock_1_w_20261214_20261218.xlsx">xlsx</a>',
            url=module.JPX_WEEKLY_PAGE,
        ),
        FakeResponse(
            content=b"PK\x03\x04workbook",
            url="https://www.jpx.co.jp/attach/stock_1_w_20261214_20261218.xlsx",
            headers={"Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"},
        ),
    ]
    calls = []

    def fake_get(url, timeout, **kwargs):
        calls.append((url, timeout))
        return responses.pop(0)

    monkeypatch.setattr(module.requests, "get", fake_get)
    result = module.JpxFlowDataService(object()).download_latest_workbook(timeout=12)
    assert result["content"] == b"PK\x03\x04workbook"
    assert result["filename"] == "stock_1_w_20261214_20261218.xlsx"
    assert len(calls) == 2
    assert calls[1][0].startswith("https://www.jpx.co.jp/")


def test_download_latest_jpx_workbook_rejects_non_xlsx_payload(monkeypatch):
    class FakeResponse:
        text = '<a href="/attach/stock_1_w_20261214_20261218.xlsx">xlsx</a>'
        url = module.JPX_WEEKLY_PAGE
        content = b"not an excel file"
        headers = {}

        def raise_for_status(self):
            pass

    monkeypatch.setattr(module.requests, "get", lambda *args, **kwargs: FakeResponse())
    with pytest.raises(ValueError, match="XLSX ZIPヘッダー"):
        module.JpxFlowDataService(object()).download_latest_workbook()



def test_jpx_flow_service_skips_identical_reimport(monkeypatch):
    existing_payload = {
        "records": [{
            "date": "2026-12-18",
            "participant": "海外投資家",
            "net_flow": 300.0,
            "market_segment": "TSE_PRIME",
            "unit": "thousand_jpy",
            "currency": "JPY",
            "scope": "market_wide",
            "buy_value": 1200.0,
            "sell_value": 900.0,
        }],
        "provider": "jpx",
        "dataset": "weekly_investor_type",
        "scope": "market_wide",
        "market_segment": "TSE_PRIME",
        "period_start": "2026-12-14",
        "period_end": "2026-12-18",
        "source_url": "https://www.jpx.co.jp/old.xlsx",
        "source_unit": "thousand_jpy",
        "source_currency": "JPY",
        "source_definition": "buy_value_minus_sell_value",
    }
    existing = SimpleNamespace(
        data_as_of=__import__("datetime").datetime(2026, 12, 18),
        payload=existing_payload,
        id=123,
    )

    class FakeSession:
        def scalars(self, statement):
            return SimpleNamespace(all=lambda: [existing])

    class UnexpectedDataService:
        def __init__(self, session):
            pass

        def save_dataset(self, **kwargs):
            raise AssertionError("identical JPX data must not be inserted twice")

    monkeypatch.setattr(module, "DataService", UnexpectedDataService)
    saved = module.JpxFlowDataService(FakeSession()).save_normalized(
        records=[{
            "participant": "海外投資家",
            "buy_value": 1200,
            "sell_value": 900,
        }],
        observation_date="2026-12-18",
        period_start="2026-12-14",
        market_segment="TSE_PRIME",
        source_url="https://www.jpx.co.jp/new.xlsx",
    )
    assert saved is existing


def test_download_latest_jpx_workbook_rejects_external_redirect_before_following(monkeypatch):
    class FakeResponse:
        status_code = 302
        headers = {"Location": "https://example.com/redirected.xlsx"}

        def raise_for_status(self):
            pass

    calls = []
    def fake_get(url, **kwargs):
        calls.append(url)
        return FakeResponse()

    monkeypatch.setattr(module.requests, "get", fake_get)
    with pytest.raises(ValueError, match="JPX公式ドメイン"):
        module.JpxFlowDataService(object()).download_latest_workbook()
    assert calls == [module.JPX_WEEKLY_PAGE]


def test_jpx_official_redirects_are_followed_only_within_jpx(monkeypatch):
    class FakeResponse:
        def __init__(self, *, status_code=200, url="", text="", content=b"", headers=None):
            self.status_code = status_code
            self.url = url
            self.text = text
            self.content = content
            self.headers = headers or {}

        def raise_for_status(self):
            pass

    responses = [
        FakeResponse(
            status_code=302,
            url=module.JPX_WEEKLY_PAGE,
            headers={"Location": "/markets/statistics-equities/investor-type/latest.html"},
        ),
        FakeResponse(
            url="https://www.jpx.co.jp/markets/statistics-equities/investor-type/latest.html",
            text='<a href="/attach/stock_1_w_20261214_20261218.xlsx">xlsx</a>',
        ),
        FakeResponse(
            status_code=302,
            url="https://www.jpx.co.jp/attach/stock_1_w_20261214_20261218.xlsx",
            headers={"Location": "/files/stock_1_w_20261214_20261218.xlsx"},
        ),
        FakeResponse(
            url="https://www.jpx.co.jp/files/stock_1_w_20261214_20261218.xlsx",
            content=b"PK\\x03\\x04workbook",
        ),
    ]
    calls = []
    def fake_get(url, **kwargs):
        calls.append((url, kwargs.get("allow_redirects")))
        return responses.pop(0)

    monkeypatch.setattr(module.requests, "get", fake_get)
    result = module.JpxFlowDataService(object()).download_latest_workbook()
    assert result["content"] == b"PK\\x03\\x04workbook"
    import hashlib
    assert result["sha256"] == hashlib.sha256(result["content"]).hexdigest()
    assert len(calls) == 4
    assert all(allow_redirects is False for _, allow_redirects in calls)



def test_jpx_flow_service_persists_source_sha256(monkeypatch):
    captured = {}

    class FakeDataService:
        def __init__(self, session):
            pass

        def save_dataset(self, *, dataset, record):
            captured.update(dataset=dataset, record=record)
            return SimpleNamespace(payload=record["payload"])

    monkeypatch.setattr(module, "DataService", FakeDataService)
    digest = "a" * 64
    module.JpxFlowDataService(object()).save_normalized(
        records=[{"participant": "海外投資家", "net_flow": 10}],
        observation_date="2026-12-18",
        market_segment="TSE_PRIME",
        source_url="https://www.jpx.co.jp/example.xlsx",
        source_sha256=digest.upper(),
    )
    assert captured["record"]["payload"]["source_sha256"] == digest


@pytest.mark.parametrize("digest", ["", "abc", "g" * 64, 123])
def test_jpx_flow_service_rejects_invalid_source_sha256(monkeypatch, digest):
    class FakeDataService:
        def __init__(self, session):
            pass

        def save_dataset(self, **kwargs):
            raise AssertionError("invalid source digest must not be saved")

    monkeypatch.setattr(module, "DataService", FakeDataService)
    with pytest.raises(ValueError, match="SHA-256"):
        module.JpxFlowDataService(object()).save_normalized(
            records=[{"participant": "海外投資家", "net_flow": 10}],
            observation_date="2026-12-18",
            market_segment="TSE_PRIME",
            source_sha256=digest,
        )


@pytest.mark.parametrize(
    "source_unit",
    ["jpy", "thousand_jpy", "million_jpy", "hundred_million_jpy"],
)
def test_jpx_flow_service_preserves_explicit_source_unit(source_unit, monkeypatch):
    captured = {}

    class FakeDataService:
        def __init__(self, session):
            pass

        def save_dataset(self, *, dataset, record):
            captured.update(dataset=dataset, record=record)
            return SimpleNamespace(payload=record["payload"])

    monkeypatch.setattr(module, "DataService", FakeDataService)
    module.JpxFlowDataService(object()).save_normalized(
        records=[{"participant": "海外投資家", "buy_value": 12, "sell_value": 7}],
        observation_date="2026-12-18",
        market_segment="TSE_PRIME",
        source_unit=source_unit,
    )

    record = captured["record"]
    assert record["unit"] == source_unit
    assert record["payload"]["source_unit"] == source_unit
    assert record["payload"]["records"][0]["unit"] == source_unit


def test_jpx_flow_service_rejects_unknown_source_unit():
    with pytest.raises(ValueError, match="source_unit"):
        module.JpxFlowDataService.normalize_records(
            records=[{"participant": "海外投資家", "net_flow": 10}],
            observation_date="2026-12-18",
            market_segment="TSE_PRIME",
            source_unit="unknown",
        )
